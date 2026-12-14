"""Integer UTC slot search. Accelerate only by necessary conditions (SS-02)."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from itertools import accumulate
from operator import attrgetter
from typing import TYPE_CHECKING

from focus.contracts.runs import Phase, Shift
from focus.contracts.services import Segments
from focus.engine.crew_selection import choose_crew
from focus.engine.inspection_duty import commit_inspection
from focus.engine.ledger import LedgerError, _fixed, transfer_interval
from focus.engine.max.optimizer import sweep_trial
from focus.engine.travel import TravelPolicy

if TYPE_CHECKING:
    from focus.engine.max.optimizer.greedy import DecodeResult, DefendedTask
    from focus.engine.model import EngineContext


# Entries per table, per decode. Clearing a table changes only the cost of the next lookup.
_REUSE_LIMIT = 16_384
_START = attrgetter("start")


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
    # Shift.advance consumes regular windows first, and only reaches OT
    # when a regular fit is impossible. One traversal gives both outcomes.
    return shift.advance(start, minutes, shift.maximum_ot_minutes)


def _minutes(shift, first, last):
    """Enumerate the same regular opening set as Shift.valid_start."""
    for a, b in shift.regular_windows:
        if a > last:
            break
        yield from range(max(first, a), min(last + 1, b))


def _before_duty(shift, window, deadline, duration, walk):
    """Exclusive start bound allowing one uninterrupted walk to the next duty.

    The regular budget must span the full shift and the next duty must
    begin in a regular window. In that case a job starting before this
    duty must finish before it too. Allow the walk to use any open
    person window. The ledger still checks the actual earliest departure.
    """
    if walk:
        for a, b in reversed(window.open_windows()):
            departure = min(deadline, b) - walk
            if departure >= a:
                deadline = departure
                break
        else:
            return shift.start
    # A job can pause over breaks. Subtract only open regular minutes.
    for a, b in reversed(shift.regular_windows):
        if a < deadline:
            end = min(b, deadline)
            if end - duration >= a:
                return end - duration + 1
            duration -= end - a
    return shift.start


def _arrival(travel, window, row, line, earliest, right):
    """Tighten a gap's lower bound for the required uninterrupted walk."""
    delay = travel.minutes(row.line, row.location_known, line)
    if delay is None:
        return right
    if not delay:
        return earliest
    arrived = transfer_interval(window, row.end, delay)
    return max(earliest, arrived[1]) if arrived else right


def _free(ledger, person, shift, phase, first, stop):
    """Superset of a person's legal start minutes, before qualification.

    Derived transfers are movable. Fixed duties constrain entry, and each
    change of aircraft needs an uninterrupted arrival after the prior duty.
    Reserve a lower bound for onward travel. The ledger still checks the
    actual transfer interval, breaks, budgets and cross-label occupancy.
    """
    window = ledger.windows[person, shift.id]
    span = window.span
    if not span:
        return
    duration = phase.elapsed_minutes
    left = max(first, span[0])
    right = min(stop, span[1] - duration + 1)
    if first >= right:
        return
    rows = ledger.shift_items(person, shift.id)
    # No row starting at or before first can yield an earlier gap. Only
    # the last fixed one determines entry to the next gap. Shift rows
    # are ordered by start even when locked history contains overlaps.
    begin = 0
    if len(rows) > 3 and rows[0].start < first:
        begin = bisect_right(rows, first, key=_START) - 1
        while begin and not _fixed(rows[begin]):
            begin -= 1
    full_shift = shift.regular_cap == shift.open_minutes
    previous = None
    for i in range(begin, len(rows)):
        row = rows[i]
        if not _fixed(row):
            continue
        # A lock inside a protected break can fall between two active
        # segments. Do not use its start as a hard finish bound.
        planned = not row.locked and full_shift
        bound = row.start - duration + 1 if planned else row.start
        # A transfer never arrives before the prior fixed duty ends.
        # Compute it only for gaps that could fit even with zero travel.
        if previous is not None and left < bound and left < right:
            left = _arrival(ledger.travel, window, previous, phase.line, left, right)
        if left < bound and left < right:
            # With the full regular budget a phase cannot straddle another
            # duty's regular start. Its crew must finish and reach that duty
            # in time. A lock, unlike a planned item, needs no incoming walk.
            if planned and row.line is not None:
                walk = (
                    ledger.travel.minutes(phase.line, True, row.line)
                    if row.line != phase.line or ledger.travel.same_aircraft_minutes
                    else 0
                )
                # The simple elapsed bound suffices inside the first
                # regular interval. Across a break count only open work
                # minutes and leave room for one uninterrupted walk.
                if walk is not None and shift.in_regular_window(row.start):
                    bound -= walk
                    if left < bound and row.start >= shift.regular_windows[0][1]:
                        bound = _before_duty(shift, window, row.start, duration, walk)
            if left < bound:
                yield left, min(right, bound)
        if row.start >= right:
            return
        previous = row
        left = first if first > row.end else row.end  # noqa: FURB136 - avoid max() per fixed row
    if previous is not None and left < right:
        left = _arrival(ledger.travel, window, previous, phase.line, left, right)
    if left < right:
        yield left, right


def _gap_limit(ledger, person, shift):
    """Upper bound on elapsed time for any regular start from _free, at full cap."""
    span = ledger.windows[person, shift.id].span
    if not span:
        return 0
    left, end = span
    longest, previous = 0, None
    for row in ledger.shift_items(person, shift.id):
        if not _fixed(row):
            continue  # A derived walk can be moved.
        if row.locked or row.line is None or not row.location_known:
            # A lock may lie inside a break or overlap another lock. Retain
            # only _free's outer end bound, even for a lock before the shift.
            return end - shift.start
        gap = row.start - left
        if gap > longest:
            # If the two neighbors differ, either the incoming or the
            # outgoing walk must change aircraft. Count this at most once.
            if previous is not None and previous != row.line and shift.in_regular_window(row.start):
                gap -= ledger.travel.changed_aircraft_minutes
            # Elapsed can include protected time in this optimistic bound,
            # but no start returned by _minutes can lie in a break. Take
            # the tighter independent bound without charging a walk twice.
            opened = shift.next_open(left)
            if opened is not None:
                longest = max(longest, min(gap, row.start - opened))
        previous, left = row.line, row.end
    opened = shift.next_open(left)
    return max(longest, end - opened) if opened is not None else longest


@dataclass(slots=True)
class _StartRanges:
    geometry: tuple
    ranges: tuple[tuple[int, int], ...]
    last_clip: tuple[int, int, tuple[tuple[int, int], ...]] | None = None

    def clip(self, first, stop):
        # An earlier fixed row sets arrival independently of the requested
        # release. A deadline can only truncate a gap from the right.
        ranges = self.ranges
        if not ranges or (first <= ranges[0][0] and ranges[-1][1] <= stop):
            return ranges
        if first >= ranges[-1][1] or stop <= ranges[0][0]:
            return ()
        clip = self.last_clip
        if clip is not None and clip[0] == first and clip[1] == stop:
            return clip[2]
        if len(ranges) == 1:
            result = ((max(first, ranges[0][0]), min(stop, ranges[0][1])),)
        else:
            result = tuple((max(first, a), min(stop, b)) for a, b in ranges if b > first and a < stop)
        self.last_clip = first, stop, result
        return result


class _SlotReuse:
    """Memoize necessary conditions for one immutable cut, purpose and duty ledger.

    Never retain a crew, a booking decision, or an activation count. Each search
    still probes the live ledger, including cross-shift occupancy and travel.
    """

    def __init__(self, eligibility, ledger, coverage=None, shifts=None):
        self.eligibility, self.ledger = eligibility, ledger
        # Only qualification pieces may outlive this decoder. They depend on
        # the cut's holding index, never on proposed or committed duty.
        self._intervals = coverage if coverage is not None else {}
        self._geometry = {}
        self._ranges = {}
        self._fits = {}
        self._empty = {}
        self._qualified = {}
        self._applicable = {}
        self._saturated = {}
        self._indexed_seats = 0
        self._coverage = {}
        self._horizon = None
        if shifts:
            self._horizon = (
                min(s.start for s in shifts.values()),
                max(s.ot_windows[-1][1] if s.ot_windows else s.end for s in shifts.values()),
            )

    @staticmethod
    def _remember(table, key, value):
        if len(table) >= _REUSE_LIMIT:
            table.clear()
        table[key] = value

    def intervals(self, person, bundle, window):
        # The interval authority reads only census and ordered AND/OR groups.
        # Final crew checks still use the complete, evidence-bearing bundle.
        # Intersecting one maximal qualification piece with the shift gives
        # the exact subinterval. Empty coverage stays empty. If there are
        # multiple alternatives, use the original shift query to preserve
        # overlapping, touching and interrupted holdings independently.
        horizon = self._horizon
        if (
            horizon is not None
            and type(window[0]) is int
            and type(window[1]) is int
            and horizon[0] <= window[0] < window[1] <= horizon[1]
        ):
            key = person, bundle.census, bundle.groups
            if key not in self._coverage:
                pieces = self.eligibility.bundle_intervals(person, bundle, horizon)
                self._remember(self._coverage, key, pieces if len(pieces) <= 1 else None)
            pieces = self._coverage[key]
            if pieces is not None:
                if not pieces:
                    return ()
                a, b = pieces[0]
                if a <= window[0] and window[1] <= b:
                    return (window,)
                if a >= window[1] or window[0] >= b:
                    return ()
                return ((max(a, window[0]), min(b, window[1])),)
        key = person, bundle.census, bundle.groups, window
        result = self._intervals.get(key)
        if result is None:
            result = self.eligibility.bundle_intervals(person, bundle, window)
            self._remember(self._intervals, key, result)
        return result

    def qualified(self, members, bundle, window):
        """Reuse an exact roster only when every member is constant over this shift."""
        key = members, bundle.census, bundle.groups, window
        if key in self._qualified:
            return self._qualified[key]
        whole = []
        for person in members:
            pieces = self.intervals(person, bundle, window)
            if pieces == (window,):
                whole.append(person)
            elif pieces:
                # A change anywhere in the window needs the exact segment check.
                self._remember(self._qualified, key, None)
                return None
        result = tuple(whole)
        self._remember(self._qualified, key, result)
        return result

    def applicable(self, person, team, window):
        """Preference uses the exact count, including skills outside this demand."""
        key = person, team, window
        if key in self._applicable:
            return self._applicable[key]
        count = 0
        for code in self.eligibility.team_demand.get(team, ()):
            pieces = self.eligibility.index.held_intervals(person, code, window)
            if pieces == (window,):
                count += 1
            elif pieces:
                self._remember(self._applicable, key, None)
                return None
        self._remember(self._applicable, key, count)
        return count

    def free(self, person, shift, phase, first, stop):
        """Clip a person's full shift gaps to this request's half-open start range."""
        ledger = self.ledger
        travel = ledger.travel
        if (
            type(travel) is not TravelPolicy
            or type(phase.line) is not int
            or type(phase.elapsed_minutes) is not int
            or phase.elapsed_minutes <= 0
            or not shift.start <= first < stop <= shift.cutoff_instant + 1
        ):
            return tuple(_free(ledger, person, shift, phase, first, stop))
        token = person, shift.id
        window = ledger.windows[token]
        rows = ledger.shift_items(person, shift.id)
        geometry = self._geometry.get(token)
        if (
            geometry is None
            or geometry[0] is not rows
            or geometry[1] is not shift
            or geometry[2] is not window
            or geometry[3] is not travel
        ):
            # Hold immutable objects directly. Replacing, removing or rolling
            # back duty changes tuple identity, even on the same shift label.
            geometry = rows, shift, window, travel, frozenset(r.line for r in rows if _fixed(r))
            self._remember(self._geometry, token, geometry)
        # TravelPolicy tests line equality only. An absent target line has
        # identical incoming and outgoing walks to every other absent line.
        line = phase.line if phase.line in geometry[4] else None
        key = person, shift.id, line, phase.elapsed_minutes
        entry = self._ranges.get(key)
        if entry is None or entry.geometry is not geometry:
            ranges = tuple(_free(ledger, person, shift, phase, shift.start, shift.cutoff_instant + 1))
            entry = _StartRanges(geometry, ranges)
            self._remember(self._ranges, key, entry)
        return entry.clip(first, stop)

    def active_with_room(self, pool, shift, members, active, revision, duration, count):
        """Screen fully activated pools on a repeated visit to unchanged duty."""
        key = pool, shift.id, members
        entry = self._saturated.get(key)
        if entry is None or entry[0] is not shift or entry[1] != revision:
            # Avoid building an index on each successive successful booking.
            self._remember(self._saturated, key, (shift, revision, None))
            return members.intersection(active)
        limits = entry[2]
        if limits is None:
            people = members.intersection(active)
            if len(people) > _REUSE_LIMIT:
                return people
            limits = sorted((_gap_limit(self.ledger, p, shift), p) for p in people)
            # Bound the number of seats built between clears as well as the
            # number of pools. Replacing an old revision still counts.
            if self._indexed_seats + len(limits) > _REUSE_LIMIT:
                self._saturated.clear()
                self._indexed_seats = 0
            self._saturated[key] = shift, revision, limits
            self._indexed_seats += len(limits)
        if len(limits) < count or limits[-count][0] < duration:
            return ()
        return [p for _, p in limits[bisect_left(limits, (duration,)) :]]

    def last_fit(self, shift, first, last, phase, bounds):
        # first and last already include release, concurrency and hint caps.
        # Every fit ends after first, so an earlier finish floor is redundant.
        key = shift.id, first, last, phase.elapsed_minutes, max(first, bounds.end), bounds.latest
        entry = self._fits.get(key)
        if entry is not None and entry[0] is shift:
            return entry[1]
        result = _last_fit(shift, first, last, phase, bounds)
        self._remember(self._fits, key, (shift, result))
        return result


def _seat_mask(cache, members, people, phase, shift, first, last, window):
    """Cover candidate starts at least once, twice or three times per minute.

    A person contributes at most one bit to a minute, even when there are
    alternative qualifications. Update higher thresholds first so one person
    cannot fill two seats. A partial qualification uses the full event sweep.
    """
    role = phase.role_demands[0]
    whole = cache.qualified(members, role.bundle, window)
    if whole is None:
        return None
    if len(whole) < len(members):
        people = whole if people is members else set(whole).intersection(people)
    if len(people) < role.count:
        return 0
    one = two = three = 0
    stop = min(last + 1, window[1] - phase.elapsed_minutes + 1)
    if first >= stop:
        return 0
    full = (1 << (stop - first)) - 1
    n = role.count
    for person in people:
        ranges = cache.free(person, shift, phase, first, stop)
        if not ranges:
            continue
        mask = 0
        for left, right in ranges:
            mask |= (1 << (right - first)) - (1 << (left - first))
        if n == 3:
            three |= mask & two
            if three == full:
                return full
        if n >= 2:
            two |= mask & one
            if n == 2 and two == full:
                return full
        one |= mask
        if n == 1 and one == full:
            return full
    return (one, two, three)[n - 1]


def _masked_minutes(shift, first, bits):
    """Intersect a nonempty availability mask with regular start minutes."""
    for a, b in shift.regular_windows:
        if b <= first:
            continue
        lower = max(a, first)
        available = bits >> (lower - first)
        if not available:
            break
        while available:
            t = lower + (available & -available).bit_length() - 1
            if t >= b:
                break
            # Emit an entire run of consecutive one bits at once.
            available >>= t - lower
            run = (available ^ (available + 1)).bit_length() - 1
            yield from range(t, min(t + run, b))
            lower = t + run
            available >>= run


def _possible(ctx, ledger, phase, shift, pool, first, last, cache=None):
    """Sweep start intervals, counting each person once even with alternative certs.

    Every actual finish is at least start + elapsed. The interval bounds
    deliberately ignore breaks in that lower bound and leave every possible
    minute to the ordinary fit, role matching and full booking checks.
    """
    trial = sweep_trial.current.get()
    role = phase.role_demands[0]
    if len(phase.role_demands) != 1 or not role.bundle or role.bundle.census == "unknown":
        if trial is not None:
            trial.calls["unsupported_role"] += 1
        yield from _minutes(shift, first, last)
        return
    members = people = ctx.pool_members(pool)
    if cache:
        # No assignment identity, preference or cross-shift duty affects the
        # necessary-condition sweep. A failed sweep remains empty only while
        # the pool's activation and its members' same-shift rows are unchanged.
        key = (
            pool,
            shift.id,
            phase.line,
            phase.elapsed_minutes,
            first,
            last,
            role.count,
            role.bundle.census,
            role.bundle.groups,
            people,
            ledger.pool_caps.get(pool),
            "WORK" in ledger.counted_kinds,
        )
        revision = ledger.pool_revision(pool)
        empty = cache._empty.get(key)
        if empty is not None and empty[0] is shift and empty[1] == revision:
            if trial is not None:
                trial.calls["cached_empty"] += 1
            return
    active, room = frozenset(), role.count
    if "WORK" in ledger.counted_kinds:
        cap = ledger.pool_caps[pool]
        if cap < role.count:
            if trial is not None:
                trial.calls["cap_gate"] += 1
            return
        active = ledger.active(pool)
        room = cap - len(active)
        if room <= 0:
            if (
                role.count
                and isinstance(cache, _SlotReuse)
                and cache.ledger is ledger
                and shift.regular_cap == shift.open_minutes
            ):
                people = cache.active_with_room(
                    pool, shift, people, active, revision, phase.elapsed_minutes, role.count
                )
            else:
                people = people.intersection(active)
    if len(people) < role.count:
        if trial is not None:
            trial.calls["crew_gate"] += 1
        return
    window = (shift.start, shift.ot_windows[-1][1] if shift.ot_windows else shift.end)
    if trial is not None:
        result = trial.attempt(
            ctx, ledger, phase, shift, people, active, room, first, last, window, cache, _free
        )
        if result is not None:
            possible, spans = result
            if cache and not possible:
                cache._remember(cache._empty, key, (shift, revision))
            for left, right in spans:
                yield from range(left, right)
            return
    # Count only free seats if every crew can activate or all candidates
    # are already active. Mixed crews still require the second event count.
    # Bound transient masks independently of the requested calendar horizon.
    if (
        isinstance(cache, _SlotReuse)
        and cache.ledger is ledger
        and 1 <= role.count <= 3
        and (room == 0 or room >= role.count)
        and window[0] <= first <= last
        and last - first < 4096
    ):
        mask = _seat_mask(cache, members, people, phase, shift, first, last, window)
        if mask is not None:
            if mask:
                yield from _masked_minutes(shift, first, mask)
            else:
                cache._remember(cache._empty, key, (shift, revision))
            return
    events, reusable = Counter(), Counter()
    for person in people:
        qualifications = (
            cache.intervals(person, role.bundle, window)
            if cache
            else ctx.eligibility.bundle_intervals(person, role.bundle, window)
        )
        if not qualifications:
            continue
        previous = first
        ranges = (
            cache.free(person, shift, phase, first, last + 1)
            if cache
            else _free(ledger, person, shift, phase, first, last + 1)
        )
        for left, right in ranges:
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
    possible = False
    previous = first
    for minute in sorted(events):
        # If n seats need filling and r new activations remain, a
        # feasible crew must include at least n-r already-active people.
        if count >= role.count and reuse + room >= role.count:
            possible = True
            yield from _minutes(shift, previous, minute - 1)
        count += events[minute]
        reuse += reusable[minute]
        previous = minute
    if cache and not possible:
        cache._remember(cache._empty, key, (shift, revision))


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
        self._cache = (
            _SlotReuse(ctx.eligibility, self.ledger, ctx._qualified, getattr(ctx, "shifts", None))
            if _REUSE_LIMIT and not exhaustive
            else None
        )
        self._shifts = {}
        self._cutoffs = {}

    def shifts(self, line):
        if line not in self._shifts:
            self._shifts[line] = tuple(self.ctx.line_shifts(line))
            self.result.paths_used.add("calendar")
        return self._shifts[line]

    def _first_shift(self, line, shifts, start):
        """Skip only the prefix whose every legal start precedes the job floor."""
        if self.exhaustive or not shifts or shifts[0].cutoff_instant >= start:
            return 0
        entry = self._cutoffs.get(line)
        if entry is None or entry[0] is not shifts:
            # Physical shifts can overlap and cutoffs need not be ordered.
            # Keep calendar order and bind the index to this immutable cut.
            limits = tuple(accumulate((s.cutoff_instant for s in shifts), max))
            self._cutoffs[line] = shifts, limits
        else:
            limits = entry[1]
        # A start exactly at cutoff remains admissible.
        return bisect_left(limits, start)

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
            _reuse=self._cache,
            _booking_only=True,
            _book_first=p.kind == "WORK" and exact is None,
        )
        if choice is None:
            return None, reason
        booking = choice.booking
        if reason == "BOOKED":
            return booking, ""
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
        shifts = self.shifts(p.line)
        first_shift = self._first_shift(p.line, shifts, bounds.start)
        for index in range(first_shift, len(shifts)):
            shift = shifts[index]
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
                else _possible(self.ctx, self.ledger, p, shift, pool.id, first, last, self._cache)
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
                last_fit = self._cache.last_fit if self._cache else _last_fit
                final = last_fit(shift, first, last, p, bounds)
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
