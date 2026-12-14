"""Current executable readiness. A checked decision never alters the accepted plan."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256

from focus.calendar import CalendarService, shift_containing
from focus.codec import strict_loads
from focus.contracts.planning import Assignment, CandidatePlan
from focus.data.dispatch_store import DispatchCheck, DispatchStore
from focus.data.incumbent_store import accepted_artifact
from focus.data.parts import release_floor
from focus.data.publication_store import accepted_plan, finalization
from focus.data.snapshot_store import _DispatchReplay
from focus.data.sql import SqlError
from focus.eligibility import Eligibility, HoldingIndex, Reason
from focus.engine.ledger import counted_duty_kinds
from focus.ids import digest_id, require_id
from focus.reasons import REASONS, RuleDecision
from focus.timebase import as_utc, ceil_minute, to_minute
from focus.validation.dispatch import validate_dispatch_batch
from focus.validation.input import ValidationInput
from focus.validation.publication import publication_capability
from focus.validation.stored import StoredCut, load_cut, persist_receipt

_EXEC = "EXECUTABLE"
_CONFLICT = "VALIDATION_ID_REUSED_WITH_DIFFERENT_CONTENT"


def dispatch_max_age(policy) -> timedelta:
    """The worker and the read-only display use the same freshness limit."""
    return timedelta(hours=policy.int("dispatch.max_source_age_hours"))


def _decision(code, evidence=()):
    reason = REASONS[code]
    return RuleDecision(code, reason.status, reason.description, evidence)


@dataclass(frozen=True, slots=True)
class RankedAction:
    assignment_id: str
    rank: int
    decision: RuleDecision


class CurrentFacts:
    """Indexes local to one immutable pair of cuts and one check instant.

    Only the worker resolves the scoped pointers. These pure views serve the
    team ranking. Independent validation rederives the proof for each request.
    """

    def __init__(
        self,
        plan_id: str,
        plan: CandidatePlan,
        snapshot,
        current,
        at: datetime,
        *,
        targets=None,
        inputs=None,
    ):
        self.plan_id = require_id(plan_id, "PLN")
        self.plan = plan
        self.snapshot = snapshot
        self.current = current
        self.at = as_utc(at)
        self.max_age = dispatch_max_age(current.policy)
        self.blockers = frozenset(
            g.code
            for g in current.gaps
            if g.effect.startswith("BLOCKS") and g.scope in {"RUN", "POLICY", "DATASET"}
        )
        sections = current.sections
        calendar = sections["calendars"]
        self.calendar = CalendarService(calendar.calendars, calendar.shift_policy, current.site)
        self.shifts = {s.id: s for s in calendar.shifts}
        facts = sections["qualifications"]
        self.eligibility = Eligibility(
            current.id,
            current.policy.semantic_sha,
            HoldingIndex(facts.holdings),
            facts.requirements,
            {},
        )
        self.phases = {p.id: p for p in sections["phases"]}
        self.inspected = {p.job for p in self.phases.values() if p.kind not in ("WORK", "RELEASE")}
        self.prior = (
            {p.id: p for p in snapshot.sections["phases"]} if snapshot is not current else self.phases
        )
        self.incoming = defaultdict(list)
        for e in sections["graph"].edges:
            if e.hard:
                self.incoming[e.succ].append(e)
        # A dropped edge is not an observed release. Preserve the accepted
        # conditions, including lag and concurrency mode, when a feed changes.
        if snapshot is not current:
            for e in snapshot.sections["graph"].edges:
                if e.hard and not any(
                    (v.id, v.concurrency_mode) == (e.id, e.concurrency_mode)
                    for v in self.incoming.get(e.succ, ())
                ):
                    self.incoming[e.succ].append(e)
        self.releases = {m.id: m for m in sections["graph"].release_milestones}
        self.shortages = defaultdict(list)
        for row in sections["parts"].shortages:
            for job in row.scope_keys if row.used_on_job is not None else (row.line,):
                self.shortages[job].append(row)
        chosen = set(targets) if targets is not None else {a.id for a in plan.assignments}
        selected = {(a.pool.team, a.shift_id) for a in plan.assignments if a.id in chosen}
        self.actions = {}
        self.groups = defaultdict(list)
        self.teams = defaultdict(list)
        self.active = defaultdict(set)
        self.locks = defaultdict(list)
        pools = sections["pools"].book
        counted = counted_duty_kinds(current.policy)
        for a in plan.assignments:
            if (a.pool.team, a.shift_id) not in selected:
                continue
            if a.id in self.actions:
                raise SqlError("ASSIGNMENT_NOT_UNIQUE")
            self.actions[a.id] = a
            self.teams[a.pool.team, a.shift_id].append(a)
            self.groups[a.phase].append(a)
            job = a.phase.job.id
            if (
                job in current.census.verified_complete
                and (current.job_facts[job].actual_complete or current.cutoff) <= a.start
            ):
                continue
            if "WORK" not in counted:
                continue
            for seat in a.crew:
                person = seat.person.id
                pool = pools.person_pool(person, a.shift_id)
                if pool:
                    self.active[pool].add(person)
        for duty in sections["workforce"].locked_duty:
            self.locks[duty.person].append(duty)
            shift = shift_containing(to_minute(duty.start), calendar.shift_policy, current.site)
            if shift and duty.kind in counted:
                pool = pools.person_pool(duty.person, shift.id)
                if pool:
                    self.active[pool].add(duty.person)
        for group in self.groups.values():
            group.sort(key=lambda a: a.segment)
        # The Team Lead ranking cannot mark an action ready when independent
        # validation would refuse it. Keep proof payloads only for requested
        # rows, and a compact veto for the rest of the same team shift.
        keys = [a.id for rows in self.teams.values() for a in rows]
        proofs = validate_dispatch_batch(
            snapshot,
            snapshot.policy,
            plan,
            assignment_ids=keys,
            current_snapshot=current,
            at=self.at,
            inp=inputs or ValidationInput.build(current, snapshot.policy, _EXEC),
        )
        self.proofs = {}
        self.vetoes = {}
        for ident, proof in zip(keys, proofs, strict=True):
            if ident in chosen:
                self.proofs[ident] = proof
            if not proof.valid:
                self.vetoes[ident] = next(
                    (
                        v.code
                        for v in proof.violations
                        if v.code in REASONS and REASONS[v.code].status == "denied"
                    ),
                    "INDEPENDENT_RECHECK_FAILED",
                )


def _crew(action, phase, group, facts):
    if len(phase.role_demands) != 1:
        return _decision("CREW_INCOMPLETE")
    (role,) = phase.role_demands
    if role.count != len(action.crew):
        return _decision("CREW_SIZE_CHANGED")
    if role.team != action.pool.team or any(s.role != role.role for s in action.crew):
        return _decision("CREW_INCOMPLETE")
    sections = facts.current.sections
    book = sections["pools"].book
    shift = facts.shifts.get(action.shift_id)
    if not shift:
        return _decision("SHIFT_WINDOW_CLOSED")
    pool = book.pool_for(role.team, shift)
    people = sections["workforce"]
    start = to_minute(max(facts.at, action.start))
    end = to_minute(group[-1].end)
    for seat in action.crew:
        person = seat.person.id
        member = book.member(pool.id, person) if pool else None
        key = person, shift.start_date, shift.number
        mark = people.attendance.get((shift.start_date, shift.number, person))
        if (
            not member
            or not member.executable
            or person not in pool.purpose_members[_EXEC]
            or person not in people.people
            or key in people.leave
            or mark
            and not mark.present
        ):
            return _decision("ATTENDANCE_WITHDRAWN")
        cert = facts.eligibility.check_bundle(person, role.bundle, start, end)
        if cert.status == "unknown":
            return cert
        if cert.status != "allowed":
            failure = {
                reason
                for row in facts.eligibility.explain(person, role.bundle, start, end)
                if row.satisfied_by is None
                for _, reason in row.reasons
            }
            if failure & {Reason.REVOKED, Reason.STATUS_REVOKED}:
                return _decision("CERT_REVOKED", cert.evidence)
            if Reason.EXPIRES_DURING_INTERVAL in failure:
                return _decision("CERT_EXPIRES_DURING_WORK", cert.evidence)
            return _decision("CERT_NOT_HELD", cert.evidence)
        for item in group:
            left, right = to_minute(item.start), to_minute(item.end)
            in_regular = any(l <= left and right <= r for l, r in member.regular_windows)
            if not in_regular and not (
                member.ot_window and member.ot_window[0] <= left and right <= member.ot_window[1]
            ):
                return _decision("SHIFT_WINDOW_CLOSED")
    if len(facts.active.get(pool.id, ())) > pool.activation_cap[_EXEC]:
        return _decision("ACTIVATION_CAP")
    return None


def _satisfied(edge, pred, current, start, end):
    """Only observed starts and releases unlock dependencies at dispatch time."""
    if pred is None or pred.job not in current.job_facts:
        return False
    job = current.job_facts[pred.job]
    complete = pred.job in current.census.verified_complete
    began = pred.actual_start if not complete else None
    if pred.sequence_in_job == 0 or complete:
        began = job.actual_start or began
    finished = (job.actual_complete or current.cutoff) if complete else None
    if edge.concurrency_mode == "NO_OVERLAP":
        return finished is not None and finished <= min(current.cutoff, start)
    if edge.concurrency_mode:
        if not began or began > current.cutoff:
            return False
        if edge.concurrency_mode == "SAME_START":
            return began == start
        return began <= start and (finished is None or start < finished)
    observed = finished if edge.type[0] == "F" else began
    bound = start if edge.type[1] == "S" else end
    return (
        observed is not None
        and observed <= current.cutoff
        and ceil_minute(observed) + edge.lag_minutes <= to_minute(bound)
    )


def _release(phase, start, end, facts):
    current = facts.current
    trigger = current.sections["inspections"].triggers.get(phase.job)
    if (trigger and trigger.ip_required and trigger.ip_hold_status != "SOURCED") or any(
        r.startswith("IP_HOLD_STATUS_UNKNOWN")
        for r in current.dispositions.reasons(phase.job, "executable_only")
    ):
        return _decision("QA_HOLD_OPEN")
    # Traverse reachable, unfinished ancestors with an explicit stack. The search
    # never crosses to another line just because a task label matches.
    pending = [phase.id]
    seen = set()
    jobs = {phase.job, phase.line}
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        seen.add(key)
        for edge in facts.incoming.get(key, ()):
            if edge.rule == "PART_RELEASE":
                milestone = facts.releases.get(edge.pred)
                if not milestone:
                    return _decision("PART_NOT_RECEIVED", edge.evidence)
                floor, _, _ = release_floor(milestone, _EXEC)
                if floor is None or floor > to_minute(start):
                    code = "SHORTAGE_REOPENED" if milestone.reopened_at else "PART_NOT_RECEIVED"
                    return _decision(code, edge.evidence)
                continue
            pred = facts.phases.get(edge.pred)
            if pred is None:
                prior = facts.prior.get(edge.pred)
                if prior and prior.job in current.census.verified_complete:
                    pred = prior
            if pred is None or pred.line != phase.line:
                return _decision("PREDECESSOR_INCOMPLETE", edge.evidence)
            if key == phase.id and not _satisfied(edge, pred, current, start, end):
                code = (
                    "QA_HOLD_OPEN"
                    if pred.kind in ("IP_QA", "FINAL_QA", "OTHER_BUYOFF")
                    or pred.kind == "RELEASE"
                    and pred.job in facts.inspected
                    else "PREDECESSOR_INCOMPLETE"
                )
                return _decision(code, edge.evidence)
            jobs.add(pred.job)
            if pred.job not in current.census.verified_complete:
                pending.append(pred.id)
    for job in sorted(jobs, key=str):
        for row in facts.shortages.get(job, ()):
            if row.reopened_at:
                return _decision("SHORTAGE_REOPENED", (row.evidence,))
            if (
                row.used_on_job is None
                or not row.received_at
                or row.received_at > min(current.cutoff, start)
            ):
                return _decision("PART_NOT_RECEIVED", (row.evidence,))
    return None


def assess_action(assignment: Assignment, current: CurrentFacts) -> RuleDecision:
    """First operational blocker, separately from the exhaustive DISPATCH proof."""
    a, facts = assignment, current
    snap = facts.current
    if (
        facts.actions.get(a.id) != a
        or (a.pool.team, a.shift_id) not in facts.teams
        or facts.plan.purpose != _EXEC
        or a.purpose != _EXEC
        or a.conditional_reasons
        or facts.plan.snapshot_id != facts.snapshot.id
        or snap.scope != facts.snapshot.scope
    ):
        return _decision("NOT_EXECUTABLE_CAPABILITY")
    workers = snap.sections["workforce"].people
    for seat in a.crew:
        row = workers.get(seat.person.id)
        if (
            seat.person.namespace.startswith("virtual:")
            or row
            and (
                row.synthetic
                or row.origin == "SYNTHETIC_VIRTUAL"
                or row.purpose_scope == "FORECAST_ONLY"
            )
        ):
            return _decision("SYNTHETIC_RESOURCE")
    if not facts.snapshot.cutoff <= snap.cutoff <= facts.at:
        return _decision("SOURCE_CLOCK_MISMATCH")
    if facts.at - snap.cutoff > facts.max_age:
        return _decision("SOURCE_STALE")
    for reason in ("SOURCE_CLOCK_UNKNOWN", "SOURCE_STALE", "CAPTURE_SKEW"):
        if reason in facts.blockers:
            return _decision(reason)
    if facts.at >= a.end:
        return _decision("ASSIGNMENT_ELAPSED")
    phase = facts.phases.get(a.phase.id)
    if not phase or phase.status != "OPEN":
        return _decision("NOT_EXECUTABLE_CAPABILITY")
    group = facts.groups[a.phase]
    if denied := _crew(a, phase, group, facts):
        return denied
    start, end = max(a.start, facts.at), group[-1].end
    if denied := _release(phase, start, end, facts):
        return denied
    shift = facts.shifts[a.shift_id]
    if facts.calendar.eligible(phase.line, shift).status != "allowed":
        return _decision("CALENDAR_NOT_WORKING")
    remaining = sum(
        max(0, to_minute(s.end) - max(ceil_minute(facts.at), to_minute(s.start)))
        for s in group
        if s.segment >= a.segment
    )
    if remaining < phase.elapsed_minutes:
        return _decision("INSUFFICIENT_REMAINING_TIME")
    station = snap.census.by_id[phase.job].station or ""
    window = snap.sections["cs_facts"].cs_facts.get((phase.line, station))
    if (
        not window
        or window.status != "ADMITTED"
        or not window.earliest_at
        or group[0].start < window.earliest_at
        or window.hard_latest_at
        and end > window.hard_latest_at
    ):
        return _decision("CS_WINDOW_CLOSED")
    for seat in a.crew:
        if any(
            lock.start < s.end and max(s.start, facts.at) < lock.end
            for lock in facts.locks.get(seat.person.id, ())
            for s in group
            if s.segment >= a.segment
        ):
            return _decision("PERSON_OVERLAP")
    if (
        snap.dispositions.get(phase.job) != "ADMITTED"
        or snap.dispositions.conditional_any(phase.job)
        or snap.dispositions.executable_only_any(phase.job)
        or facts.blockers
    ):
        return _decision("NOT_EXECUTABLE_CAPABILITY")
    return _decision(facts.vetoes.get(a.id, "DISPATCH_OK"))


def recorded_readiness(check, now, age):
    """Preserve the recorded verdict without extending permission to start work."""
    checked_at = check["checked_at"] if check else None
    expired = False
    if checked_at:
        at = datetime.fromisoformat(checked_at)
        expired = at > now or now - at > age
    return {
        "rank": check["rank"] if check else None,
        "checked_at": checked_at,
        "last_dispatchable": check["allowed"] if check else None,
        "dispatchable": check["allowed"] if checked_at and not expired else None,
        "reasons": (check["reasons"] + (["DISPATCH_CHECK_STALE"] if expired else []))
        if check
        else None,
    }


@dataclass(frozen=True, slots=True)
class RecordedActions:
    """Scoped projection rows annotated with recorded_readiness, never dispatch authority."""

    plan_id: str
    rows: list[dict]


def ranked_actions(
    plan_id: str, team: str, shift_id: str, current: CurrentFacts | RecordedActions
) -> tuple[RankedAction, ...] | tuple[dict, ...]:
    """Use the accepted order for a fresh check, and its persisted rank for readers."""
    if plan_id != current.plan_id:
        raise SqlError("NOT_EXECUTABLE_CAPABILITY")
    if isinstance(current, RecordedActions):
        if any((r["team"], r["shift_id"]) != (team, shift_id) for r in current.rows):
            raise SqlError("NOT_EXECUTABLE_CAPABILITY")
        return tuple(
            sorted(
                current.rows,
                key=lambda r: (
                    r["dispatchable"] is not True,
                    r["rank"] is None,
                    r["rank"],
                    r["start"],
                    r["assignment_id"],
                ),
            )
        )
    rows = [(a, assess_action(a, current)) for a in current.teams.get((team, shift_id), ())]
    rows.sort(key=lambda r: (r[1].status != "allowed", r[0].start, r[0].id))
    return tuple(RankedAction(a.id, i, decision) for i, (a, decision) in enumerate(rows, 1))


def _accepted(services, head):
    """Read only the incumbent at the authorized head. No app HMAC key is needed."""
    from focus.publication.serializer import bindings_from_document, read_document

    plans = services.repositories.plans
    scope = services.settings.scope_key
    accepted = accepted_plan(plans, scope, head.plan_id)
    finalized = finalization(plans, scope, _EXEC, head.plan_id)
    if (
        accepted.purpose != _EXEC
        or accepted.accepted_at != head.accepted_at
        or not finalized
        or finalized[0] != head.version
        or finalized[1] < accepted.accepted_at
        or services.settings.mode == "live"
        and accepted.key_id.startswith("TEST-")
    ):
        raise SqlError("NOT_EXECUTABLE_CAPABILITY")
    artifact = accepted_artifact(plans.store, scope, _EXEC, max_bytes=plans.limit)
    if not artifact or artifact.plan_id != head.plan_id:
        raise SqlError("PLAN_HEAD_MOVED")
    policy = services.policies.planning
    if (
        artifact.scope != scope
        or artifact.purpose != _EXEC
        or artifact.raw is None
        or artifact.policy_sha != policy.semantic_sha
        or artifact.policy_id not in (None, policy.policy_id)
        or sha256(artifact.raw).hexdigest() != accepted.content_sha
    ):
        raise SqlError("ACCEPTED_PLAN_MISMATCH")
    try:
        doc = read_document(artifact.raw)
        plan = doc["plan"]
        bindings = bindings_from_document(doc, accepted.content_sha, stage_id=accepted.stage_id)
    except (ValueError, KeyError, TypeError, RecursionError):
        raise SqlError("ACCEPTED_PLAN_MISMATCH") from None
    receipt = plans.validation(scope, accepted.readback_validation_id)
    if (
        plan.id != accepted.candidate_id
        or plan.purpose != _EXEC
        or bindings.scope != scope
        or bindings.policy_sha != policy.semantic_sha
        or bindings.policy_id != policy.policy_id
        or receipt.id != accepted.readback_validation_id
        or publication_capability(plan, receipt, kind="READBACK", expected=bindings)
    ):
        raise SqlError("NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES")
    return plan, bindings, finalized[1]


def _cuts(services, plan, bindings, source, replay):
    def read(sid, *, current=False):
        if replay is None:
            return load_cut(services, sid, _EXEC)
        snapshot = replay.read(services, sid, current=current)
        return StoredCut(
            snapshot,
            ValidationInput.build(snapshot, services.policies.planning, _EXEC),
            services.repositories.plans.store,
        )

    original = read(plan.snapshot_id)
    snap = original.snapshot
    if (
        snap.source_manifest_sha != bindings.manifest_sha
        or snap.source_run_id != bindings.source_run_id
        or snap.namespace != services.settings.mode.upper()
    ):
        raise SqlError("ACCEPTED_PLAN_MISMATCH")
    if source.run_id == snap.source_run_id:
        cut = original
    else:
        evidence = services.repositories.sources.read_evidence(source.run_id)
        try:
            identity = "SNP-" + strict_loads(evidence.manifest)["snapshot"]["content_sha"]
        except (ValueError, KeyError, TypeError):
            raise SqlError("CURRENT_SOURCE_INVALID") from None
        cut = read(identity, current=True)
    if source.run_id != cut.snapshot.source_run_id or source.cutoff_utc != cut.snapshot.cutoff:
        raise SqlError("CURRENT_SOURCE_INVALID")
    return snap, cut


def _record(services, store, head, source, facts, row):
    plan = facts.plan
    action = facts.actions[row.assignment_id]
    proof = facts.proofs[action.id]
    reasons = []
    if row.decision.status != "allowed":
        reasons.append(row.decision.code)
    reasons.extend(v.code for v in proof.violations)
    if proof.required_skips:
        reasons.append("REQUIRED_SKIPS")
    conflict = None
    try:
        persist_receipt(
            services.repositories,
            proof,
            plan,
            scope=services.settings.scope_key,
            at=facts.at,
            assignment_id=action.id,
            current_source_run_id=source.run_id,
        )
    except SqlError as exc:
        if exc.code != _CONFLICT:
            raise
        # VAL identity omits the clock. An elapsed interval or ageing evidence
        # can change the proof under an existing immutable ID. Refuse use until
        # a new source cut, even when the older receipt was clean.
        conflict = proof
        reasons.append(_CONFLICT)
    identifier = digest_id("DCK", (facts.plan_id, action.id, facts.at))
    allowed = row.decision.status == "allowed" and proof.valid and conflict is None
    check = DispatchCheck(
        identifier,
        facts.plan_id,
        action.id,
        action.shift_id,
        action.pool.team,
        row.rank,
        source.run_id,
        allowed,
        tuple(dict.fromkeys(reasons)),
        facts.at,
        proof.id,
        None if allowed else digest_id("RPR", identifier),
        conflict,
    )
    store.record(check, head.version, source.version)
    return check


def _dispatch(services, plan_id, assignments, teams, *, replay=None):
    cfg, repos = services.settings, services.repositories
    if cfg.role != "app":
        raise SqlError("APP_ROLE_REQUIRED")
    require_id(plan_id, "PLN")
    if not 1 <= len(assignments) <= 50:
        raise SqlError("INVALID_ASSIGNMENTS")
    for key in assignments:
        require_id(key, "ASG")
    if len(set(assignments)) != len(assignments):
        raise SqlError("INVALID_ASSIGNMENTS")
    head = repos.plans.head(cfg.scope_key, _EXEC)
    if not head or head.plan_id != plan_id:
        raise SqlError("NOT_EXECUTABLE_CAPABILITY")
    store = DispatchStore(repos.plans.store, cfg.scope_key)
    authorized = store.authorize(plan_id, assignments, teams)
    source = repos.sources.head(cfg.scope_key)
    if not source:
        raise SqlError("SOURCE_HEAD_REQUIRED")
    plan, bindings, finalized_at = _accepted(services, head)
    snap, cut = _cuts(services, plan, bindings, source, replay)
    at = as_utc(services.clock.now())
    if at < finalized_at:
        raise SqlError("PLAN_NOT_FINALIZED_AT_CHECK")
    facts = CurrentFacts(plan_id, plan, snap, cut.snapshot, at, targets=assignments, inputs=cut.inputs)
    if any(
        ident not in facts.actions or facts.actions[ident].pool.team != authorized[ident]
        for ident in assignments
    ):
        raise SqlError("ASSIGNMENT_NOT_FOUND")
    # An assignment's position is among all its team's actions in the same
    # shift, including those the worker was not asked to recheck.
    ranked = {
        r.assignment_id: r
        for team, shift in facts.teams
        for r in ranked_actions(plan_id, team, shift, facts)
        if r.assignment_id in authorized
    }
    checks = tuple(_record(services, store, head, source, facts, ranked[key]) for key in assignments)
    from focus.performance.amendments import dispatch_proposals

    dispatch_proposals(services, facts, head, source)
    return checks


def _dispatch_batches(services, plan_id, ids, teams, *, batch_size=50):
    """One opt-in fixture board invocation. Each batch is a new authorized dispatch."""
    if type(batch_size) is not int or not 1 <= batch_size <= 50:
        raise SqlError("INVALID_ASSIGNMENTS")
    # This path is scoped to the one team represented by the synthetic lead.
    if type(teams) is not frozenset or len(teams) != 1:
        raise SqlError("ROLE_MISMATCH")
    ids = tuple(ids)
    for key in ids:
        require_id(key, "ASG")
    if not ids or len(set(ids)) != len(ids):
        raise SqlError("INVALID_ASSIGNMENTS")
    replay = _DispatchReplay(services)
    try:
        checks = []
        for start in range(0, len(ids), batch_size):
            checks.extend(
                _dispatch(services, plan_id, ids[start : start + batch_size], teams, replay=replay)
            )
        return checks
    finally:
        replay.close()


def dispatch_check(services, plan_id: str, assignment_id: str) -> DispatchCheck:
    """Trusted app worker entry point. A refusal is an append-only operational fact."""
    return _dispatch(services, plan_id, (assignment_id,), None)[0]


def worker_dispatch_check(services, run):
    """Process a scoped command with 1–50 assignments, never a caller-supplied grant."""
    if (
        services.settings.role != "app"
        or run.role != "app"
        or run.kind != "dispatch_check"
        or run.scope_key != services.settings.scope_key
        or run.run_id != digest_id("WRK", (run.kind, run.scope_key, run.idempotency_key))
        or run.cancel_requested_at is not None
    ):
        raise SqlError("ROLE_MISMATCH")
    try:
        request = strict_loads(run.request_payload)
        body, authority = request["body"], request["_server"]
        scope = authority["scope"]
        if (
            request.keys() != {"op", "body", "_server"}
            or request["op"] != "create_dispatch_check"
            or set(body) != {"idempotency_key", "plan_id", "assignment_ids"}
            or body["idempotency_key"] != run.idempotency_key
            or not isinstance(body["assignment_ids"], list)
            or authority["requested_by"] != run.requested_by
            or not isinstance(authority["grants"], list)
            or not set(authority["grants"]) & {"team_lead", "manager"}
            or type(scope["all_teams"]) is not bool
            or not isinstance(scope["teams"], list)
            or not all(isinstance(t, str) for t in scope["teams"])
        ):
            raise SqlError("INVALID_DISPATCH_REQUEST")
        teams = None if scope["all_teams"] else frozenset(scope["teams"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SqlError("INVALID_DISPATCH_REQUEST") from None
    checks = _dispatch(services, body["plan_id"], body["assignment_ids"], teams)
    return {
        "status": "ok",
        "plan_id": body["plan_id"],
        "checks": [
            {
                "id": c.id,
                "assignment_id": c.assignment_id,
                "checked_at": c.checked_at,
                "rank": c.rank,
                "allowed": c.allowed,
                "reasons": c.reasons,
                "repair_request_id": c.repair_request_id,
                "source_run_id": c.source_run_id,
                "validation_id": c.validation_id,
                "validation_persisted": c.validation_persisted,
            }
            for c in checks
        ],
    }
