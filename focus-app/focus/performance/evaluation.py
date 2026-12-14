"""Reconstruct dated team obligations once, then append exact, independently scoped evidence."""

from collections import defaultdict
from dataclasses import replace
from fractions import Fraction
from functools import lru_cache
from types import SimpleNamespace

from focus.codec import content_sha256
from focus.data.observation_store import Observations
from focus.data.sql import SqlError
from focus.performance import actuals, disruption, history, ie_feedback, lifecycle, outcomes, score
from focus.performance.context import snapshot_for
from focus.performance.registry import load_registry
from focus.timebase import as_utc


def _partition(rows, attr):
    result = defaultdict(list)
    for row in rows:
        result[getattr(row, attr)].append(row)
    return result


def _shift_inputs(registry, events, as_of, credits, *, run=None, automatic=None):
    verified = disruption.automatic_relief_enabled(registry.policy)
    claims = _partition(disruption.effective_claims(events.claims, as_of=as_of), "goal_id")
    decisions = _partition(disruption.effective_decisions(events.decisions, as_of=as_of), "goal_id")
    by_goal = {}
    relief = set()
    for goal in registry.goals.values():
        if not registry.is_of_record(goal):
            continue
        active = tuple(c for c in claims[goal.id] if c.status != "WITHDRAWN")
        reviews = () if verified else tuple(decisions[goal.id])
        named = disruption.explained_units(goal, active, as_of=as_of)
        facts = lifecycle.unit_facts(registry, goal, credits, explained=named)
        if verified:
            links = disruption.automatic_links(goal, active, facts, run) if active else ()
            if automatic is not None and links:
                automatic[goal.id] = links
            approved = frozenset(u for u, _ in links)
        else:
            approved = disruption.approved_units(goal, reviews, active, facts, as_of=as_of)
        if approved:
            facts = tuple(
                replace(f, approved=True) if f.status == "MISSED" and f.unit_id in approved else f
                for f in facts
            )
            relief.update(approved)
        decided = {
            cid for d in reviews if d.decision in ("APPROVED", "REJECTED") for cid in d.claim_ids
        }
        by_goal[goal.id] = (
            facts,
            active,
            reviews,
            tuple(sorted(approved)),
            0 if verified else sum(c.status == "SUBMITTED" and c.id not in decided for c in active),
        )
    return by_goal, relief


def _sealed_history(repo, scope, run, at):
    """Include committed evaluator commands after the last sealed source pull."""
    import re

    from focus.data.observation_store import ObservationHistory
    from focus.ids import digest_id

    facts = repo.history(scope, run.as_of) if run else ObservationHistory()
    if run and run.as_of == at:
        return facts
    # Source rows can be present before their receipt in an interrupted pull.
    # A command is independently durable and has a worker-bound typed identity.
    prefixes = {"claims": "CLM", "decisions": "DEC", "amendments": "AMD"}
    later = repo.history(scope, at, after=run.as_of if run else None, areas=prefixes)
    changed = {}
    for field, prefix in prefixes.items():
        accepted = []
        for row in getattr(later, field):
            key = row.source_key or ""
            if not re.fullmatch(r"WRK-[0-9a-f]{64}:[0-9a-f]{64}", key):
                continue
            parts = (scope, key) if prefix == "AMD" else (scope, key, "")
            if digest_id(prefix, parts) == row.id:
                accepted.append(row)
        if accepted:
            changed[field] = (*getattr(facts, field), *accepted)
    return replace(facts, **changed)


def _inputs(registry, facts, run, snapshot):
    """Keep only phase metadata for the recorded shift and its observed work."""
    from bisect import bisect_right

    targets = defaultdict(set)
    planned = {}
    known = set()
    owners, standards, names = defaultdict(dict), defaultdict(dict), defaultdict(dict)
    intervals = defaultdict(list)
    worked_phases = defaultdict(set)
    elapsed = defaultdict(dict)
    observed = defaultdict(set)

    # One mapping per authoritative cut, never the latest roster retroactively.
    def source(shift):
        record = registry.plan_of_record("", shift)
        if record:
            return record.plan.snapshot_id
        return run.graph_snapshot_id if run else None

    for g in registry.goals.values():
        if registry.is_of_record(g):
            sid = registry.plans[g.plan_id].snapshot_id
            for u in registry.units_for(g):
                planned[g.shift_id, u.phase] = g.team
                known.add(u.phase)
                targets[sid].add(u.job)
    for event in facts.events:
        job = event.work.job if event.work else event.job
        if job:
            shift = lifecycle._offplan_window(registry, None, event.effective_at)
            targets[source(shift)].add(job)
    for row in lifecycle.effective_intervals(facts.intervals):
        first = bisect_right(registry._ends, row.start)
        for index in range(first, len(registry._ordered)):
            shift = registry._ordered[index]
            if shift.window.start >= row.end:
                break
            if row.start < shift.window.end:
                intervals[shift.shift_id].append(row)
                worked_phases[shift.shift_id].add(row.work)
                sid = source(shift)
                observed[sid].add(row.work)
                targets[sid].add(row.work.job)
    targets.pop(None, None)
    for sid, jobs in targets.items():
        snap = snapshot(sid)
        for phase in snap.sections["phases"]:
            key = phase.key
            if key.job not in jobs or key.kind == "RELEASE":
                continue
            known.add(key)
            demand = {r.team for r in phase.role_demands if r.team}
            if len(demand) == 1:
                owners[sid][key] = next(iter(demand))
            if phase.standard_person_minutes:
                standards[sid][key] = Fraction(phase.standard_person_minutes)
            if key in observed[sid] and getattr(phase, "elapsed_minutes", None):
                elapsed[sid][key] = Fraction(phase.elapsed_minutes)
            master = snap.job_facts.get(phase.job)
            if master and master.description:
                names[sid][key.job.native_id] = master.description
        del snap

    def attribution(phase, instant):
        shift = lifecycle._offplan_window(registry, None, instant)
        sid = source(shift)
        default = planned.get((shift.shift_id, phase)) if shift else None
        return owners[sid].get(phase, default), standards[sid].get(phase)

    return SimpleNamespace(
        known=known,
        source=source,
        attribution=attribution,
        intervals=intervals,
        worked_phases=worked_phases,
        elapsed=elapsed,
        standards=standards,
        attendance=_partition(facts.attendance, "shift_id"),
        owners=owners,
        names=names,
    )


def _cut(services, at, run):
    """Keep at most one expanded source snapshot in the replay cache."""
    from zoneinfo import ZoneInfo

    from focus.calendar import ShiftPolicy, parse_shift_id
    from focus.performance import reported_reasons

    scope = services.settings.scope_key
    repo = Observations(services.repositories.plans.store)
    if run is None:
        run = repo.latest_at(scope, at)
    elif run.scope != scope or run.as_of != at or run != repo.read_run(scope, run.id):
        raise SqlError("OBSERVATION_RECEIPT_MISMATCH")
    facts = _sealed_history(repo, scope, run, at)
    prior = set(history.current_keys(services, as_of=at))
    zone = ZoneInfo(ShiftPolicy.from_policy(services.policies.planning).timezone)
    days = {e.effective_at.astimezone(zone).date() for e in facts.events}
    days.update(parse_shift_id(sid)[1] for _, sid in prior)
    registry = load_registry(services, at, observed_days=days).with_amendments(facts.amendments)
    snapshot = lru_cache(maxsize=1)(lambda sid: snapshot_for(services, sid))
    applicable = any(
        registry.is_of_record(g) and lifecycle.credit_deadline(g) <= at for g in registry.goals.values()
    )
    if not prior and not applicable and not facts.events:
        return SimpleNamespace(registry=registry, prior=prior, extra={}, unassigned=())
    data = _inputs(registry, facts, run, snapshot)
    credits = lifecycle.credit_completions(registry, facts.events, as_of=at, known_phases=data.known)
    # Only effective clock rows measure work. Lifecycle replay supplies verified
    # finish times. Rejected self-reports never affect either measurement.
    intervals_clean = run is not None and any(
        r.feed == "actual_intervals" and not r.quarantined for r in run.receipts
    )
    feedback = None
    if intervals_clean:
        feedback = {}
        for shift_id, rows in data.intervals.items():
            shift = registry.shifts[shift_id]
            sid = data.source(shift)
            feedback[shift_id] = ie_feedback.phase_overruns(
                shift.window,
                rows,
                elapsed=data.elapsed[sid],
                labor=data.standards[sid],
                owners=data.owners[sid],
                phases=credits.phases,
            )
    automatic = {}
    by_goal, relief = _shift_inputs(registry, facts, at, credits, run=run, automatic=automatic)
    # A floor report may arrive after the last sealed source pull. Only load the
    # independent blocker stream in that case. Never unseal additional source facts.
    reports = facts.events if run and run.as_of == at else repo.reports(scope, at)
    reported = reported_reasons.index(registry, scope, reports, at)
    additions = lifecycle.offplan_facts(
        registry,
        credits,
        teams={},
        efforts={},
        attribution=data.attribution,
        violations=facts.violations,
        intervals=facts.intervals,
        # A missed unit earned nothing. Its verified late completion still counts
        # once in the later shift. Physical segments already earned stay excluded.
        relieved=() if disruption.automatic_relief_enabled(registry.policy) else relief,
    )
    extra = defaultdict(list)
    unassigned = []
    for row in additions:
        if row.team and row.shift_id:
            extra[row.team, row.shift_id].append(row)
        else:
            unassigned.append(row)
    oos = _partition(
        lifecycle.oos_facts(registry, credits, facts.violations, facts.intervals), "goal_id"
    )
    return SimpleNamespace(
        registry=registry,
        run=run,
        intervals_clean=intervals_clean,
        feedback=feedback,
        snapshot=snapshot,
        by_goal=by_goal,
        automatic=automatic,
        reported=reported,
        extra=extra,
        prior=prior,
        unassigned=unassigned,
        oos=oos,
        data=data,
    )


def _evidence(cut, scope, team, shift, goal, plan, coverage):
    from focus.performance import diagnostics, reported_reasons

    units = cut.registry.units_for(goal) if goal else ()
    key = goal.id if goal else None
    facts, claims, reviews, approved, pending = cut.by_goal.get(key, ((), (), (), (), 0))
    links = cut.automatic.get(key, ())
    added = tuple(cut.extra[team, shift.shift_id])
    oos = tuple(cut.oos.get(key, ())) if goal else ()
    if links:
        confirmed = {claim.id for claim in claims if claim.cause == "LATE_PART"}
        rebound = {unit for unit, claim_id in links if claim_id in confirmed}
        if rebound:
            # Preserve the original claim and also explain the precise reason
            # for automatic relief in the permanent, bounded job projection.
            facts = tuple(
                replace(fact, reasons=(*fact.reasons, "WRONG_ETRAC_JOB"))
                if fact.unit_id in rebound
                else fact
                for fact in facts
            )
    facts, job_facts = reported_reasons.explain(
        units, facts, claims, cut.reported.get(key), cut.registry._effective
    )
    jobs = outcomes.job_rows(units, job_facts, added, oos, claims)
    tiers = {u.id: u.tier for u in units}
    # A clock interval proves work even without completion. A late stand-in cannot
    # establish the original promise, and rejected intervals can conceal touches.
    countable = plan and not plan.stand_in and goal and not coverage and cut.intervals_clean
    diagnostic = {
        "ie_feedback": cut.feedback.get(shift.shift_id, {}).get(team, ie_feedback.Overruns(0, ()))
        if countable and cut.feedback is not None
        else None,
        "promises": diagnostics.promise_coverage(goal, cut.data.worked_phases[shift.shift_id])
        if countable
        else None,
        "swap": diagnostics.swap_watch(facts, added, tiers=tiers) if plan and not coverage else None,
        "executability": diagnostics.shift_executability(facts, claims, reviews, automatic_links=links)
        if plan and not coverage
        else None,
    }
    sid = cut.data.source(shift)
    snap = cut.snapshot(sid) if plan else None
    names = cut.data.names[sid]
    projection = outcomes.record(
        scope=scope,
        team=team,
        shift=shift,
        goal=goal,
        plan=plan,
        snapshot=snap,
        jobs=jobs,
        diagnostics=diagnostic,
        intervals=cut.data.intervals[shift.shift_id],
        attendance=cut.data.attendance[shift.shift_id],
        teams=cut.data.owners[sid],
        interval_covered=cut.run is not None
        and not any(r.startswith("COVERAGE_ACTUAL_INTERVALS_") for r in coverage),
    )
    return {
        "shift": projection,
        "unit_facts": facts,
        "offplan": added,
        "oos": oos,
        "coverage": coverage,
        "pending_claims": pending,
        "relieved": approved,
        "automatic_relief": links,
        "claims": tuple(
            {
                "claim_id": c.id,
                "cause": c.cause,
                "status": c.status,
                "origin_team": c.origin_team,
                "units": c.units,
            }
            for c in claims
        ),
        "decisions": tuple(
            {
                "decision_id": d.id,
                "claim_ids": d.claim_ids,
                "decision": d.decision,
                "approved_units": d.approved_units,
            }
            for d in reviews
        ),
        "job_names": {j.soi: names[j.soi] for j in jobs if j.soi in names},
    }


def _save(services, cut, at, team, shift_id):
    registry = cut.registry
    shift = registry.shifts[shift_id]
    goal = registry.goal_of_record(team, shift_id)
    plan = registry.plan_of_record(team, shift)
    deadline = lifecycle.credit_deadline(goal) if goal else shift.window.end
    if deadline > at:
        raise SqlError("WINDOW_OPEN")
    scope = services.settings.scope_key
    coverage = (
        actuals.coverage_reasons(cut.run, deadline, policy=services.policies.grading)
        if plan
        else ("NO_OBLIGATION_PLAN",)
    )
    evidence = _evidence(cut, scope, team, shift, goal, plan, coverage)
    policy = services.policies.grading
    components = score.components(evidence["unit_facts"], evidence["offplan"], evidence["oos"], policy)
    notes = coverage
    if evidence["pending_claims"]:
        notes += ("CLAIMS_PENDING_REVIEW: " + str(evidence["pending_claims"]),)
    if any("NO_REASON_ON_RECORD" in row.reasons for row in evidence["unit_facts"]):
        notes += ("NO_REASON_ON_RECORD",)
    series = history.series(services, team, shift_id)
    proof = content_sha256(evidence)
    members = content_sha256((goal, registry.amendments.get(goal.id, ())) if goal else ())
    for attempt in range(3):
        try:
            version, previous = history.current(services, series) or (0, None)
            if previous and previous.knowledge_time_utc > at:
                raise SqlError("EVALUATION_KNOWLEDGE_REGRESSION")
            evaluation = score.build_evaluation(
                scope_key=scope,
                series_key=series,
                revision=version + 1,
                supersedes=previous.evaluation_id if previous else None,
                goal_id=goal.id if goal and (goal.units or goal.id in registry.amendments) else None,
                team=team,
                shift_id=shift_id,
                cutoff_utc=deadline,
                knowledge_time_utc=at,
                policy=policy,
                goal_set_sha=members,
                evidence_sha=proof,
                components=components,
                coverage_reasons=notes,
            )
            return history.append(services, evaluation, evidence, expected_version=version)
        except SqlError as exc:
            if attempt == 2 or exc.code not in ("HEAD_MOVED", "EVALUATION_SERIES_LOCK_UNAVAILABLE"):
                raise


def evaluate_cut(services, as_of, *, run=None, team=None, shift_id=None):
    if services.settings.role != "evaluator":
        raise SqlError("ROLE_MISMATCH")
    at = as_utc(as_of)
    cut = _cut(services, at, run)
    registry = cut.registry
    if shift_id is not None and shift_id not in registry.shifts:
        raise SqlError("BAD_SHIFT")
    if shift_id and team:
        if (
            (team, shift_id) not in cut.prior
            and (team, shift_id) not in cut.extra
            and not any(
                g.team == team and g.shift_id == shift_id and registry.is_of_record(g)
                for g in registry.goals.values()
            )
        ):
            raise SqlError("GOAL_NOT_FOUND")
        keys = {(team, shift_id)}
    else:
        keys = cut.prior | {
            (g.team, g.shift_id)
            for g in registry.goals.values()
            if registry.is_of_record(g) and lifecycle.credit_deadline(g) <= at
        }
        for name, sid in cut.extra:
            g = registry.goal_of_record(name, sid)
            if (lifecycle.credit_deadline(g) if g else registry.shifts[sid].window.end) <= at:
                keys.add((name, sid))
        if shift_id:
            if registry.shifts[shift_id].window.end > at or any(
                g.shift_id == shift_id
                and registry.is_of_record(g)
                and lifecycle.credit_deadline(g) > at
                for g in registry.goals.values()
            ):
                raise SqlError("WINDOW_OPEN")
            keys = {k for k in keys if k[1] == shift_id}
        if team is not None:
            keys = {k for k in keys if k[0] == team}
    results = []
    for name, sid in sorted(keys, key=lambda k: (k[1], k[0])):
        results.append(_save(services, cut, at, name, sid))
    return results, len(cut.unassigned)


def evaluate_shift(team, shift, as_of, services):
    rows, _ = evaluate_cut(services, as_of, team=team, shift_id=getattr(shift, "shift_id", shift))
    return rows[0].evaluation


def evaluate_all(services, as_of):
    return [row.evaluation for row in evaluate_cut(services, as_of)[0]]


def canonical(team, shift, services):
    return history.canonical(services, team, getattr(shift, "shift_id", shift))
