"""Independent comparison of accepted assignments and a candidate's active segments (G25)."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from collections.abc import Mapping
from datetime import date, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

from focus.codec import canonical_bytes
from focus.ids import JobKey, PersonKey, PhaseKey, require_id
from focus.timebase import ceil_minute, from_minute, local_to_utc, to_minute

_CHECK = "E_COMMITMENT"
_REJECTED = {"INCOMPATIBLE_SCOPE", "INCOMPATIBLE_POLICY", "INCOMPATIBLE_SOURCE"}
_PLACED = {"KEPT", "CREW_CHANGED", "MOVED"}
_OUTCOMES = _PLACED | {"UNSAFE", "DEFERRED", "OUT_OF_HORIZON", "MERGED", "PERFORMED", "COMPLETED"}


def _field(row, name):
    # Results may be in-process records or canonical dictionaries on readback.
    return row.get(name) if isinstance(row, Mapping) else getattr(row, name, None)


def _totals_match(plan, counts):
    """Objective levels use negated counts. MOVED earns no protected-slot credit."""
    expected = (
        ("commitments_defended", -counts["KEPT"] - counts["CREW_CHANGED"]),
        ("commitments_exact", -counts["KEPT"]),
    )
    keys = tuple(
        pair
        for pair in plan.objective_key
        if isinstance(pair, tuple) and pair and pair[0] in ("commitments_defended", "commitments_exact")
    )
    return (not keys and "algorithm" not in plan.receipt) or canonical_bytes(keys) == canonical_bytes(
        expected
    )


def _resolve_prior(inp, plan, run, supplied):
    """A candidate cannot certify that a head was absent or incompatible."""
    snap = inp.snapshot
    receipt = plan.receipt
    declared = receipt.get("incumbent_id")
    purpose = "FORECAST" if inp.purpose == "SCENARIO" else inp.purpose
    origin = snap.sections.get("scenario_origin") if inp.purpose == "SCENARIO" else snap.namespace
    pinned = snap.sections.get("incumbent", {}).get(purpose)
    report = receipt.get("incumbent") or {}
    if not isinstance(report, Mapping):
        run.report(_CHECK, "INCUMBENT_MISMATCH", "PLAN", plan.id, "Invalid incumbent metadata")
        report = {}
    enabled = inp.rules.commitment_enabled and purpose in ("EXECUTABLE", "FORECAST")
    prior = getattr(supplied, "plan", supplied)
    rejected = getattr(supplied, "status", None)
    head = getattr(supplied, "head_id", None)
    if prior is None or not enabled:
        if enabled:
            if rejected in _REJECTED and head and supplied.detail:
                if (
                    report.get("status") != rejected
                    or report.get("head_at_schedule") != head
                    or report.get("detail") != supplied.detail
                    or report.get("head_at_admission") != pinned
                    or report.get("head_moved") is not (head != pinned)
                ):
                    run.report(
                        _CHECK, "INCUMBENT_MISMATCH", "PLAN", plan.id, "Rejection evidence differs"
                    )
            elif (
                pinned
                or declared
                or head
                or report.get("head_at_schedule")
                or report.get("head_at_admission")
                or report.get("status") not in (None, "NO_INCUMBENT")
                or rejected not in (None, "NO_INCUMBENT")
            ):
                # Missing authority is a required skip, even if the plan looks plausible.
                run.skipped[_CHECK] = "Accepted incumbent required but not supplied"
                return None
        if (
            declared is not None
            or plan.commitment_results
            or receipt.get("assignment_commitments")
            or receipt.get("commitment_outcomes")
            or report.get("assignments_considered")
            or report.get("outcomes")
            or report.get("status") == "LOADED"
            or not _totals_match(plan, Counter())
        ):
            run.counts[_CHECK] += max(1, len(plan.commitment_results))
            run.report(_CHECK, "COMMITMENT_WITHOUT_INCUMBENT", "PLAN", plan.id)
        return None

    try:
        require_id(prior.id, "PLN")
        valid_id = True
    except (TypeError, ValueError):
        valid_id = False
    # Q03-13: policy text edits may change the id without changing the rules.
    if (
        not valid_id
        or declared != prior.id
        or prior.scope != snap.scope
        or prior.purpose != purpose
        or prior.origin != origin
        or origin not in {"LIVE", "FIXTURE"}
        or prior.previous_cutoff > snap.cutoff
        or prior.policy_sha != inp.policy.semantic_sha
        or not any(
            p.namespace == prior.namespace and not p.synthetic
            for p in snap.sections["workforce"].people.values()
        )
        or report.get("status") != "LOADED"
        or report.get("head_at_admission") != pinned
        or report.get("head_at_schedule") != prior.id
        or report.get("head_moved") is not (prior.id != pinned)
        or report.get("horizon_calendar_days") != inp.rules.horizon_days
    ):
        run.report(_CHECK, "INCUMBENT_MISMATCH", "PLAN", plan.id)
    return prior


def _ordered(inp, prior):
    """Only protected days need sorting. Later pieces cannot win a merge."""
    policy = inp.snapshot.sections["calendars"].shift_policy
    zone = ZoneInfo(policy.timezone)
    today = inp.snapshot.cutoff.astimezone(zone).date()

    @lru_cache(maxsize=8192)
    def clock(day, shift, wall, instant):
        try:
            if shift == 3 and time.fromisoformat(wall) < policy.start_local[shift]:
                day += timedelta(days=1)
            start = to_minute(local_to_utc(day, wall, zone))
            local = from_minute(start).astimezone(zone)
            valid = local.strftime("%H:%M") == wall
            if instant is not None and start != instant:
                # UTC evidence can select the second occurrence of a repeated
                # autumn minute. It cannot override a different date or clock.
                exact = from_minute(instant).astimezone(zone)
                if exact.fold and exact.replace(tzinfo=None) == local.replace(tzinfo=None):
                    start = instant
                else:
                    valid = False
        except OverflowError:
            start = (day - date(1970, 1, 1)).days * 1440
            valid = False
        return (day - today).days, start, valid

    protected = []
    for i, row in enumerate(prior.assignments):
        offset, start, valid = clock(row.day, row.shift, row.start_local, row.start_utc_minute)
        if offset < 0:  # P16-01 excludes past local dates, including earlier shift-three starts.
            continue
        if offset >= inp.rules.horizon_days:
            yield i, row, offset, start, valid
        else:
            protected.append((start, row.assignment_id, i, offset, valid))
    protected.sort()
    for start, _, i, offset, valid in protected:
        yield i, prior.assignments[i], offset, start, valid


def _targets(inp, prior):
    """Map positions via elapsed production from the start of the *new* work chain."""
    snap = inp.snapshot
    census = snap.census

    @lru_cache(maxsize=1024)
    def index(job):
        cursor, ends, work, holds, ordinals = 0, [], [], {}, {}
        for p in sorted(inp.by_job[job], key=lambda phase: phase.sequence_in_job):
            ordinals[p.kind, p.ordinal] = p
            if p.kind == "WORK":
                cursor += p.elapsed_minutes
                ends.append(cursor)
                work.append(p)
            elif p.kind == "IP_QA":
                holds[cursor] = p
        return cursor, ends, work, holds, ordinals

    claimed = set()
    for i, row, offset, start, valid in _ordered(inp, prior):
        job = census.job_index.get((row.line, row.soi))
        phase = status = None
        if job in census.verified_complete:
            status = "COMPLETED"
        elif job is not None:
            total, ends, work, holds, ordinals = index(job)
            pos = prior.positions[i] if prior.positions else None
            if pos is None:
                phase = ordinals.get((row.phase_kind, row.ordinal))
            elif total > 0:  # An unavailable duration is no evidence of performance.
                elapsed = total - pos
                if elapsed < 0:
                    status = "PERFORMED"
                elif row.phase_kind == "WORK" and pos:
                    phase = work[bisect_right(ends, elapsed)]
                elif row.phase_kind == "IP_QA":
                    phase = holds.get(elapsed)
                elif row.phase_kind != "WORK" and pos == 0:
                    phase = ordinals.get((row.phase_kind, row.ordinal))
        if phase is None:
            key = (
                census.by_id[job].key
                if job
                else JobKey(snap.site, snap.program, row.line, row.soi, None, None, None, None)
            )
            job = job or key.id
            pid = PhaseKey(key, row.phase_kind, row.ordinal).id
            status = status or "UNSAFE"
        else:
            pid = phase.id
            if offset >= inp.rules.horizon_days:
                status = "OUT_OF_HORIZON"
            elif pid in claimed:
                status = "MERGED"
            else:
                claimed.add(pid)
        yield row, offset, start, valid, job, pid, status


def _unsafe(inp, run, phase, old, start, valid, pools):
    """A safety failure at the original slot is not a crew substitution or move."""
    shift_id = f"{inp.snapshot.site}:{old.day.isoformat()}:S{old.shift}"
    shift = inp.shifts.get(shift_id)
    if not valid or not shift or not phase.role_demands or not phase.elapsed_minutes:
        return True
    calendar = inp.snapshot.sections["calendars"].calendars.get(phase.line)
    if calendar is None or calendar.status != "ADMITTED":
        return True
    day = inp.days.get((phase.line, old.day))
    if day in (None, "UNKNOWN") or (
        day != "WORKING"
        and (old.shift != 3 or inp.days.get((phase.line, old.day + timedelta(days=1))) != "WORKING")
    ):
        return True
    if not any(a <= start < b for a, b in shift.regular_windows) or start > shift.cutoff_instant:
        return True
    if (phase.role_demands[0].team, shift_id) not in pools:
        return True
    # Calendar geometry only. The duty and credential checks decide who can
    # actually occupy it. Work through breaks, then bounded overtime.
    remaining = phase.elapsed_minutes
    for windows, budget in (
        (shift.regular_windows, shift.regular_cap),
        (shift.ot_windows, shift.maximum_ot_minutes),
    ):
        for left, right in windows:
            active = min(remaining, budget, max(0, right - max(left, start)))
            if active:
                end = max(left, start) + active
                budget -= active
                remaining -= active
    if remaining:
        return True
    snap = inp.snapshot
    if snap.dispositions[phase.job] != "ADMITTED" or (
        inp.purpose == "EXECUTABLE" and snap.dispositions.reasons(phase.job, "executable_only")
    ):
        return True
    job = snap.census.by_id[phase.job]
    cs = snap.sections["cs_facts"].cs_facts.get((phase.line, job.station or ""))
    floor = snap.job_facts[phase.job].earliest
    if (
        start < inp.cutoff
        or start < run.part_floors.get(phase.id, inp.cutoff)
        or (floor and start < ceil_minute(floor))
        or (cs and cs.earliest_at and start < ceil_minute(cs.earliest_at))
        or (cs and cs.hard_latest_at and end > to_minute(cs.hard_latest_at))
    ):
        return True
    for edge in inp.incoming.get(phase.id, ()):
        pred = run.times.get(edge.pred)
        if not pred:
            return True
        if edge.type in ("FS", "FF", "SS", "SF"):
            if pred[edge.type[0] == "F"] + edge.lag_minutes > (start if edge.type[1] == "S" else end):
                return True
        elif not {
            "NO_OVERLAP": pred[1] <= start,
            "SAME_START": pred[0] == start,
            "REQUIRED_OVERLAP": pred[0] <= start < pred[1],
        }.get(edge.concurrency_mode):
            return True
    return False


def _attempts(result, outcome, delta):
    a, b, reason = (_field(result, k) for k in ("attempt1", "attempt2", "reason"))
    if not all(type(s) is str and s.strip() for s in (a, b, reason)):
        return False
    if outcome == "KEPT":
        return (a, b) == ("OK", "NOT_TRIED")
    if outcome == "CREW_CHANGED":
        return a not in ("OK", "NOT_TRIED") and b == "OK"
    if outcome in ("DEFERRED", "MOVED"):
        return (
            a not in ("OK", "NOT_TRIED")
            and b not in ("OK", "NOT_TRIED")
            and (outcome != "MOVED" or reason.startswith(f"MOVED: {delta:+d} minutes"))
        )
    return a == b == "NOT_TRIED"


def check_commitments(inp, plan, run, incumbent):
    """Rebuild all nonpast incumbent outcomes after V1 and V2 have reconstructed the times."""
    prior = _resolve_prior(inp, plan, run, incumbent)
    if prior is None:
        return
    pools = {(p.team, p.shift_id): p for p in inp.pools.values()}
    by_assignment = {}
    for result in plan.commitment_results:
        ident = _field(result, "incumbent_assignment_id")
        try:
            require_id(ident, "ASG")
        except (TypeError, ValueError):
            run.report(_CHECK, "COMMITMENT_WITHOUT_INCUMBENT", "PLAN", plan.id)
            continue
        if ident in by_assignment:
            run.report(_CHECK, "COMMITMENT_RESULT_DUPLICATE", "ASSIGNMENT", ident)
        by_assignment[ident] = result
    expected, flags = {}, {}
    for old, offset, start, valid, job, phase_id, outcome in _targets(inp, prior):
        run.counts[_CHECK] += 1
        ident = old.assignment_id
        row = by_assignment.pop(ident, None)
        if row is None:
            run.report(_CHECK, "COMMITMENT_RESULT_MISSING", "ASSIGNMENT", ident)
            continue
        declared = _field(row, "outcome")
        if type(declared) is not str or declared not in _OUTCOMES:
            run.report(_CHECK, "COMMITMENT_OUTCOME_UNKNOWN", "ASSIGNMENT", ident)
        if type(_field(row, "day_offset")) is not int or _field(row, "day_offset") != offset:
            run.report(_CHECK, "COMMITMENT_OFFSET_MISMATCH", "ASSIGNMENT", ident)
        link, delta, consistent = None, 0, True
        if outcome is None:
            phase = inp.phases[phase_id]
            group = run.groups.get(phase_id)
            if _unsafe(inp, run, phase, old, start, valid, pools):
                outcome = "UNSAFE"
                consistent = not group
            elif not group:
                outcome = "DEFERRED"
            else:
                first = group[0]
                link = first.id
                delta = to_minute(first.start) - start
                pool = pools.get((phase.role_demands[0].team, first.shift_id))
                members = inp.members.get(pool.id, ()) if pool else ()
                previous = set()
                for native in old.crew:
                    person = PersonKey(native, prior.namespace)
                    if (
                        inp.purpose != "EXECUTABLE"
                        and pool
                        and pool.synthetic
                        and pool.team in inp.snapshot.sections["pools"].support.union_codes
                        and person.id not in members
                    ):
                        virtual = PersonKey(native, f"virtual:{pool.team}")
                        if virtual.id in members:
                            person = virtual
                    previous.add(person.id)
                crew = {s.person.id for s in first.crew}
                same = crew == previous
                outcome = "MOVED" if delta else "KEPT" if same else "CREW_CHANGED"
                consistent = (
                    pool is not None
                    and len(crew) == sum(d.count for d in phase.role_demands)
                    and (
                        delta != 0
                        or (first.pool.shift_date, first.pool.shift_number) == (old.day, old.shift)
                    )
                )
                for part in group:
                    flags[part.id] = outcome
                    consistent &= part.shift_id == first.shift_id and part.crew == first.crew
        expected[ident] = outcome
        if (
            not consistent
            or declared != outcome
            or _field(row, "job") != job
            or _field(row, "phase") != phase_id
            or _field(row, "new_assignment_id") != link
            or not _attempts(row, outcome, delta)
        ):
            run.report(
                _CHECK,
                "COMMITMENT_MISREPORTED",
                "ASSIGNMENT",
                ident,
                f"Expected {outcome}, matching assignment identity, attempts and reason",
            )
    for ident in by_assignment:
        run.report(_CHECK, "COMMITMENT_WITHOUT_INCUMBENT", "ASSIGNMENT", ident)
    report = plan.receipt.get("incumbent")
    counts = Counter(expected.values())
    if (
        plan.receipt.get("assignment_commitments") != flags
        or plan.receipt.get("commitment_outcomes") != expected
        or not isinstance(report, Mapping)
        or type(report.get("assignments_considered")) is not int
        or report.get("assignments_considered") != run.counts[_CHECK]
        or canonical_bytes(report.get("outcomes")) != canonical_bytes(dict(counts))
        or not _totals_match(plan, counts)
    ):
        run.report(
            _CHECK,
            "COMMITMENT_MISREPORTED",
            "PLAN",
            plan.id,
            "Per-segment flags or incumbent totals disagree with placements",
        )
