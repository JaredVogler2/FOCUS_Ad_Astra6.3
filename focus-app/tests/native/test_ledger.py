"""P30 §6.5 / A146 differential harness. Only a Python control runs here.

Pass a direct kernel adapter to compare_ledger for native trials. The adapter must
not call a production dispatcher that can silently substitute the reference.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from random import Random
from typing import Protocol

import pytest

from focus.codec import canonical_bytes
from focus.contracts.runs import Phase
from focus.engine.duty_types import Booking, BookingRequest, DutyItem, LedgerError
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.max.optimizer.slots import Bounds, SlotSearch
from focus.engine.model import EngineContext
from tests.unit.test_engine_context import S1, snapshot

__all__ = ["SEEDS", "compare_ledger", "snapshot"]

SEEDS = (2601027, 130019, 300146, 1460450)
STEPS = 450
_TOOLS = {"cart": 2, "fixture": 1}


@dataclass(frozen=True)
class LedgerState:
    """Observable physical timeline and reservations. Revision counters are private."""

    duties: tuple[DutyItem, ...]
    bookings: tuple[Booking, ...]
    active: tuple[tuple[str, tuple[str, ...]], ...]
    minutes: tuple[tuple[str, str, int, int], ...]
    tools: tuple[tuple[str, str, int, int], ...]
    problems: tuple[str, ...]


class Adapter(Protocol):
    """Reject mutations with LedgerError(code, detail). Successful searches commit."""

    def insert(self, request: BookingRequest) -> Booking: ...
    def remove(self, assignment_id: str) -> Booking: ...
    def swap(self, first: BookingRequest, second: BookingRequest) -> tuple[Booking, Booking]: ...
    def search(
        self, phase: Phase, bounds: Bounds, assignment_id: str
    ) -> tuple[Booking | None, str]: ...
    def state(self) -> LedgerState: ...


class PythonLedger:
    def __init__(self, ctx: EngineContext, *, exhaustive=False):
        self.ledger = ctx.new_ledger()
        self.slots = SlotSearch(ctx, DecodeResult(self.ledger), exhaustive=exhaustive)
        self.pools = sorted(pool.id for pool in ctx.pools.values() if pool.shift_id == S1)
        self.windows = sorted(key for key in ctx.windows if key[1] == S1)

    def insert(self, request):
        return self.ledger.book(*request.args())

    def remove(self, assignment_id):
        return self.ledger.remove(assignment_id)

    def swap(self, first, second):
        return self.ledger.swap(first.assignment_id, second.assignment_id, first, second)

    def search(self, phase, bounds, assignment_id):
        return self.slots.find(phase, bounds, assignment_id)

    def state(self):
        ledger = self.ledger
        return LedgerState(
            tuple(ledger.all_items()),
            tuple(ledger.bookings().values()),
            tuple((pool, tuple(sorted(ledger.active(pool)))) for pool in self.pools),
            tuple((*key, *ledger.duty_minutes(*key)) for key in self.windows),
            ledger.tools.reservations(),
            tuple(ledger.problems),
        )


class _Trace:
    """Only reference bookings and a local PRNG influence the next operation."""

    def __init__(self, ctx, seed):
        self.rng = Random(seed)
        self.shift = ctx.shifts[S1]
        self.teams = {
            pool.id: sorted(ctx.pool_members(pool.id))
            for pool in ctx.pools.values()
            if pool.shift_id == S1 and ctx.pool_members(pool.id)
        }
        self.work = sorted(
            (p for p in ctx.open_phases if p.kind == "WORK" and p.elapsed_minutes),
            key=lambda p: p.id,
        )

    def next(self, index, state):
        rng, shift, bookings = self.rng, self.shift, state.bookings
        name = f"trial-{index}"
        draw = rng.randrange(100)
        if draw < 18:
            target = rng.choice(bookings).assignment_id if bookings and rng.randrange(8) else name
            return "remove", (target,)
        if draw < 39 and len(bookings) >= 2:
            a, b = (booking.request() for booking in rng.sample(bookings, 2))
            if rng.randrange(5) == 0:
                # The first replacement may succeed before the second fails.
                return "swap", (a, replace(b, crew=b.crew * 2))
            if a.pool_id == b.pool_id and rng.randrange(2):
                return "swap", (replace(a, crew=b.crew), replace(b, crew=a.crew))
            return "swap", (replace(a, segments=b.segments), replace(b, segments=a.segments))

        start = rng.randint(shift.start, shift.cutoff_instant)
        if 39 <= draw < 65:
            phase = rng.choice(self.work)
            last = start + rng.randrange(18) if rng.randrange(2) else None
            # The latest finish restricts the search to this actual shift, while
            # a missing start ceiling lets us compare the precise crew failure.
            latest = min(shift.end, start + phase.elapsed_minutes + rng.randint(-5, 55))
            floor = start + rng.randint(0, phase.elapsed_minutes + 5)
            return "search", (phase, Bounds(start, floor, last, latest), name)

        pool = rng.choice(sorted(self.teams))
        crew = tuple(rng.sample(self.teams[pool], rng.choice((1, 1, 2))))
        duration = rng.randint(2, 45)
        fit = shift.advance(start, duration, 0)
        spans = fit[1] if fit else ((start, start + duration, False),)
        if bookings and rng.randrange(12) == 0:
            name = rng.choice(bookings).assignment_id
        request = BookingRequest(
            name,
            crew,
            rng.randint(1301, 1306),
            S1,
            pool,
            spans,
            rng.choice(("WORK", "WORK", "WAIT", "TOOL", "OTHER")),
            rng.choice(((), (), ("fixture",), ("cart",), ("cart", "cart"), ("cart", "fixture"))),
        )
        return "insert", (request,)


def _run(adapter, op, args):
    try:
        answer = getattr(adapter, op)(*args)
    except LedgerError as error:
        if op == "search":
            raise
        return False, (error.code, error.detail)
    return op != "search" or answer[0] is not None, answer


def _same(expected, actual):
    # Dataclass equality compares fields and sequence types. Canonical bytes also
    # distinguish integers from booleans even when Python equates them.
    return expected == actual and canonical_bytes(expected) == canonical_bytes(actual)


def compare_ledger(snapshot, seed: int, candidate_factory: Callable[[EngineContext], Adapter]):
    """Run 450 operations and stop at the first differing answer or observable state."""
    ctx = EngineContext.from_snapshot(snapshot, tool_capacity=_TOOLS)
    reference = PythonLedger(ctx, exhaustive=True)
    candidate = candidate_factory(EngineContext.from_snapshot(snapshot, tool_capacity=_TOOLS))
    trace = _Trace(ctx, seed)
    counts = Counter()
    previous = reference.state()
    assert _same(previous, candidate.state()), f"seed={seed} initial state"
    for i in range(STEPS):
        op, args = trace.next(i, previous)
        detail = f"seed={seed} step={i} operation={op}"
        expected = _run(reference, op, args)
        actual = _run(candidate, op, args)
        assert _same(expected, actual), (
            f"{detail} answer",
            args,
            expected,
            actual,
        )
        current = reference.state()
        if not expected[0]:
            assert previous == current, f"{detail} reference rollback"
        assert _same(current, candidate.state()), f"{detail} state"
        previous = current
        counts[op, expected[0]] += 1
    assert sum(counts.values()) == STEPS
    for op in ("insert", "remove", "swap", "search"):
        assert counts[op, True] and counts[op, False], (seed, counts)
    return counts


@pytest.mark.parametrize("seed", SEEDS)
def test_python_control_against_exhaustive_python(snapshot, seed):
    compare_ledger(snapshot, seed, PythonLedger)


def test_harness_detects_divergent_search_answer(snapshot):
    class WrongResult(PythonLedger):
        def search(self, *args):
            booking, _ = super().search(*args)
            return booking, "INCORRECT_REASON"

    with pytest.raises(AssertionError, match="operation=search answer"):
        compare_ledger(snapshot, SEEDS[0], WrongResult)


def test_harness_detects_divergent_state_even_with_correct_answer(snapshot):
    class LostBooking(PythonLedger):
        def insert(self, request):
            answer = super().insert(request)
            self.remove(answer.assignment_id)
            return answer

    with pytest.raises(AssertionError, match="operation=insert state"):
        compare_ledger(snapshot, SEEDS[0], LostBooking)
