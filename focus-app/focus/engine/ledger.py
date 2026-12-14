"""Per-person chronological duty, including derived travel and locked physical history."""

from __future__ import annotations

from bisect import bisect_left, bisect_right, insort_right
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from operator import attrgetter
from types import MappingProxyType

from focus.calendar import maximum_ot_minutes as maximum_ot_minutes  # noqa: PLC0414 (public API)
from focus.contracts.planning import DutyKind
from focus.contracts.services import Segments
from focus.engine.duty_types import Booking, BookingRequest, DutyItem, LedgerError, PersonWindow
from focus.engine.tools import ToolCalendar
from focus.engine.travel import TravelPolicy
from focus.policy import Policy, PolicyError


def activation_fraction(policy: Policy) -> tuple[int, int]:
    numerator = policy.int("activation.fraction_numerator")
    denominator = policy.int("activation.fraction_denominator")
    if (
        policy.bool("activation.minimum_one_exception")
        or not 0 <= numerator <= denominator
        or not denominator
    ):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "activation")
    return numerator, denominator


_KINDS = frozenset(("WORK", "TOOL", "WAIT", "OTHER", "TRAVEL"))
_ORDER = attrgetter("start", "end", "id")
_END = attrgetter("end")
_RANK_CACHE_LIMIT = 4096
type _Rows = tuple[DutyItem, ...]


def counted_duty_kinds(policy: Policy) -> frozenset[str]:
    counted = frozenset(policy.seq("activation.counted_duty_kinds"))
    if not counted <= _KINDS:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "activation.counted_duty_kinds")
    return counted


def tool_reservation_policy(policy: Policy) -> str:
    mode = policy.str("tools.reservation_policy")
    if mode != "NONE_UNLESS_SOURCED":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "tools.reservation_policy")
    return mode


def _fixed(item: DutyItem) -> bool:
    return item.locked or item.kind != "TRAVEL"


def transfer_interval(window: PersonWindow, prior_end: int, minutes: int) -> tuple[int, int] | None:
    """First legal contiguous open interval after the prior duty, if one exists."""
    for left, right in window.open_windows():
        start = max(left, prior_end)
        if start + minutes <= right:
            return start, start + minutes
    return None


def _overlap(start: int, end: int, windows) -> int:
    total = 0
    for left, right in windows:
        if left >= end:
            break
        if right > start:
            total += min(end, right) - max(start, left)
    return total


def _budget(
    window: PersonWindow, rows: _Rows, *, check: bool, prior: tuple[int, int] = (0, 0)
) -> tuple[int, int]:
    regular, overtime = prior
    for duty in rows:
        ot = _overlap(duty.start, duty.end, window.ot)
        if duty.locked:
            span = window.span
            reg = _overlap(duty.start, duty.end, (span,)) - ot if span else 0
        else:
            reg = _overlap(duty.start, duty.end, window.regular)
            if check and reg + ot != duty.minutes:
                raise LedgerError("OUTSIDE_ADMITTED_WINDOW", duty.id)
        regular += reg
        overtime += ot
    if check:
        if regular > window.regular_cap:
            raise LedgerError("REGULAR_CAP", f"{regular} > {window.regular_cap}")
        if overtime > window.ot_cap:
            raise LedgerError("OT_CAP", f"{overtime} > {window.ot_cap}")
    return regular, overtime


def validated_segments(segments) -> Segments:
    """Preserve exact bounds and reject overlaps before probing any resources."""
    try:
        spans = tuple((s, e, ot) for s, e, ot in segments)
        previous = None
        for s, e, ot in spans:
            if (
                type(s) is not int
                or type(e) is not int
                or type(ot) is not bool
                or e <= s
                or (previous is not None and s < previous)
            ):
                raise LedgerError("SEGMENTS_INVALID")
            previous = e
    except (TypeError, ValueError) as exc:
        raise LedgerError("SEGMENTS_INVALID") from exc
    if not spans:
        raise LedgerError("SEGMENTS_INVALID")
    return spans


class DutyLedger:
    """Serial placement authority. Probes never reserve resources or move existing duty."""

    def __init__(
        self,
        windows: Mapping[tuple[str, str], PersonWindow],
        travel: TravelPolicy,
        pool_caps: Mapping[str, int],
        counted_kinds: Iterable[DutyKind],
        tools: ToolCalendar | None = None,
    ):
        self.windows = MappingProxyType(windows)
        self.travel = travel
        self.pool_caps = MappingProxyType(pool_caps)
        self.counted_kinds = frozenset(counted_kinds)
        self.tools = tools if tools is not None else ToolCalendar({})
        self.problems: list[str] = []
        self._shifts: dict[tuple[str, str], _Rows] = {}
        # One summary per committed person-shift, invalidated on replacement
        # and rollback. Probes never cache proposed bookings.
        self._single_line: dict[tuple[str, str], tuple[PersonWindow, int, tuple[int, int]]] = {}
        # Ranking reads the same committed hours for many competing requests.
        # These totals can include invalid locked history and never authorize a booking.
        self._rank_minutes: dict[tuple[str, str], tuple[PersonWindow, _Rows, tuple[int, int]]] = {}
        self._timeline: dict[str, list[DutyItem]] = {}
        self._active: dict[str, dict[str, int]] = {}
        # One revision per pool. A revision is only an invalidation token:
        # rollback restores duty but still advances affected pool revisions.
        self._pool_revisions: dict[str, int] = {}
        self._bookings: dict[str, Booking] = {}
        self._undo = []
        self._depth = 0
        self._overlapping_history: set[str] = set()
        self._overlap_undo: list[str] = []

    def shift_items(self, person: str, shift_id: str) -> _Rows:
        return self._shifts.get((person, shift_id), ())

    def items(self, person: str) -> list[DutyItem]:
        return sorted(self._timeline.get(person, ()), key=_ORDER)

    def all_items(self) -> list[DutyItem]:
        return [i for person in sorted(self._timeline) for i in self.items(person)]

    def bookings(self) -> dict[str, Booking]:
        return {key: self._bookings[key] for key in sorted(self._bookings)}

    def booking(self, assignment_id: str) -> Booking | None:
        return self._bookings.get(assignment_id)

    def active(self, pool_id: str) -> frozenset[str]:
        return frozenset(self._active.get(pool_id, ()))

    def pool_revision(self, pool_id: str) -> int:
        """Version of same-shift occupancy and counted activation for this pool."""
        return self._pool_revisions.get(pool_id, 0)

    def duty_minutes(self, person: str, shift_id: str) -> tuple[int, int]:
        key = person, shift_id
        rows = self._shifts.get(key)
        window = self.windows.get(key)
        if not rows or not window:
            return 0, 0
        saved = self._single_line.get(key)
        if saved is not None and saved[0] is window:
            return saved[2]
        ranked = self._rank_minutes.get(key)
        if ranked is not None and ranked[0] is window and ranked[1] is rows:
            return ranked[2]
        amounts = _budget(window, rows, check=False)
        if len(self._rank_minutes) >= _RANK_CACHE_LIMIT:
            self._rank_minutes.clear()
        self._rank_minutes[key] = window, rows, amounts
        return amounts

    def last_located(self, person: str, shift_id: str, before: int) -> DutyItem | None:
        for row in reversed(self.shift_items(person, shift_id)):
            if row.end <= before and _fixed(row):
                return row
        return None

    def free_points(self, person: str, shift_id: str) -> list[int]:
        """Candidate boundaries, including later starts after transfers and cross-shift duty."""
        window = self.windows.get((person, shift_id))
        if not window or not window.span:
            return []
        left, right = window.span
        points = {s for s, _ in window.open_windows()}
        rows = self._timeline.get(person, ())
        for i in range(bisect_right(rows, left, key=_END), len(rows)):
            row = rows[i]
            if row.end > right:
                break
            points.add(row.end)
            if not _fixed(row):
                points.add(max(left, row.start))
            elif row.shift_id == shift_id:
                delay = (
                    self.travel.changed_aircraft_minutes
                    if row.location_known
                    else self.travel.unknown_origin_minutes
                )
                if delay and (span := transfer_interval(window, row.end, delay)):
                    points.add(span[1])
        return sorted(points)

    def _overlaps(self, person, shift_id, start, end, *, other_only=False) -> bool:
        # Bisection is by physical end, not shift label. Locked history may
        # itself contain overlaps, so do not assume starts are monotone.
        rows = self._timeline.get(person)
        if not rows:
            return False
        for i in range(bisect_right(rows, start, key=_END), len(rows)):
            row = rows[i]
            if row.start < end and (row.shift_id != shift_id or (not other_only and _fixed(row))):
                return True
            if row.start >= end and person not in self._overlapping_history:
                break
        return False

    def conflict_at(self, person, shift_id, pool_id, segments):
        """Return a blocking segment or membership code. Probes need no exception."""
        window = self.windows.get((person, shift_id))
        if not window:
            return "PERSON_NOT_AVAILABLE"
        if pool_id != window.pool_id:
            return "POOL_MISMATCH"
        for start, end, _ in segments:
            if self._overlaps(person, shift_id, start, end):
                return start, end
        return None

    def person_conflict(self, person, shift_id, pool_id, segments) -> LedgerError | None:
        problem = self.conflict_at(person, shift_id, pool_id, segments)
        if problem is None:
            return None
        if isinstance(problem, str):
            return LedgerError(problem, shift_id if problem == "PERSON_NOT_AVAILABLE" else pool_id)
        start, end = problem
        return LedgerError("PERSON_OVERLAP", f"{shift_id} [{start}, {end})")

    def cap_problem(self, pool_id, crew, kind, active=None) -> LedgerError | None:
        cap = self.pool_caps.get(pool_id)
        if cap is None:
            return LedgerError("POOL_UNKNOWN", pool_id)
        if kind in self.counted_kinds:
            if active is None:
                active = self._active.get(pool_id, ())
            if len(active) + sum(p not in active for p in set(crew)) > cap:
                return LedgerError("ACTIVATION_CAP", pool_id)
        return None

    def _derive(self, window: PersonWindow, fixed: list[DutyItem]) -> _Rows:
        out = []
        prev = None
        for item in sorted(fixed, key=_ORDER):
            if prev and item.start < prev.end:
                raise LedgerError("PERSON_OVERLAP", item.shift_id)
            if prev and not item.locked and item.line is not None:
                minutes = self.travel.minutes(prev.line, prev.location_known, item.line)
                if minutes is None:
                    raise LedgerError("TRAVEL_ORIGIN_UNKNOWN", item.id)
                if minutes:
                    span = transfer_interval(window, prev.end, minutes)
                    if span is None or span[1] > item.start:
                        raise LedgerError("TRAVEL_INFEASIBLE", item.id)
                    start, end = span
                    if self._overlaps(item.person, item.shift_id, start, end, other_only=True):
                        raise LedgerError("PERSON_OVERLAP", f"transfer to {item.id}")
                    out.append(
                        DutyItem(
                            f"T:{item.id}",
                            item.person,
                            start,
                            end,
                            "TRAVEL",
                            item.line,
                            prev.line if prev.location_known else None,
                            True,
                            item.shift_id,
                            item.pool_id,
                            item.assignment_id,
                        )
                    )
            out.append(item)
            prev = item
        rows = tuple(out)
        _budget(window, rows, check=True)
        return rows

    def _unchanged_minutes(self, key, window, prior, line):
        saved = self._single_line.get(key)
        if saved is not None and saved[0] is window:
            return saved[2] if saved[1] == line else None
        for row in prior:
            if row.line != line or row.locked or row.kind == "TRAVEL" or not row.location_known:
                return None
        try:
            amounts = _budget(window, prior, check=True)
        except LedgerError:
            # On a changed window, replay in chronological order so that
            # the first failing row (possibly a new segment) is preserved.
            return None
        self._single_line[key] = window, line, amounts
        return amounts

    def fits_without_transfer(self, person, shift_id, line, segments) -> bool:
        """Sufficient test for a conflict-free person's work *before* activation.

        For a single aircraft, validated prior duty cannot change when the
        policy requires no walk. New work inside the recorded windows with
        budget left therefore needs no speculative DutyItems. An ambiguous
        window, lock or aircraft change goes back to the normal full probe.
        """
        if self.travel.same_aircraft_minutes:
            return False
        key = person, shift_id
        window = self.windows[key]
        prior = self._shifts.get(key)
        if prior:
            amounts = self._unchanged_minutes(key, window, prior, line)
            if amounts is None:
                return False
            regular, overtime = amounts
        else:
            regular = overtime = 0
        for start, end, ot in segments:
            for a, b in window.ot if ot else window.regular:
                if a <= start and end <= b:
                    break
            else:
                return False
            if ot:
                overtime += end - start
            else:
                regular += end - start
        return regular <= window.regular_cap and overtime <= window.ot_cap

    def _insert(self, key, additions: _Rows) -> _Rows:
        """Insert only after checking physical overlap against every shift.

        With zero travel on one aircraft, inserting at either end or in a
        gap cannot change any other person's or segment's duty. Every new
        segment still needs its own window and cumulative budget checks.
        Replay all fixed work whenever the walk sequence might change.
        """
        window = self.windows[key]
        prior = self._shifts.get(key, ())
        line = additions[0].line
        if line is not None and not self.travel.same_aircraft_minutes:
            if not prior:
                _budget(window, additions, check=True)
                return additions
            amounts = self._unchanged_minutes(key, window, prior, line)
            if amounts is not None:
                _budget(window, additions, check=True, prior=amounts)
                if prior[-1].end <= additions[0].start:
                    return prior + additions
                if additions[-1].end <= prior[0].start:
                    return additions + prior
                return tuple(sorted(prior + additions, key=_ORDER))
        fixed = [item for item in prior if _fixed(item)]
        fixed.extend(additions)
        return self._derive(window, fixed)

    def _check_activation(self, pool_id, proposed, kind):
        if kind in self.counted_kinds:
            problem = self.cap_problem(pool_id, proposed, kind)
        elif "TRAVEL" in self.counted_kinds:
            # Even uncounted placements can introduce or remove a counted walk.
            active = set(self._active.get(pool_id, ()))
            active.difference_update(proposed)
            crew = [
                p for p, rows in proposed.items() if any(i.kind in self.counted_kinds for i in rows)
            ]
            problem = self.cap_problem(pool_id, crew, "TRAVEL", active)
        else:
            problem = self.cap_problem(pool_id, (), kind)
        if problem:
            raise problem

    def plan(
        self, assignment_id, crew, line, shift_id, pool_id, segments, kind="WORK", tools=()
    ) -> Booking:
        if assignment_id in self._bookings:
            raise LedgerError("ASSIGNMENT_EXISTS", assignment_id)
        crew = tuple(crew)
        if not crew:
            raise LedgerError("CREW_EMPTY")
        if len(set(crew)) != len(crew):
            raise LedgerError("CREW_DUPLICATE_PERSON")
        spans = validated_segments(segments)
        if kind not in _KINDS or kind == "TRAVEL":
            raise LedgerError("DUTY_KIND_INVALID", kind)
        if kind in ("WORK", "WAIT") and type(line) is not int:
            raise LedgerError("DUTY_TARGET_UNKNOWN", assignment_id)
        tools = (tools,) if isinstance(tools, str) else tuple(tools)
        if tools and (code := self.tools.check_all(tools, spans[0][0], spans[-1][1])):
            raise LedgerError(code, assignment_id)
        proposed = {}
        for p in crew:
            if conflict := self.person_conflict(p, shift_id, pool_id, spans):
                raise conflict
            additions = []
            for seq, (start, end, _) in enumerate(spans):
                ident = f"D:{len(assignment_id)}:{assignment_id}:{p}:{seq}"
                additions.append(
                    DutyItem(
                        ident,
                        p,
                        start,
                        end,
                        kind,
                        line,
                        None,
                        line is not None,
                        shift_id,
                        pool_id,
                        assignment_id,
                    )
                )
            proposed[p] = self._insert((p, shift_id), tuple(additions))
        self._check_activation(pool_id, proposed, kind)
        return Booking(assignment_id, kind, line, shift_id, pool_id, crew, spans, tools, proposed)

    def _replace_shift(self, key, rows):
        """Replace one immutable shift and its physical and active-head index entries."""
        person, _ = key
        old = self._shifts.get(key, ())
        self._single_line.pop(key, None)
        self._rank_minutes.pop(key, None)
        timeline = self._timeline.setdefault(person, [])
        # Unchanged fixed duty often spans the entire existing shift. Avoid
        # removing it from a long cross-shift timeline only to reinsert it.
        common, limit = 0, min(len(old), len(rows))
        while common < limit and old[common] is rows[common]:
            common += 1
        for item in old[common:]:
            pos = bisect_left(timeline, item.end, key=_END)
            while timeline[pos] is not item:
                pos += 1
            timeline.pop(pos)
        for item in rows[common:]:
            insort_right(timeline, item, key=_END)
        if not timeline:
            del self._timeline[person]
        if rows:
            self._shifts[key] = rows
        else:
            self._shifts.pop(key, None)
        # Uncounted work still blocks a seat. A carry-in on a different
        # shift may also change activation if it names this pool.
        window = self.windows.get(key)
        affected = {window.pool_id} if window else set()
        for entries, change in ((old, -1), (rows, 1)):
            pools = {
                r.pool_id for r in entries if r.pool_id is not None and r.kind in self.counted_kinds
            }
            affected.update(pools)
            for pool in pools:
                counts = self._active.setdefault(pool, {})
                n = counts.get(person, 0) + change
                if n:
                    counts[person] = n
                else:
                    del counts[person]
                    if not counts:
                        del self._active[pool]
        for pool in affected:
            self._pool_revisions[pool] = self.pool_revision(pool) + 1

    def _apply(self, proposed, shift_id, assignment_id=None, booking=None):
        if self._depth:
            old = {p: self.shift_items(p, shift_id) for p in proposed}
            self._undo.append((old, shift_id, assignment_id, self._bookings.get(assignment_id)))
        for person, rows in proposed.items():
            self._replace_shift((person, shift_id), rows)
        if assignment_id is not None:
            if booking is not None:
                self._bookings[assignment_id] = booking
            else:
                del self._bookings[assignment_id]

    def add_locked(self, item_id, person, start, end, kind, line, shift_id, pool_id) -> None:
        """Keep locked physical facts even if they exceed a limit or overlap."""
        window = self.windows.get((person, shift_id))
        if window and window.pool_id != pool_id:
            if pool_id is not None:
                self.problems.append(f"POOL_MISMATCH: locked duty {item_id}")
            # The admitted person-shift window is the unique pool authority.
            pool_id = window.pool_id
        if kind not in _KINDS:
            self.problems.append(f"CARRY_IN_KIND_UNKNOWN: {item_id}")
            kind = "OTHER"
        item = DutyItem(
            item_id,
            person,
            start,
            end,
            kind,
            line,
            None,
            line is not None,
            shift_id,
            pool_id,
            None,
            True,
        )
        old = self.shift_items(person, shift_id)
        rows = tuple(sorted((*old, item), key=_ORDER))
        try:
            if self._overlaps(person, shift_id, start, end):
                raise LedgerError("PERSON_OVERLAP", item_id)
            if window:
                rows = self._derive(window, [i for i in rows if _fixed(i)])
        except LedgerError as exc:
            self.problems.append(f"{exc.code}: locked duty {item_id}")
            # The retained history may now be out of start order in the
            # end-sorted index. Disable early termination just for this person.
            if person not in self._overlapping_history:
                if self._depth:
                    self._overlap_undo.append(person)
                self._overlapping_history.add(person)
        self._apply({person: rows}, shift_id)
        if pool_id in self.pool_caps and len(self._active.get(pool_id, ())) > self.pool_caps[pool_id]:
            self.problems.append(f"ACTIVATION_CAP: locked duty {item_id}")

    def _commit(self, booking: Booking) -> None:
        if booking.tools:
            self.tools.reserve(
                booking.assignment_id, booking.tools, booking.segments[0][0], booking.segments[-1][1]
            )
        self._apply(booking.new_shift_items, booking.shift_id, booking.assignment_id, booking)

    def commit(self, booking: Booking) -> None:
        # A saved probe can predate another booking, a removal or rollback. Derive
        # from its request alone and never trust a caller's proposed shift rows.
        self._commit(self.plan(*booking.request().args()))

    def book(
        self, assignment_id, crew, line, shift_id, pool_id, segments, kind="WORK", tools=()
    ) -> Booking:
        booking = self.plan(assignment_id, crew, line, shift_id, pool_id, segments, kind, tools)
        self._commit(booking)
        return booking

    def remove(self, assignment_id: str) -> Booking:
        booking = self._bookings.get(assignment_id)
        if not booking:
            raise LedgerError("ASSIGNMENT_UNKNOWN", assignment_id)
        shift_id = booking.shift_id
        proposed = {}
        for p in booking.crew:
            kept = [
                i
                for i in self.shift_items(p, shift_id)
                if _fixed(i) and i.assignment_id != assignment_id
            ]
            proposed[p] = self._derive(self.windows[p, shift_id], kept)
        if "TRAVEL" in self.counted_kinds:
            self._check_activation(booking.pool_id, proposed, None)
        if booking.tools:
            self.tools.release(assignment_id)
        self._apply(proposed, shift_id, assignment_id)
        return booking

    def swap(
        self, first_id, second_id, first_new: BookingRequest, second_new: BookingRequest
    ) -> tuple[Booking, Booking]:
        with self.transaction():
            self.remove(first_id)
            self.remove(second_id)
            return self.book(*first_new.args()), self.book(*second_new.args())

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Nested savepoints journal only touched shifts, bookings and tool reservations."""
        mark = len(self._undo)
        issues = len(self.problems)
        overlaps = len(self._overlap_undo)
        self._depth += 1
        try:
            with self.tools.transaction():
                yield
        except BaseException:
            self._depth -= 1
            while len(self._undo) > mark:
                old, shift_id, ident, booking = self._undo.pop()
                for person, rows in old.items():
                    self._replace_shift((person, shift_id), rows)
                if ident is not None:
                    if booking:
                        self._bookings[ident] = booking
                    else:
                        self._bookings.pop(ident, None)
            del self.problems[issues:]
            while len(self._overlap_undo) > overlaps:
                self._overlapping_history.remove(self._overlap_undo.pop())
            raise
        else:
            self._depth -= 1
            if not self._depth:
                self._undo.clear()
                self._overlap_undo.clear()
