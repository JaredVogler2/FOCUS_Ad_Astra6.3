"""Independent assignment proofs against an immutable source cut. No optimizer state."""

from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
from hashlib import sha256
from time import perf_counter_ns
from types import SimpleNamespace

from focus.contracts.planning import ValidationReceipt
from focus.ids import digest_id, require_id
from focus.timebase import as_utc, ceil_minute, from_minute, to_minute
from focus.validation.assignments import _calendar, _evidence
from focus.validation.capability import check_cs
from focus.validation.dependencies import _shortage
from focus.validation.duty import _minutes, _rebuild
from focus.validation.input import ValidationInput
from focus.validation.plan import VALIDATOR_VERSION, _hashes, _lineage, _receipt, _Run

DISPATCH_CHECKS = (
    "V1",
    "V2",
    "V3",
    "V4",
    "V5",
    "V6",
    "V7",
    "V8",
    "V9",
    "E_LINEAGE",
    "E_CS",
    "E_CAPABILITY",
)


class _Batch:
    """Bound to one call. Never accept external digests or cache a verdict.

    Share scans of the exact candidate, original cut and admitted current
    facts. Keep the requested subset of old phases and gates. Each action
    still gets a fresh _Run, counters, independent checks and receipt.
    """

    def __init__(self, snapshot, plan, ids, inp):
        self.hashes = _hashes(plan)
        self.snapshot_sha = sha256(snapshot.payload.raw).hexdigest()
        self.actions = defaultdict(list)
        for row in plan.assignments:
            if row.id in ids:
                self.actions[row.id].append(row)
        targets = {a.phase for rows in self.actions.values() for a in rows}
        self.groups = defaultdict(list)
        for row in plan.assignments:
            if row.phase in targets:
                self.groups[row.phase].append(row)
        for group in self.groups.values():
            group.sort(key=lambda a: a.segment)
        wanted = {key.transport_id for key in targets}
        self.incoming = defaultdict(list)
        for edge in snapshot.sections["graph"].edges:
            if edge.hard and edge.succ in wanted:
                self.incoming[edge.succ].append(edge)
        self.original = {}
        self.jobs = {}
        missing = {
            e.pred for key in wanted for e in inp.incoming.get(key, ()) if e.pred not in inp.phases
        }
        missing.update(
            e.pred for rows in self.incoming.values() for e in rows if e.pred not in inp.phases
        )
        for phase in snapshot.sections["phases"]:
            if phase.key in targets:
                self.original.setdefault(phase.key, phase)
            if phase.id in missing:
                self.jobs[phase.id] = phase.job
        self.ordered = wanted.intersection(inp.order)
        self.duties = {}


def _authority(snapshot, inp, action, group, at, run, batch):
    current = inp.snapshot
    book = current.dispositions
    key = run.ident(action.phase)
    p = inp.phases.get(key)
    job = action.phase.job.id
    run.counts["E_CAPABILITY"] += 1
    for gap in current.gaps:
        if gap.scope in {"RUN", "DATASET", "POLICY"} and gap.effect.startswith("BLOCKS"):
            run.report("E_CAPABILITY", gap.code, "ASSIGNMENT", action.id, gap.dataset or gap.code)
    if (
        p is None
        or p.status != "OPEN"
        or p.key != action.phase
        or book.get(job) != "ADMITTED"
        or book.executable_only_any(job)
        or book.conditional_any(job)
        or action.conditional_reasons
        or action.purpose != "EXECUTABLE"
        or run.plan.purpose != "EXECUTABLE"
        or "path" in run.plan.receipt
    ):
        run.report("E_CAPABILITY", "NOT_EXECUTABLE_CAPABILITY", "ASSIGNMENT", action.id)
    run.counts["V1"] += len(group)
    original = (
        batch.original.get(action.phase)
        if batch
        else next((x for x in snapshot.sections["phases"] if x.key == action.phase), None)
    )
    if original is None or any(
        a.id != digest_id("ASG", (snapshot.id, key, i))
        or a.segment != i
        or a.crew != action.crew
        or a.pool != action.pool
        or a.shift_id != action.shift_id
        or a.pool.source_run_id != snapshot.source_run_id
        for i, a in enumerate(group, 1)
    ):
        run.report("V1", "IDENTITY_MISMATCH", "ASSIGNMENT", action.id)
    if p is None:
        run.report("V1", "UNKNOWN_PHASE", "ASSIGNMENT", action.id)
        run.skipped.update(dict.fromkeys(("V3", "V4", "E_CS"), "current phase unavailable"))
        return
    if (
        original
        and sum(to_minute(a.end) - to_minute(a.start) for a in group) != original.elapsed_minutes
    ):
        run.report("V1", "WORK_NOT_CONSERVED", "PHASE", key)
    if original and (
        p.hold_after_work_minutes != original.hold_after_work_minutes
        or p.buyoff_kind != original.buyoff_kind
        or p.sequence_in_job != original.sequence_in_job
        or p.elapsed_minutes > original.elapsed_minutes
        or (p.elapsed_minutes < original.elapsed_minutes and not current.job_facts[job].actual_start)
    ):
        run.report("V1", "PHASE_CHANGED", "PHASE", key)
    if at >= action.end:
        run.report("V4", "ASSIGNMENT_ELAPSED", "ASSIGNMENT", action.id)
    else:
        # Time spent on the clock isn't evidence of progress. Admission derives
        # the current phase length from observed remaining work for IN WORK jobs.
        # Only whole active minutes in this and later segments can still be used.
        now = ceil_minute(at)
        available = sum(
            max(0, to_minute(a.end) - max(now, to_minute(a.start)))
            for a in group
            if a.segment >= action.segment
        )
        if p.elapsed_minutes > available:
            run.report(
                "V4",
                "INSUFFICIENT_REMAINING_TIME",
                "ASSIGNMENT",
                action.id,
                f"{p.elapsed_minutes} minutes remaining, {available} active minutes available",
            )
    run.groups[key] = group
    # An in-progress action started against the original cut. A newer observation
    # cannot move that lower bound, but all calendar and CS facts must be current.
    _calendar(replace(inp, cutoff=ceil_minute(snapshot.cutoff)), p, group, run)
    check_cs(inp, run.plan, run)
    if any(v.check == "V3" for v in run.violations):
        run.report("V3", "CALENDAR_NOT_WORKING", "ASSIGNMENT", action.id)
    if any(
        v.check == "E_CS" or v.code in {"BEFORE_CS_EARLIEST", "AFTER_CS_HARD_LATEST"}
        for v in run.violations
    ):
        run.report("E_CS", "CS_WINDOW_CLOSED", "ASSIGNMENT", action.id)


def _failure(h, start, end):
    """Ordered individual holding reasons, reference 07 §8.1."""
    if h.status != "ACTIVE":
        return "STATUS_" + h.status
    if h.validity == "UNKNOWN" or h.valid_from is None:
        return "VALIDITY_UNKNOWN"
    if h.valid_from > start:
        return "NOT_YET_VALID"
    if h.valid_to is not None and h.valid_to < end:
        return "EXPIRED" if h.valid_to <= start else "EXPIRES_DURING_INTERVAL"
    if (
        h.revoked_at is not None
        and h.revoked_at < end
        or any(a < end and start < b for a, b in h.revoked_windows)
    ):
        return "REVOKED"
    return "VALID"


def _crew(snapshot, inp, action, group, at, run, batch):
    current = inp.snapshot
    job = action.phase.job.id
    p = inp.phases.get(run.ident(action.phase))
    workforce = current.sections["workforce"]
    facts = current.sections["qualifications"]
    if action.phase.kind == "WORK":
        requirement = facts.requirements.get(job)
        bundle = requirement.bundle if requirement else None
        estimate = current.sections["durations"].estimates.get(job)
        count = getattr(estimate, "crew_size", None)
        census = current.census.by_id.get(job)
        team, role = census.team if census else None, "MECHANIC"
    else:
        team, role, count, bundle = inp.rules.inspector_team, "INSPECTOR", 1, facts.inspector
    if count != len(action.crew):
        run.report("V5", "CREW_SIZE_CHANGED", "ASSIGNMENT", action.id)
    if (
        not p
        or not p.role_demands
        or (p.role_demands[0].team, p.role_demands[0].role, p.role_demands[0].count)
        != (team, role, count)
    ):
        run.report("V5", "ROLE_MISMATCH", "ASSIGNMENT", action.id)
    known = bundle is not None and bundle.census != "unknown"
    if not known:
        run.report("V5", "REQUIREMENTS_UNKNOWN", "ASSIGNMENT", action.id)
    # Availability and holding IDs are scoped to a source run. Rebind by
    # the full person key and the team/date/number, never by a stale evidence ID.
    pool = replace(action.pool, source_run_id=current.source_run_id)
    day, number = pool.shift_date, pool.shift_number
    shift = inp.shifts.get(action.shift_id)
    if (
        not shift
        or (pool.site, pool.team, day, number) != (current.site, team, shift.start_date, shift.number)
        or pool.id not in inp.pools
        or inp.pools[pool.id].shift_id != action.shift_id
    ):
        run.report("V5", "POOL_KEY_MISMATCH", "ASSIGNMENT", action.id)
    start, end = max(action.start, at), group[-1].end
    eligible = set()
    for seat in action.crew:
        run.counts["V5"] += 1
        person = run.person(seat.person)
        mark = workforce.attendance.get((day, number, person))
        before = len(run.violations)
        if seat.role != role:
            run.report("V5", "ROLE_MISMATCH", "PERSON", person)
        if person in inp.synthetic or seat.person.namespace.startswith("virtual:"):
            run.report("V5", "SYNTHETIC_RESOURCE", "PERSON", person)
        member = inp.windows.get((person, action.shift_id))
        if (
            not member
            or member.pool_id != pool.id
            or person not in inp.members.get(pool.id, ())
            or person not in workforce.people
            or not any(
                span.person == person
                and span.team == team
                and span.shift_number == number
                and span.from_date <= day
                and (span.to_date is None or day < span.to_date)
                for span in workforce.roster
            )
            or (person, day, number) in workforce.leave
            or mark is not None
            and not mark.present
        ):
            run.report("V5", "ATTENDANCE_WITHDRAWN", "PERSON", person)
        if not known or start >= end:
            continue
        for options in bundle.groups:
            if _evidence(inp, person, (options,), start, end) is not None:
                continue
            for cert in options:
                rows = inp.holdings.get((person, cert)) or (
                    h
                    for h in facts.holdings
                    if h.person == person and h.cert == cert and h.status != "ACTIVE"
                )
                reason = min((_failure(h, start, end) for h in rows), default="NOT_HELD")
                code = {
                    "REVOKED": "CERT_REVOKED",
                    "STATUS_REVOKED": "CERT_REVOKED",
                    "EXPIRES_DURING_INTERVAL": "CERT_EXPIRES_DURING_WORK",
                }.get(reason, "CERT_NOT_HELD")
                run.report("V5", code, "PERSON", person, f"{cert} {reason}")
        if before == len(run.violations):
            eligible.add(person)
    if len(eligible) != count or len(eligible) != len(action.crew):
        run.report("V5", "CREW_INCOMPLETE", "ASSIGNMENT", action.id)


def _released(inp, edge, pred, start, end):
    """Only observed events can unlock a phase. Planned finishes are not evidence."""
    facts = inp.snapshot.job_facts[pred.job]
    began = pred.actual_start or (facts.actual_start if pred.sequence_in_job == 0 else None)
    finished = None
    if pred.status == "COMPLETE" and pred.job in inp.snapshot.census.verified_complete:
        finished = facts.actual_complete or pred.actual_end or inp.snapshot.cutoff
    if edge.type in ("CONCURRENT", "NONCONCURRENT"):
        if edge.concurrency_mode == "NO_OVERLAP":
            return finished is not None and finished <= min(start, inp.snapshot.cutoff)
        if not began or began > inp.snapshot.cutoff:
            return False
        return (
            edge.concurrency_mode == "SAME_START"
            and began == start
            or edge.concurrency_mode == "REQUIRED_OVERLAP"
            and began <= start
            and (finished is None or start < finished)
        )
    event = finished if edge.type[0] == "F" else began
    bound = end if edge.type[1] == "F" else start
    return (
        event is not None
        and event <= inp.snapshot.cutoff
        and ceil_minute(event) + edge.lag_minutes <= to_minute(bound)
    )


def _dependencies(snapshot, inp, action, group, at, run, batch):
    key = run.ident(action.phase)
    start = max(action.start, at)
    jobs, releases, seen = {action.phase.job.id}, set(), set()
    # The source has no explicit retirement event for a hard edge. Keep every
    # accepted gate, including its lag, if the current graph silently drops or
    # weakens it. A new gate is checked in addition to the accepted gates.
    gates = {(e.id, e.concurrency_mode): e for e in inp.incoming.get(key, ())}
    previous = batch.incoming.get(key, ()) if batch else snapshot.sections["graph"].edges
    for edge in previous:
        if edge.hard and edge.succ == key:
            gates.setdefault((edge.id, edge.concurrency_mode), edge)
    accepted_jobs = batch.jobs if batch else {}
    missing = {e.pred for e in gates.values() if e.rule != "PART_RELEASE" and e.pred not in inp.phases}
    if missing and not batch:
        accepted_jobs = {p.id: p.job for p in snapshot.sections["phases"] if p.id in missing}
    pending = [key]
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        edges = gates.values() if node == key else inp.incoming.get(node, ())
        for edge in edges:
            if edge.rule == "PART_RELEASE":
                releases.add(edge.pred)
                continue
            run.counts["V2"] += 1
            pred = inp.phases.get(edge.pred)
            if pred is None and edge.pred in accepted_jobs:
                # The only phase of a verified-complete job is its RELEASE
                # anchor. Its observed event must still satisfy the original lag.
                prior = accepted_jobs[edge.pred]
                if prior in inp.snapshot.census.verified_complete:
                    pred = next((p for p in inp.by_job.get(prior, ()) if p.status == "COMPLETE"), None)
            if pred is None:
                run.report("V2", "PREDECESSOR_INCOMPLETE", "EDGE", edge.id)
                continue
            jobs.add(pred.job)
            if node == key and not _released(inp, edge, pred, start, group[-1].end):
                run.report("V2", "PREDECESSOR_INCOMPLETE", "EDGE", edge.id)
                if pred.kind in {"IP_QA", "FINAL_QA", "OTHER_BUYOFF"} or (
                    pred.kind == "RELEASE"
                    and any(p.kind not in {"WORK", "RELEASE"} for p in inp.by_job[pred.job])
                ):
                    run.report("V2", "QA_HOLD_OPEN", "PHASE", pred.id)
            if pred.status != "COMPLETE":
                pending.append(edge.pred)
    if key in inp.phases and key not in (batch.ordered if batch else inp.order):
        run.report("V2", "PRECEDENCE_CYCLE", "PHASE", key)
    sections = inp.snapshot.sections
    trigger = sections["inspections"].triggers.get(action.phase.job.id)
    book = inp.snapshot.dispositions
    if (trigger and trigger.ip_required and trigger.ip_hold_status != "SOURCED") or any(
        reason.startswith("IP_HOLD_STATUS_UNKNOWN")
        for reason in book.reasons(action.phase.job.id, "executable_only")
    ):
        run.counts["V2"] += 1
        run.report("V2", "QA_HOLD_OPEN", "PHASE", key)
    for row in sections["parts"].shortages:
        if not (
            row.release_id in releases
            or jobs.intersection(row.scope_keys)
            or row.used_on_job is None
            and row.line == action.phase.job.line
        ):
            continue
        run.counts["V9"] += 1
        releases.discard(row.release_id)
        state = _shortage(row, True, sections["calendars"].timezone)
        if row.reopened_at is not None:
            run.report("V9", "SHORTAGE_REOPENED", "ASSIGNMENT", action.id, str(row.record_id))
        if (
            row.used_on_job is None
            or state.blocked
            or state.floor is None
            or state.floor > to_minute(start)
        ):
            run.report("V9", "PART_NOT_RECEIVED", "ASSIGNMENT", action.id, str(row.record_id))
        if row.release_id not in inp.releases:
            run.report("V9", "PART_RELEASE_MISSING", "ASSIGNMENT", action.id, str(row.record_id))
    for key in releases:
        run.counts["V9"] += 1
        run.report("V9", "PART_EVIDENCE_MISSING", "ASSIGNMENT", action.id, key)


def _reservations(inp, group, run):
    """Rebuild occupancy from source duties and live assignments, never declared plan duties.

    Keep the shift's consumed budget. Work reported complete no longer reserves
    future time. A current physical duty remains binding regardless of shift label.
    """
    current = inp.snapshot
    target = group[0]
    shift = inp.shifts.get(target.shift_id)
    # A nominally different shift can overlap this one's overtime window.
    if shift:
        left = from_minute(shift.start)
        right = from_minute(shift.ot_windows[-1][1] if shift.ot_windows else shift.end)
    for a in run.plan.assignments:
        if shift and a.shift_id != target.shift_id and (a.end <= left or a.start >= right):
            continue
        if a.phase != target.phase and a.phase.job.id in current.census.verified_complete:
            finished = current.job_facts[a.phase.job.id].actual_complete or current.cutoff
            if finished <= a.start:
                continue
            if finished < a.end:
                a = replace(a, end=finished)
        yield a


def _duties(snapshot, inp, action, group, at, run, batch):
    # Only a completed target changes the reservation exemption by action.
    # All open targets on the same shift see the identical occupancy,
    # including neighboring shifts and current carry-in.
    cache = (
        batch.duties
        if batch and group[0].phase.job.id not in inp.snapshot.census.verified_complete
        else {}
    )
    shift_id = group[0].shift_id
    if shift_id not in cache:
        scoped = SimpleNamespace(assignments=tuple(_reservations(inp, group, run)))
        scratch = _Run(scoped, "DISPATCH")
        cache[shift_id] = (_rebuild(inp, scoped, scratch), tuple(scratch.violations))
    duty, errors = cache[shift_id]
    people = {run.person(s.person) for s in action.crew}
    selected = {a.id for a in group}
    for (person, _), row in duty.items():
        if any(item[5] in selected for item in row.items):
            people.add(person)  # including retained mechanics during inspection
    for error in errors:
        if (
            error.entity_id in people
            and error.detail == action.shift_id
            or error.entity_id == run.ident(action.phase)
        ):
            run.violations.append(error)

    intervals = {person: [] for person in people}
    active = {}
    pools = {replace(action.pool, source_run_id=inp.snapshot.source_run_id).id}
    for key, row in duty.items():
        person, shift = key
        if person in people:
            intervals[person].extend((item[0], item[1]) for item in row.items)
            run.counts["V6"] += len(row.items)
        if shift != action.shift_id:
            continue
        member = inp.windows.get(key)
        if member and any(item[2] in inp.rules.counted for item in row.items):
            active.setdefault(member.pool_id, set()).add(person)
        if person not in people:
            continue
        run.counts["V7"] += 1
        if not member:
            run.report("V7", "NO_ADMITTED_WINDOW", "PERSON", person, shift)
            continue
        pools.add(member.pool_id)
        regular = ot = 0
        for item in row.items:
            r, o = _minutes(member, item)
            regular += r
            ot += o
            if not item[-1] and r + o != item[1] - item[0]:
                run.report("V7", "OUTSIDE_ADMITTED_WINDOW", "PERSON", person, shift)
        if regular > member.regular_cap:
            run.report("V7", "REGULAR_CAP", "PERSON", person, shift)
        if ot > min(member.ot_cap, inp.rules.max_ot):
            run.report("V7", "OT_CAP", "PERSON", person, shift)
    now = to_minute(at)
    until = to_minute(group[-1].end)
    for person, items in intervals.items():
        end = now
        for left, right in sorted(items):
            if right <= now:
                continue
            if max(left, now) < end and left < until:
                run.report("V6", "PERSON_OVERLAP", "PERSON", person, action.shift_id)
            end = max(end, right)
    for pool in pools:
        run.counts["V8"] += 1
        if pool not in inp.pools:
            run.report("V8", "POOL_MISSING", "POOL", pool)
        elif len(active.get(pool, ())) > inp.activation_cap(pool):
            run.report("V8", "ACTIVATION_CAP", "POOL", pool)


def validate_dispatch(
    snapshot,
    policy,
    plan,
    *,
    assignment_id: str,
    current_snapshot,
    at: datetime,
    inp=None,
    required=(),
    diagnostics=None,
) -> ValidationReceipt:
    """Check a single accepted action. The caller resolves the accepted plan and current head."""
    return _validate_dispatch(
        snapshot, policy, plan, assignment_id, current_snapshot, at, inp, required, diagnostics, None
    )


def validate_dispatch_batch(
    snapshot, policy, plan, *, assignment_ids, current_snapshot, at: datetime, inp: ValidationInput
):
    """Yield proofs in request order, including refusals and unresolved targets.

    The worker may assess the remainder of a team shift to rank a small
    request. Yield receipts individually so it need retain only those asked
    for. All shared work is recomputed from this invocation's immutable inputs.
    """
    keys = tuple(assignment_ids)
    for ident in keys:
        require_id(ident, "ASG")
    batch = _Batch(snapshot, plan, set(keys), inp)
    for key in keys:
        yield _validate_dispatch(
            snapshot, policy, plan, key, current_snapshot, at, inp, (), None, batch
        )


def _validate_dispatch(
    snapshot, policy, plan, assignment_id, current_snapshot, at, inp, required, diagnostics, batch
):
    require_id(assignment_id, "ASG")
    current = current_snapshot
    require_id(current.source_run_id, "RUN")
    at = as_utc(at)
    mandatory = tuple(dict.fromkeys((*DISPATCH_CHECKS, *required)))
    run = _Run(plan, "DISPATCH")
    for check in mandatory:
        if check not in DISPATCH_CHECKS:
            run.skipped[check] = "not implemented for dispatch"
    started = perf_counter_ns()
    plan_hash, digest = batch.hashes if batch else _hashes(plan)
    _lineage(snapshot, policy, "EXECUTABLE", plan, run, plan_hash)
    if (
        batch.snapshot_sha if batch else sha256(snapshot.payload.raw).hexdigest()
    ) != snapshot.content_sha:
        run.report("E_LINEAGE", "SNAPSHOT_HASH_MISMATCH", "PLAN", plan.id)
    if any(
        getattr(current, k) != getattr(snapshot, k) for k in ("scope", "site", "program", "namespace")
    ):
        run.report("E_LINEAGE", "SCOPE_MISMATCH", "ASSIGNMENT", assignment_id)
    if current.policy_id != policy.policy_id:
        run.report("E_LINEAGE", "POLICY_MISMATCH", "ASSIGNMENT", assignment_id)
    if current.cutoff < snapshot.cutoff or current.cutoff > at:
        run.report("E_LINEAGE", "SOURCE_CLOCK_MISMATCH", "ASSIGNMENT", assignment_id)
    if current.source_run_id == snapshot.source_run_id and current.content_sha != snapshot.content_sha:
        run.report("E_LINEAGE", "SOURCE_RUN_MISMATCH", "ASSIGNMENT", assignment_id)

    actions = (
        batch.actions.get(assignment_id, ())
        if batch
        else [a for a in plan.assignments if a.id == assignment_id]
    )
    if len(actions) != 1:
        run.report(
            "E_LINEAGE",
            "ASSIGNMENT_NOT_UNIQUE" if actions else "ASSIGNMENT_NOT_FOUND",
            "ASSIGNMENT",
            assignment_id,
        )
    try:
        if inp is None:
            inp = ValidationInput.build(current, policy, "EXECUTABLE")
        if (
            inp.snapshot is not current
            or inp.snapshot_sha != current.content_sha
            or inp.purpose != "EXECUTABLE"
            or inp.policy.semantic_sha != policy.semantic_sha
            or inp.policy.policy_id != policy.policy_id
        ):
            raise ValueError("VALIDATION_INPUT_MISMATCH")
        if at - current.cutoff > timedelta(hours=inp.rules.dispatch_max_age_hours):
            run.report("E_LINEAGE", "SOURCE_STALE", "ASSIGNMENT", assignment_id)
    except Exception as exc:  # noqa: BLE001 - failed source reconstruction can never authorize dispatch
        reason = (
            str(exc)
            if str(exc) in {"SNAPSHOT_HASH_MISMATCH", "VALIDATION_INPUT_MISMATCH"}
            else "CURRENT_SOURCE_INVALID"
        )
        run.report("E_LINEAGE", reason, "ASSIGNMENT", assignment_id)
        inp = None
    if diagnostics is not None:
        diagnostics["E_LINEAGE"] = perf_counter_ns() - started
    if inp is None or len(actions) != 1:
        run.skipped.update({k: "current action unresolved" for k in mandatory if k != "E_LINEAGE"})
    else:
        action = actions[0]
        group = (
            batch.groups[action.phase]
            if batch
            else sorted(
                (a for a in plan.assignments if a.phase == action.phase), key=lambda a: a.segment
            )
        )
        for checks, check in (
            (("V1", "V3", "V4", "E_CAPABILITY", "E_CS"), _authority),
            (("V5",), _crew),
            (("V2", "V9"), _dependencies),
            (("V6", "V7", "V8"), _duties),
        ):
            started = perf_counter_ns()
            try:
                check(snapshot, inp, action, group, at, run, batch)
            except Exception as exc:  # noqa: BLE001 - preserve the other independent findings
                run.skipped.update(dict.fromkeys(checks, type(exc).__name__))
            if diagnostics is not None:
                diagnostics["+".join(checks)] = perf_counter_ns() - started
    result = _receipt(
        run,
        mandatory,
        candidate_id=plan.id,
        kind="DISPATCH",
        digest=digest,
        snapshot_sha=snapshot.content_sha,
        policy_sha=policy.semantic_sha,
    )
    identity = (plan.id, "DISPATCH", digest, VALIDATOR_VERSION, assignment_id, current.source_run_id)
    name = f"assignment={assignment_id} current_source_run={current.source_run_id}"
    lineage = replace(result.coverage["E_LINEAGE"], reason=name)
    return replace(
        result, id=digest_id("VAL", identity), coverage={**result.coverage, "E_LINEAGE": lineage}
    )
