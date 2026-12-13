"""Integer UTC slot search. Accelerate only by necessary conditions (SS-02)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING

from focus.contracts.runs import Phase, Shift
from focus.contracts.services import Segments
from focus.engine.crew_selection import choose_crew
from focus.engine.inspection_duty import commit_inspection
from focus.engine.ledger import LedgerError, _fixed, transfer_interval

if TYPE_CHECKING:
    from focus.engine.max.optimizer.greedy import DecodeResult, DefendedTask
    from focus.engine.model import EngineContext


@dataclass(frozen=True, slots=True)
class Bounds:
    start: int
    end: int
    last: int | None
    latest: int | None


@dataclass(frozen=True, slots=True)
class Slot:
    shift: Shift
    pool: str
    segments: Segments


def _fit(shift, start, minutes):
    fit = shift.advance(start, minutes, 0)
    if fit is None and shift.maximum_ot_minutes:
        fit = shift.advance(start, minutes, shift.maximum_ot_minutes)
    return fit


def _minutes(shift, first, last):
    """Enumerate the same regular opening set as Shift.valid_start."""
    for a, b in shift.regular_windows:
        if a > last:
            break
        yield from range(max(first, a), min(last + 1, b))


def _free(ledger, person, shift, phase, first, stop):
    """Superset of a person's legal start minutes, before qualification.

    Derived transfers are movable. Fixed duties constrain entry, and each
    change of aircraft needs an uninterrupted arrival after the prior duty.
    Cross-label occupancy and outgoing travel are still checked in the ledger.
    """
    window = ledger.windows[person, shift.id]
    if not window.span:
        return
    duration = phase.elapsed_minutes
    left = max(first, window.span[0])
    right = min(stop, window.span[1] - duration + 1)
    for row in ledger.shift_items(person, shift.id):
        if not _fixed(row):
            continue
        # A lock inside a protected break can fall between two active
        # segments. Do not use its start as a hard finish bound.
        bound = row.start
        if not row.locked and shift.regular_cap == shift.open_minutes:
            bound -= duration - 1
        if left < min(right, bound):
            yield left, min(right, bound)
        if row.start >= right:
            return
        delay = ledger.travel.minutes(row.line, row.location_known, phase.line)
        arrived = transfer_interval(window, row.end, delay) if delay else None
        if delay is None or (delay and not arrived):
            left = right
        else:
            left = max(first, arrived[1] if arrived else row.end)
    if left < right:
        yield left, right


def _possible(ctx, ledger, phase, shift, pool, first, last):
    """Sweep start intervals, counting each person once even with alternative certs.

    Every actual finish is at least start + elapsed. The interval bounds
    deliberately ignore breaks in that lower bound and leave every possible
    minute to the ordinary fit, role matching and full booking checks.
    """
    role = phase.role_demands[0]
    if len(phase.role_demands) != 1 or not role.bundle or role.bundle.census == "unknown":
        yield from _minutes(shift, first, last)
        return
    people = ctx.pool_members(pool)
    active, room = frozenset(), role.count
    if "WORK" in ledger.counted_kinds:
        cap = ledger.pool_caps[pool]
        if cap < role.count:
            return
        active = ledger.active(pool)
        room = cap - len(active)
        if room <= 0:
            people = people.intersection(active)
    if len(people) < role.count:
        return
    window = (shift.start, shift.ot_windows[-1][1] if shift.ot_windows else shift.end)
    events, reusable = Counter(), Counter()
    for person in people:
        qualifications = ctx.eligibility.bundle_intervals(person, role.bundle, window)
        if not qualifications:
            continue
        previous = first
        for left, right in _free(ledger, person, shift, phase, first, last + 1):
            for a, b in qualifications:
                l = max(previous, left, a)
                r = min(right, b - phase.elapsed_minutes + 1)
                if l < r:
                    events[l] += 1
                    events[r] -= 1
                    if person in active:
                        reusable[l] += 1
                        reusable[r] -= 1
                    previous = r
    count = reuse = 0
    previous = first
    for minute in sorted(events):
        # If n seats need filling and r new activations remain, a
        # feasible crew must include at least n-r already-active people.
        if count >= role.count and reuse + room >= role.count:
            yield from _minutes(shift, previous, minute - 1)
        count += events[minute]
        reuse += reusable[minute]
        previous = minute


def _last_fit(shift, first, last, phase, bounds):
    """The finish of an equal-duration phase cannot decrease at a later open minute."""
    for a, b in reversed(shift.regular_windows):
        lo, hi = max(a, first), min(last + 1, b)
        if lo >= hi:
            continue
        left = lo
        while lo < hi:
            t = (lo + hi) // 2
            fit = _fit(shift, t, phase.elapsed_minutes)
            if fit is None or (bounds.latest is not None and fit[0] > bounds.latest):
                hi = t
            else:
                lo = t + 1
        if left < lo:
            end, segments = _fit(shift, lo - 1, phase.elapsed_minutes)
            return segments if end >= bounds.end else None
    return None


class SlotSearch:
    def __init__(self, ctx: EngineContext, result: DecodeResult, exhaustive: bool):
        self.ctx, self.result, self.exhaustive = ctx, result, exhaustive
        self.ledger = result.ledger
        self._shifts = {}

    def shifts(self, line):
        if line not in self._shifts:
            self._shifts[line] = self.ctx.line_shifts(line)
            self.result.paths_used.add("calendar")
        return self._shifts[line]

    def checked_slot(self, p: Phase, bounds: Bounds, task: DefendedTask):
        if task.safety_reason:
            return None, task.safety_reason
        shift = self.ctx.shifts.get(task.shift_id)
        self.result.paths_used.add("calendar")
        # An eligible shift that already ended is absent from line_shifts().
        # In that case it was the cutoff that moved, not the aircraft calendar.
        if shift is None:
            return None, "CALENDAR_CHANGED"
        eligibility = self.ctx.calendar.eligible(p.line, shift)
        if eligibility.status != "allowed":
            return None, f"CALENDAR: {eligibility.code}"
        if task.start < bounds.start:
            return None, "FLOOR_AFTER_COMMITTED_START"
        if not shift.valid_start(task.start):
            return None, "NO_START_RULE"
        if bounds.last is not None and task.start > bounds.last:
            return None, "CONCURRENCY_UNMET"
        fit = _fit(shift, task.start, p.elapsed_minutes)
        if fit is None or fit[0] < bounds.end:
            return None, "FINISH_FIT"
        if bounds.latest is not None and fit[0] > bounds.latest:
            return None, "AFTER_CS_HARD_LATEST"
        pool = self.ctx.pool_for(p.role_demands[0].team, shift)
        if pool is None:
            return None, "POOL_MISSING"
        return Slot(shift, pool.id, fit[1]), ""

    def exact(self, p, bounds, assignment_id, hint):
        slot, reason = self.checked_slot(p, bounds, hint)
        if not slot:
            return None, reason
        return self.book(p, slot, assignment_id, hint.crew)

    def book(self, p, slot, assignment_id, exact=None):
        shift = slot.shift
        role = p.role_demands[0]
        self.result.paths_used.add("crew_selection")
        self.result.attempts += 1
        choice, reason = choose_crew(
            self.ctx,
            self.ledger,
            phase_id=p.id,
            assignment_id=assignment_id,
            line=p.line,
            team=role.team,
            shift_id=shift.id,
            pool_id=slot.pool,
            count=sum(r.count for r in p.role_demands),
            bundle=role.bundle,
            segments=slot.segments,
            exact_crew=exact,
            window=(shift.start, shift.ot_windows[-1][1] if shift.ot_windows else shift.end),
        )
        if choice is None:
            return None, reason
        booking = choice.booking
        try:
            if p.kind == "IP_QA":
                retained = self.result.placements.get(p.retained_crew_from)
                prior = {retained.phase_id: retained.assignment_id} if retained else {}
                commit_inspection(self.ledger, p, booking, shift, prior)
            else:
                self.ledger.commit(booking)
        except LedgerError as exc:
            return None, exc.code
        return booking, ""

    def find(self, p, bounds, assignment_id, *, before=None):
        failure, skipped = "NO_ELIGIBLE_SHIFT", None
        wait_failed = False
        retained = self.result.placements.get(p.retained_crew_from)
        if p.retained_crew_from and not retained:
            return None, "NO_FEASIBLE_PLACEMENT: WAIT_DUTY_INFEASIBLE"
        for shift in self.shifts(p.line):
            if shift.cutoff_instant < bounds.start:
                continue
            if retained and retained.shift_id != shift.id:
                continue  # same-shift retention required by commit_inspection
            first = shift.next_open(max(bounds.start, shift.start))
            last = shift.cutoff_instant
            if bounds.last is not None:
                last = min(last, bounds.last)
            if before is not None:
                last = min(last, before - 1)
            if first is None or first > last:
                continue
            pool = self.ctx.pool_for(p.role_demands[0].team, shift)
            if pool is None:
                if failure == "NO_ELIGIBLE_SHIFT":
                    failure = "POOL_MISSING"
                continue
            if failure in ("NO_ELIGIBLE_SHIFT", "POOL_MISSING"):
                failure = "NO_FEASIBLE_PLACEMENT: FINISH_FIT"
            if bounds.latest is not None:
                fit = _fit(shift, first, p.elapsed_minutes)
                if fit is not None and fit[0] > bounds.latest:
                    if failure.endswith("FINISH_FIT"):
                        failure = "AFTER_CS_HARD_LATEST"
                    break
            starts = (
                _minutes(shift, first, last)
                if self.exhaustive
                else _possible(self.ctx, self.ledger, p, shift, pool.id, first, last)
            )
            attempted = None
            for t in starts:
                fit = _fit(shift, t, p.elapsed_minutes)
                if not fit:
                    break
                end, segments = fit
                if end < bounds.end:
                    continue
                if bounds.latest is not None and end > bounds.latest:
                    break
                booking, reason = self.book(p, Slot(shift, pool.id, segments), assignment_id)
                if booking:
                    return booking, ""
                attempted = t
                skipped = None
                wait_failed |= reason == "WAIT_DUTY_INFEASIBLE"
                failure = f"NO_FEASIBLE_PLACEMENT: {reason}"
            if not self.exhaustive:
                # Restore the precise last crew/ledger failure only if no
                # later placement wins. No speculative failure is published.
                final = _last_fit(shift, first, last, p, bounds)
                if final and final[0][0] != attempted:
                    skipped = Slot(shift, pool.id, final)
        if skipped:
            booking, reason = self.book(p, skipped, assignment_id)
            if booking:
                raise AssertionError("FEASIBLE_START_SKIPPED")
            wait_failed |= reason == "WAIT_DUTY_INFEASIBLE"
            failure = f"NO_FEASIBLE_PLACEMENT: {reason}"
        if wait_failed or (retained and failure == "NO_ELIGIBLE_SHIFT"):
            return None, "NO_FEASIBLE_PLACEMENT: WAIT_DUTY_INFEASIBLE"
        if bounds.last is not None and failure != "AFTER_CS_HARD_LATEST":
            return None, "CONCURRENCY_UNMET"
        return None, failure
