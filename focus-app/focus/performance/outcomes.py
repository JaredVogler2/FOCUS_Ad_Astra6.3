"""Build permanent job and team records from frozen evidence. No grading lives here."""

from collections import defaultdict
from fractions import Fraction

from focus.calendar import parse_shift_id
from focus.data.history_store import JobOutcome, TeamShift
from focus.data.org import superintendent_at


def _job(phase, outcome, minutes, reasons, oos, unit=None, added=False):
    return JobOutcome(
        soi=phase.job.native_id,
        job_id=phase.job.id,
        outcome=outcome,
        minutes=minutes,
        out_of_sequence=oos,
        line_number=phase.job.line,
        unit_id=unit.id if unit else None,
        phase_kind=phase.kind,
        phase_ordinal=phase.ordinal,
        origin=("added" if added else "planned") if unit else None,
        causes=",".join(sorted(set(reasons))) or None,
        priority_tier=unit.tier if unit else None,
    )


def job_rows(units, facts, offplan, oos, claims):
    """One immutable row for each frozen or added unit and each extra output."""
    by_id = {u.id: u for u in units}
    reasons = defaultdict(set)
    for claim in claims:
        if claim.status != "WITHDRAWN":
            for uid in claim.units:
                reasons[uid].add(claim.cause)
    violations = {row.unit_id for row in oos if row.classification != "TRIGGER_EVIDENCE_VOIDED"}
    result = []
    for fact in facts:
        unit = by_id[fact.unit_id]
        causes = reasons[fact.unit_id]
        if fact.status == "DONE_BEFORE_SHIFT":
            causes.add(fact.status)
        causes.update(fact.reasons)
        if unit.tier is None:
            causes.add("TIER_UNKNOWN")
        if fact.status == "EARNED":
            status = "done"
        elif fact.status == "DONE_BEFORE_SHIFT" or fact.approved:
            status = "excused"
        elif fact.status == "MISSED":
            status = "missed"
        else:
            status = "open"
        result.append(
            _job(
                unit.phase,
                status,
                unit.standard_person_minutes,
                causes,
                unit.id in violations,
                unit,
                fact.is_added,
            )
        )
    for row in offplan:
        result.append(
            _job(
                row.phase,
                "no_plan" if row.no_plan else "unplanned",
                row.standard_person_minutes,
                row.reasons,
                any(
                    r in ("OUT_OF_SEQUENCE_BY_CHOICE", "OOS_CLASSIFICATION_UNKNOWN")
                    for r in row.reasons
                ),
            )
        )
    return tuple(result)


def _available(snapshot, team, shift_id, attendance):
    # Roster assumptions support scheduling. They cannot certify actual attendance hours.
    _, day, number = parse_shift_id(shift_id)
    workforce = snapshot.sections["workforce"]
    pool = next(
        (
            p
            for p in snapshot.sections["pools"].book.pool_rows
            if p.team == team and p.shift_id == shift_id
        ),
        None,
    )
    if not pool or not pool.members or pool.unknown_availability:
        return None
    present = {}
    for a in sorted(attendance, key=lambda a: (a.recorded_at, a.id)):
        if a.shift_id == shift_id:
            present[a.person.id] = a.present
    hours = Fraction()
    for pid in pool.members:
        mark = workforce.attendance.get((day, number, pid))
        if present.get(pid) is False:
            continue
        if not mark or not mark.present and present.get(pid):
            return None
        if mark.present:
            if mark.hours is None:
                return None
            hours += Fraction(mark.hours)
    return hours


def _worked(rows, team, start, end, teams):
    # Never sum overlapping time entries twice for one person.
    latest = {}
    total = Fraction()
    for i in rows:
        if i.start >= end:
            break
        if i.end <= start:
            continue
        owner = teams.get(i.work)
        if owner is None:
            return None
        if owner != team:
            continue
        lo = max(start, i.start, latest.get(i.person, start))
        hi = min(end, i.end)
        if lo < hi:
            span = hi - lo
            total += Fraction(
                (span.days * 86400 + span.seconds) * 1000000 + span.microseconds, 3600000000
            )
            latest[i.person] = hi
    return total


def record(
    *,
    scope,
    team,
    shift,
    goal,
    plan,
    snapshot,
    jobs,
    diagnostics,
    intervals,
    attendance,
    teams,
    interval_covered,
):
    _, day, number = parse_shift_id(shift.shift_id)
    start = shift.window.start
    # Hours belong to the wall shift. A completion may still earn overtime
    # credit on the prior goal, but the labor interval must never be summed twice.
    end = shift.window.end
    owner, note = (
        (None, "NO_SUPERINTENDENT")
        if snapshot is None
        else superintendent_at(snapshot.sections["workforce"].org_chart, team, start)
    )
    return TeamShift(
        day,
        number,
        start,
        shift.window.end,
        scope,
        owner,
        note if note != "OK" else None,
        plan.plan_id if plan else None,
        plan.stand_in if plan else None,
        jobs,
        _worked(intervals, team, start, end, teams) if interval_covered else None,
        _available(snapshot, team, shift.shift_id, attendance) if snapshot else None,
        diagnostics,
    )
