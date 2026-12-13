"""Match accepted commitments to the new cut without reading or modifying a plan head."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from functools import lru_cache
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from focus.calendar import build_shift, shift_local_minute
from focus.contracts.planning import Assignment
from focus.engine.incumbent import IncumbentAssignment, IncumbentPlan
from focus.engine.max.optimizer.greedy import CommitmentResult, DefendedTask, PhasePlacement
from focus.ids import JobKey, PersonKey, PhaseKey
from focus.policy import Policy, PolicyError
from focus.timebase import from_minute, local_to_utc, to_minute

if TYPE_CHECKING:
    from focus.engine.model import EngineContext


@dataclass(slots=True)
class Defense:
    defended: dict[str, DefendedTask]
    incumbent_id: str | None
    other_results: tuple[CommitmentResult, ...]
    status: str
    detail: str
    plan: IncumbentPlan | None
    head_id: str | None = None
    head_moved: bool = False


def horizon_days(policy: Policy) -> int:
    days = policy.int("commitment.horizon_calendar_days")
    if days <= 0:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "commitment.horizon_calendar_days")
    return days


def _positions(nodes):
    remaining = 0
    for p in reversed(nodes):
        if p.kind == "WORK":
            remaining += p.elapsed_minutes
        yield p, remaining


def production_positions(ctx: EngineContext) -> dict[str, int]:
    """Remaining production time including this piece. Inspections add no work minutes."""
    return {p.id: n for nodes in ctx.job_phases.values() for p, n in _positions(nodes)}


def incumbent_assignment(
    ctx: EngineContext, placement: PhasePlacement | Assignment
) -> IncumbentAssignment:
    """Carry the accepted ASG identity, unaltered native IDs and the physical start."""
    if isinstance(placement, Assignment):
        key = placement.phase
        assignment_id = placement.id
        start = to_minute(placement.start)
        if ctx.purpose == "EXECUTABLE" and any(
            seat.person.namespace.startswith("virtual:") for seat in placement.crew
        ):
            raise ValueError("SYNTHETIC_IN_EXECUTABLE")
        crew = tuple(seat.person.native_id for seat in placement.crew)
    else:
        if not placement.assignment_id:
            raise ValueError("INCUMBENT_ASSIGNMENT_MISSING")
        key = ctx.phases[placement.phase_id].key
        assignment_id = placement.assignment_id
        start = placement.start
        people = ctx.snapshot.sections["workforce"].people
        if ctx.pools[placement.pool_id].synthetic:
            if ctx.purpose == "EXECUTABLE":
                raise ValueError("SYNTHETIC_IN_EXECUTABLE")
            people = {p.id: p for p in ctx.snapshot.sections["pools"].support.people}
        crew = tuple(people[person].key.native_id for person in placement.crew)
    shift = ctx.shifts[placement.shift_id]
    local = from_minute(start).astimezone(ZoneInfo(ctx.shift_policy.timezone))
    return IncumbentAssignment(
        assignment_id,
        key.job.line,
        key.job.native_id,
        key.kind,
        key.ordinal,
        shift.start_date,
        shift.number,
        local.strftime("%H:%M"),
        crew,
        start,
    )


def _slot(ctx, day, number, wall, instant, zone):
    """The shift label may predate the actual local start. Resolve both repeated hours."""
    policy = ctx.shift_policy
    reason = None
    try:
        shift = build_shift(day, number, policy, ctx.site)
        try:
            start = shift_local_minute(day, number, wall, policy, ctx.site)
        except ValueError as exc:
            if str(exc) != "TIME_OUTSIDE_SHIFT":
                raise
            # An accepted assignment can also be a continuation in authorized OT.
            if number == 3 and time.fromisoformat(wall) < policy.start_local[number]:
                day += timedelta(days=1)
            start = to_minute(local_to_utc(day, wall, zone))
            if not any(a <= start < b for a, b in shift.ot_windows):
                reason = "CALENDAR: TIME_OUTSIDE_SHIFT"
        local = from_minute(start).astimezone(zone)
    except OverflowError:
        # Invalid edge dates have no feasible slot. Keep the original day
        # and a deterministic sort order, never a bookable substitute time.
        order = (day.toordinal() - datetime(1970, 1, 1).toordinal()) * 1440
        return f"{ctx.site}:{day.isoformat()}:S{number}", order, day, "CALENDAR: INVALID_INCUMBENT_DATE"
    if local.strftime("%H:%M") != wall:
        reason = "CALENDAR: NONEXISTENT_LOCAL_TIME"
    if instant is not None and instant != start:
        # The calendar chooses the first occurrence when only HH:MM was stored.
        # An exact accepted instant can instead identify the second occurrence.
        try:
            exact = from_minute(instant).astimezone(zone)
        except OverflowError:
            exact = None
        if exact and exact.fold and exact.replace(tzinfo=None) == local.replace(tzinfo=None):
            start = instant
        else:
            reason = "INCUMBENT_START_MISMATCH"
    return shift.id, start, local.date(), reason


class _Pieces:
    """Index a single job from its end, so renumbering its front cannot move a promise."""

    def __init__(self, nodes):
        self.total = 0
        self.ordinals, self.holds = {}, {}
        self.work_ends, self.work = [], []
        for p, remaining in _positions(nodes):
            self.ordinals[p.kind, p.ordinal] = p
            if p.kind == "WORK":
                self.work_ends.append(remaining)
                self.work.append(p)
                self.total = remaining
            elif p.kind == "IP_QA":
                self.holds[remaining] = p

    def locate(self, row, position):
        if position is None:
            return self.ordinals.get((row.phase_kind, row.ordinal)), False
        if not self.total:
            # A duration placeholder is not evidence that work was performed.
            return None, False
        if position > self.total:
            return None, True
        if row.phase_kind == "WORK":
            # A piece occupies (remaining_after, remaining_including_piece].
            if position == 0:
                return None, False
            return self.work[bisect_left(self.work_ends, position)], False
        if row.phase_kind == "IP_QA":
            return self.holds.get(position), False
        # Terminal inspections all have zero production time remaining.
        if position == 0:
            return self.ordinals.get((row.phase_kind, row.ordinal)), False
        return None, False


def _mapped(ctx, plan):
    """Yield assignments in physical start order for earliest-slot merge precedence."""
    zone = ZoneInfo(ctx.shift_policy.timezone)
    today = ctx.snapshot.cutoff.astimezone(zone).date()
    census = ctx.snapshot.census
    slots = []

    @lru_cache(maxsize=8192)
    def resolve(day, number, wall, instant):
        return _slot(ctx, day, number, wall, instant, zone)

    for i, row in enumerate(plan.assignments):
        shift, start, day, safety = resolve(row.day, row.shift, row.start_local, row.start_utc_minute)
        offset = (day - today).days
        if offset >= 0:
            slots.append((start, row.assignment_id, i, shift, offset, safety))
    # A split job may have many ASGs, one per active segment. Only build a
    # lookup for multi-piece jobs. Most have one WORK and one RELEASE.
    pieces = {}
    slots.sort()
    for start, _, i, shift, offset, safety in slots:
        row = plan.assignments[i]
        ident = census.job_index.get((row.line, row.soi))
        position = plan.positions[i] if plan.positions else None
        phase = outcome = reason = None
        if ident in census.verified_complete:
            outcome, reason = "COMPLETED", "Verified complete since acceptance"
        elif ident is not None:
            nodes = ctx.job_phases[ident]
            index = pieces.get(ident)
            if index is None:
                index = _Pieces(nodes)
                if len(nodes) > 2:
                    pieces[ident] = index
            phase, performed = index.locate(row, position)
            if performed:
                outcome, reason = "PERFORMED", "Position beyond remaining production minutes"
        if phase is None:
            key = (
                ctx.jobs[ident].key
                if ident
                else JobKey(ctx.site, ctx.snapshot.program, row.line, row.soi, None, None, None, None)
            )
            phase_id = PhaseKey(key, row.phase_kind, row.ordinal).id
            ident = ident or key.id
            if outcome is None:
                outcome, reason = "UNSAFE", "INCUMBENT_PHASE_MISSING: no matching phase"
        else:
            phase_id = phase.id
        yield row, ident, phase_id, shift, start, offset, outcome, reason, safety


def _task(ctx, namespace, row, phase_id, shift, start, offset, safety=None):
    members = ()
    if ctx.purpose != "EXECUTABLE":
        phase = ctx.phases[phase_id]
        pool = ctx.pool_for(phase.role_demands[0].team, shift) if phase.role_demands else None
        if (
            pool is not None
            and pool.synthetic
            and pool.team in ctx.snapshot.sections["pools"].support.union_codes
        ):
            members = ctx.pool_members(pool.id)
            virtual_namespace = f"virtual:{pool.team}"
    crew = []
    for native in row.crew:
        person = PersonKey(native, namespace).id
        if members and person not in members:
            alternative = PersonKey(native, virtual_namespace).id
            if alternative in members:
                person = alternative
        crew.append(person)
    crew = tuple(crew)
    return DefendedTask(phase_id, row.assignment_id, shift, start, crew, offset, safety)


def defense_for(
    ctx: EngineContext, plan: IncumbentPlan | None, *, status: str = "LOADED", detail: str = ""
) -> Defense:
    if status != "LOADED" or plan is None:
        return Defense({}, None, (), status, detail, None)
    horizon = horizon_days(ctx.policy)
    defended, others = {}, []
    for row, job, phase, shift, start, offset, outcome, reason, safety in _mapped(ctx, plan):
        if outcome is None:
            if offset >= horizon:
                outcome, reason = "OUT_OF_HORIZON", f"Day offset {offset} is beyond {horizon - 1}"
            elif phase in defended:
                outcome, reason = "MERGED", "REMAINING_WORK_RESPLIT: earlier slot defends this phase"
            else:
                defended[phase] = _task(ctx, plan.namespace, row, phase, shift, start, offset, safety)
                continue
        others.append(
            CommitmentResult(
                phase, job, row.assignment_id, offset, outcome, "NOT_TRIED", "NOT_TRIED", reason, None
            )
        )
    return Defense(defended, plan.id, tuple(others), status, detail, plan)


def repair_hints(
    ctx: EngineContext, plan: IncumbentPlan | None, defended: Mapping[str, DefendedTask]
) -> dict[str, DefendedTask]:
    """Only surviving, open work outside the horizon can keep an ordinary repair hint."""
    hints = {}
    if plan is None:
        return hints
    horizon = horizon_days(ctx.policy)
    for row, job, phase, shift, start, offset, outcome, _, safety in _mapped(ctx, plan):
        if outcome or safety or offset < horizon or phase in defended or phase in hints:
            continue
        if ctx.placeability(job).placeable:
            hints[phase] = _task(ctx, plan.namespace, row, phase, shift, start, offset)
    return hints
