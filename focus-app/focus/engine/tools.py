"""Shared tool inventory on the half-open UTC minute timeline (G20)."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from types import MappingProxyType

from focus.engine.duty_types import LedgerError

type _Timeline = list[tuple[int, int]]
type _Request = tuple[tuple[str, int], ...]
type _Reservation = tuple[_Request, int, int]


def _request(tools: str | Iterable[str]) -> _Request:
    if isinstance(tools, str):
        return ((tools, 1),)
    return tuple(Counter(tools).items())


def _change(levels: _Timeline, start: int, end: int, delta: int) -> None:
    """Add delta only inside [start, end). Keep exactly the times where usage changes."""
    left = bisect_left(levels, (start,))
    right = bisect_left(levels, (end,))
    before = levels[left - 1][1] if left else 0
    inside = before
    i = left
    if i < right and levels[i][0] == start:
        inside = levels[i][1]
        i += 1
    updated = [(start, inside + delta)] if inside + delta != before else []
    for index in range(i, right):
        instant, inside = levels[index]
        updated.append((instant, inside + delta))
    after = inside
    if right < len(levels) and levels[right][0] == end:
        after = levels[right][1]
        right += 1
    if inside + delta != after:
        updated.append((end, after))
    levels[left:right] = updated


class ToolCalendar:
    """Serial ledger component. Check the complete requested set before mutating inventory.

    Each timeline stores the quantity in use immediately after its change points.
    This lets an interval query start at the first relevant change, independent of
    prior checkout count. Multiple copies of a tool in one request consume that
    many units simultaneously.
    """

    def __init__(self, capacity: Mapping[str, int]):
        inventory = dict(capacity)
        if any(
            not isinstance(k, str) or not k.strip() or type(n) is not int or n < 0
            for k, n in inventory.items()
        ):
            raise ValueError("tool capacity requires named tools and nonnegative integer counts")
        self.capacity = MappingProxyType(inventory)
        self._usage: dict[str, _Timeline] = {k: [] for k in inventory}
        self._booked: dict[str, _Reservation] = {}
        self._undo: list[tuple[str, _Reservation, int]] = []
        self._depth = 0

    def copy(self) -> ToolCalendar:
        result = ToolCalendar(self.capacity)
        result._usage = {tool: levels.copy() for tool, levels in self._usage.items()}
        result._booked = self._booked.copy()
        return result

    def reservations(self) -> tuple[tuple[str, str, int, int], ...]:
        return tuple(
            sorted(
                (ident, tool, start, end)
                for ident, (request, start, end) in self._booked.items()
                for tool, count in request
                for _ in range(count)
            )
        )

    def _check(self, request: _Request, start: int, end: int) -> str | None:
        if type(start) is not int or type(end) is not int or end <= start:
            return "SEGMENTS_INVALID"
        for tool, count in request:
            capacity = self.capacity.get(tool)
            if capacity is None:
                return "TOOL_UNKNOWN"
            if type(count) is not int or count <= 0:
                return "TOOL_UNAVAILABLE"
            remaining = capacity - count
            levels = self._usage[tool]
            # The quantity at start includes checkouts and releases at that instant.
            i = bisect_right(levels, (start, capacity))
            if remaining < 0 or (i and levels[i - 1][1] > remaining):
                return "TOOL_UNAVAILABLE"
            while i < len(levels) and levels[i][0] < end:
                if levels[i][1] > remaining:
                    return "TOOL_UNAVAILABLE"
                i += 1
        return None

    def check(self, tool: str, start: int, end: int) -> str | None:
        return self._check(((tool, 1),), start, end)

    def check_all(self, tools: str | Iterable[str], start: int, end: int) -> str | None:
        return self._check(_request(tools), start, end)

    def _apply(self, assignment_id: str, reservation: _Reservation, sign: int) -> None:
        request, start, end = reservation
        for tool, quantity in request:
            _change(self._usage[tool], start, end, sign * quantity)
        if sign == 1:
            self._booked[assignment_id] = reservation
        else:
            del self._booked[assignment_id]

    def reserve(self, assignment_id: str, tools: str | Iterable[str], start: int, end: int) -> None:
        if assignment_id in self._booked:
            raise LedgerError("ASSIGNMENT_EXISTS", assignment_id)
        request = _request(tools)
        error = self._check(request, start, end)
        if error:
            raise LedgerError(error, f"tool checkout for {assignment_id} [{start}, {end})")
        if request:
            reservation = request, start, end
            self._apply(assignment_id, reservation, 1)
            if self._depth:
                self._undo.append((assignment_id, reservation, -1))

    def release(self, assignment_id: str) -> None:
        reservation = self._booked.get(assignment_id)
        if reservation is not None:
            self._apply(assignment_id, reservation, -1)
            if self._depth:
                self._undo.append((assignment_id, reservation, 1))

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Rollback touches only affected checkouts. Inner commits remain undoable by the parent."""
        mark = len(self._undo)
        self._depth += 1
        try:
            yield
        except BaseException:
            while len(self._undo) > mark:
                self._apply(*self._undo.pop())
            raise
        finally:
            self._depth -= 1
            if not self._depth:
                self._undo.clear()
