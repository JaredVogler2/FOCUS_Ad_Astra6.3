"""An observation cut is independent of the planning clock and never moves a plan head."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import replace
from functools import lru_cache

from focus.codec import strict_loads
from focus.contracts.events import ObservationRun, QuarantineRow
from focus.data.observation_store import Observations
from focus.data.sql import SqlError, revision_sort_key
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.performance import actuals, lifecycle
from focus.performance.context import plan_inputs, snapshot_for
from focus.timebase import as_utc


def _reader(settings, store):
    if isinstance(store, SqlStore):
        return actuals.SqlObservationReader(store)
    if settings.mode != "fixture":
        raise SqlError("SQL_NOT_CONFIGURED")
    directory = settings.app_root / "fixtures" / "inputs" / settings.scenario_id / "observations"
    return actuals.FixtureObservationReader(directory)


def _bind_events(events, existing, reject):
    # Resolve parents after normalization so a later page may contain the
    # corrected original. Never create a foreign key to a quarantined event.
    indexed = {}
    for e in (*existing, *events):
        if not e.source_key or e.feed != "lifecycle_events":
            continue
        if e.source_key not in indexed or revision_sort_key(e.source_revision) > revision_sort_key(
            indexed[e.source_key].source_revision
        ):
            indexed[e.source_key] = e
    available = {e.id for e in existing}
    waiting = list(events)
    output = []
    while waiting:
        rest = []
        for event in waiting:
            if event.supersedes_key:
                parent = indexed.get(event.supersedes_key)
                if not parent or parent.id not in available:
                    rest.append(event)
                    continue
                event = replace(event, supersedes=parent.id)
            output.append(event)
            available.add(event.id)
        if len(rest) == len(waiting):
            for event in rest:
                reject(event.source_key, event.source_revision, "SUPERSEDED_EVENT_NOT_FOUND")
            break
        waiting = rest
    return output


def _resolve(services, registry, history, credits, fact, kind, snapshot):
    from focus.performance import disruption
    from focus.performance.amendments import amend_goal

    goal = registry.goal_of_record(fact.team, fact.shift_id)
    if not goal:
        raise ValueError("GOAL_NOT_FOUND")
    policy = services.policies.grading
    if kind == "goal_amendments":
        if fact.decision_at < registry.plans[goal.plan_id].finalized_at_utc:
            raise ValueError("PLAN_NOT_OF_RECORD")
        return goal, amend_goal(goal, fact, plan_id=goal.plan_id, existing=history.amendments)
    facts = lifecycle.unit_facts(registry, goal, credits)
    kwargs = {"claims": history.claims, "amendments": history.amendments}
    if kind == "disruption_claims":
        claim = disruption.claim_from_fact(fact, goal, **kwargs)
        return goal, disruption.admit_claim(
            claim, goal, policy, unit_facts=facts, defects=history.defects, snapshot=snapshot, **kwargs
        )
    kwargs["decisions"] = history.decisions
    decision = disruption.decision_from_fact(fact, goal, **kwargs)
    return goal, disruption.admit_decision(decision, goal, policy, unit_facts=facts, **kwargs)


class _Collection:
    def __init__(self, services, as_of, repository, registry, history):
        self.services = services
        self.scope = services.settings.scope_key
        self.as_of = as_of
        self.repo = repository
        self.history = history
        self.registry = registry
        self.quarantine = {}
        self.credits = None
        self.inputs = lru_cache(maxsize=1)(lambda pid: plan_inputs(services, pid))
        self.current = None
        self.snap_id = None
        self.phases = {}
        self.by_shift = {}
        self._bind_inputs()

    def _bind_inputs(self):
        # Keep only the latest admitted census plus a single historical
        # working cut. Missing work on a later cut remains resolvable from
        # its original frozen goal even when a newer plan has replaced it.
        head = self.services.repositories.sources.head(self.scope)
        if head and head.cutoff_utc <= self.as_of:
            evidence = self.services.repositories.sources.read_evidence(head.run_id)
            snap_id = "SNP-" + strict_loads(evidence.manifest)["snapshot"]["content_sha"]
            self.snap_id = snap_id
            latest = self.registry.finalized_executable
            if latest and latest[-1].snapshot_id == snap_id:
                self.current = self.inputs(latest[-1].plan_id)[1]
            else:
                self.current = snapshot_for(self.services, snap_id)
        elif self.registry.finalized_executable:
            self.current = self.inputs(self.registry.finalized_executable[-1].plan_id)[1]
            self.snap_id = self.current.id

        def index(key):
            native = (key.job.line, key.job.native_id, key.kind, key.ordinal)
            if native in self.phases and self.phases[native] != key:
                self.phases[native] = None
            else:
                self.phases[native] = key

        if self.current:
            for phase in self.current.sections["phases"]:
                index(phase.key)
        for goal in self.registry.goals.values():
            if self.registry.is_of_record(goal):
                for unit in self.registry.units_for(goal):
                    index(unit.phase)
        for shift in self.registry.shifts.values():
            record = self.registry.plan_of_record("", shift)
            if record:
                self.by_shift[shift.shift_id] = record.plan_id

    def reject(self, feed, key, revision, code):
        signature = (feed, key, revision, code)
        self.quarantine[signature] = QuarantineRow(*signature, code)

    def feed(self, batch):
        feed = batch.feed
        receipt = batch.receipt
        if not batch.rows or receipt.status != "ROWS":
            return receipt
        cfg = self.services.settings
        ctx = actuals.NormalizationContext(
            self.scope,
            cfg.site,
            cfg.program,
            self.as_of,
            "fixture-demo" if cfg.mode == "fixture" else "BEMS",
            self.phases,
        )
        facts = []
        keys = {}

        def reject(key, revision, code):
            self.reject(feed, key, revision, code)

        for row in batch.rows:
            key, revision = actuals.source_identity(feed, row)
            try:
                fact = actuals.normalize(feed, row, ctx)
            except actuals.ObservationError as exc:
                reject(key, revision, exc.code)
                continue
            facts.append(fact)
            keys[fact.id] = (key, revision)
        if feed == "lifecycle_events":
            facts = _bind_events(facts, self.history.events, reject)
        admitted = duplicates = 0

        def record(rows, goal=None):
            nonlocal admitted, duplicates
            result = self.repo.append(self.scope, rows, goal=goal)
            admitted += result.inserted
            duplicates += result.duplicates
            for identity, _, _ in result.conflicts:
                reject(*keys[identity], "REVISION_CONTENT_CONFLICT")

        areas = {
            "goal_amendments": "amendments",
            "disruption_claims": "claims",
            "excusal_decisions": "decisions",
        }
        if feed not in areas:
            if facts:
                record(facts)
                area = {
                    "lifecycle_events": "events",
                    "actual_intervals": "intervals",
                    "defect_evidence": "defects",
                    "attendance_evidence": "attendance",
                    "holding_evidence": "holdings",
                }[feed]
                if admitted:
                    # Never reload the scope for a clean batch. When a batch mixes
                    # new and existing revisions, the database decides which won.
                    if admitted == len(facts):
                        updated = getattr(self.history, area) + tuple(facts)
                    else:
                        updated = getattr(
                            self.repo.history(self.scope, self.as_of, areas=(area,)), area
                        )
                    self.history = replace(self.history, **{area: updated})
        else:
            # Parents, amendments and approvals may be offered in the same
            # cut. Order by intake time, never by a participant's report time alone.
            area = areas[feed]
            for fact in sorted(facts, key=lambda f: (f.observed_at, f.source_key)):
                if self.credits is None:
                    self.credits = lifecycle.credit_completions(
                        self.registry, self.history.events, as_of=self.as_of
                    )
                try:
                    goal, resolved = _resolve(
                        self.services,
                        self.registry,
                        self.history,
                        self.credits,
                        fact,
                        feed,
                        self.current,
                    )
                except ValueError as exc:
                    code = str(exc)
                    if not code.isascii() or not code.replace("_", "").isalnum() or len(code) > 48:
                        raise
                    reject(*keys[fact.id], code)
                    continue
                before = admitted
                record((resolved,), goal)
                if admitted != before:
                    self.history = replace(
                        self.history, **{area: getattr(self.history, area) + (resolved,)}
                    )
                    if area == "amendments":
                        self.registry = self.registry.with_amendments((resolved,))
                        self.credits = None
        return replace(
            receipt,
            admitted=admitted,
            duplicates=duplicates,
            quarantined=receipt.rows_seen - admitted - duplicates,
        )

    def _sequences(self):
        from focus.performance.lifecycle import effective_events, effective_intervals

        touched = {
            e.effective_at
            for e in effective_events(self.history.events, as_of=self.as_of)
            if e.origin == "SOURCE" and (e.work or e.job)
        }
        touched.update(i.start for i in effective_intervals(self.history.intervals, as_of=self.as_of))
        if not touched:
            return
        # Map an event to its own historical shift before selecting a graph.
        # An actual outside all shifts uses the latest available admitted cut.
        plan_at = {}
        shifts = sorted(self.registry.shifts.values(), key=lambda s: s.window.start)
        starts = [s.window.start for s in shifts]
        for at in touched:
            pos = bisect_right(starts, at) - 1
            if pos >= 0 and at in shifts[pos].window:
                plan_at[at] = self.by_shift.get(shifts[pos].shift_id)
        groups = {plan_at.get(at) for at in touched}
        known = {v.id: v for v in self.history.violations}
        for pid in sorted(groups, key=lambda x: x or ""):
            snap = self.inputs(pid)[1] if pid else self.current
            if not snap:
                continue
            violations = lifecycle.derive_sequence_violations(
                snap,
                self.history,
                self.services.policies.grading,
                self.as_of,
                include=lambda phase, at, pid=pid: plan_at.get(at) == pid,
            )
            new = []
            for v in violations:
                if v.id not in known:
                    new.append(v)
                elif replace(v, detected_at=known[v.id].detected_at) != known[v.id]:
                    feed = "lifecycle_events" if v.trigger_source == "EVENT" else "actual_intervals"
                    self.reject(feed, v.trigger_id, "", "VIOLATION_REDERIVATION_DIFFERS")
            if new:
                result = self.repo.append(self.scope, new)
                if result.conflicts:
                    raise SqlError("VIOLATION_REDERIVATION_DIFFERS")

    def derive(self, receipts):
        from focus.performance.disruption import attribution_index, auto_attribute, taxonomy_errors

        self._sequences()
        if self.current:
            missing = lifecycle.derive_disappearances(
                self.registry,
                self.current.job_facts,
                self.as_of,
                scope=self.scope,
                events=self.history.events,
            )
            if missing:
                result = self.repo.append(self.scope, missing)
                if result.conflicts:
                    raise SqlError("REVISION_CONTENT_CONFLICT")
                self.history = replace(self.history, events=self.history.events + tuple(missing))
        if taxonomy_errors(self.services.policies.grading):
            return
        credits = lifecycle.credit_completions(
            self.registry,
            self.history.events,
            as_of=self.as_of,
            known_phases=(p for p in self.phases.values() if p is not None),
        )
        cached_id = index = None
        for goal in sorted(self.registry.goals.values(), key=lambda g: (g.plan_id, g.id)):
            deadline = lifecycle.credit_deadline(goal)
            if deadline > self.as_of or not self.registry.is_of_record(goal):
                continue
            usable = {
                r.feed
                for r in receipts
                if r.complete
                and r.status in ("ROWS", "CERTIFIED_EMPTY")
                and r.covered_through_utc is not None
                and r.covered_through_utc >= deadline
            }
            if "lifecycle_events" not in usable:
                continue
            if cached_id != goal.plan_id:
                index = None
                plan, snap = self.inputs(goal.plan_id)
                index = attribution_index(
                    plan,
                    snap,
                    self.history,
                    as_of=self.as_of,
                    policy=self.services.policies.grading,
                    current_snapshot=self.current,
                )
                cached_id = goal.plan_id
            later = self.registry.later_goal_ids(goal)
            claims = auto_attribute(
                goal,
                lifecycle.unit_facts(self.registry, goal, credits),
                self.history,
                scope=self.scope,
                as_of=self.as_of,
                policy=self.services.policies.grading,
                credit_deadline=deadline,
                source_cutoff=snap.cutoff,
                plan=plan,
                snapshot=snap,
                current_snapshot=self.current,
                auto_plan_churn=self.services.settings.auto_plan_churn,
                later_goal=self.registry.goals[later[-1]] if later else None,
                usable_feeds=usable,
                index=index,
            )
            if claims:
                receipt = self.repo.append(self.scope, claims, goal=goal)
                if receipt.conflicts:
                    raise SqlError("REVISION_CONTENT_CONFLICT")


def collect_observations(services, as_of, *, reader=None, checkpoint=None):
    from focus.performance.registry import load_registry

    cfg = services.settings
    if cfg.role != "evaluator":
        raise SqlError("ROLE_MISMATCH")
    as_of = as_utc(as_of)
    scope = cfg.scope_key
    store = services.repositories.plans.store
    repo = Observations(store)
    head = repo.head(scope)
    identity = digest_id("OBR", (scope, as_of, cfg.mode.upper()))
    existing = repo.read_run(scope, identity)
    if existing:
        return existing
    if head and head[1].as_of >= as_of:
        raise SqlError("OBSERVATION_HEAD_ONLY_MOVES_FORWARD_IN_AS_OF_TIME")
    batches = actuals.read_batches(
        services.policies.grading, cfg.mode, reader or _reader(cfg, store), as_of
    )
    if tuple(b.feed for b in batches) != tuple(s.name for s in actuals.FEEDS):
        raise SqlError("RECEIPTS_INCOMPLETE")
    history = repo.history(scope, as_of)
    registry = load_registry(services, as_of)
    if history.amendments:
        registry = registry.with_amendments(history.amendments)
    task = _Collection(services, as_of, repo, registry, history)
    receipts = tuple(task.feed(batch) for batch in batches)
    task.derive(receipts)
    run = ObservationRun(
        scope,
        as_of,
        cfg.mode.upper(),
        receipts,
        tuple(task.quarantine[k] for k in sorted(task.quarantine)),
        task.snap_id,
    )
    if checkpoint:
        checkpoint("before_head")
    repo.record_observation_run(run, head[0] if head else 0, services.clock.now())
    if repo.read_run(scope, identity) != run:
        raise SqlError("OBSERVATION_RECEIPT_MISMATCH")
    return run
