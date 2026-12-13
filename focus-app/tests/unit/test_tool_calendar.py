"""Exact interval capacity, including the same ledger's speculative swaps and removals."""

from collections import Counter
from itertools import combinations_with_replacement
from random import Random

import pytest

from focus.engine.duty_types import LedgerError
from focus.engine.tools import ToolCalendar


def test_a40_contiguous_checkout_needs_peak_concurrency_not_total_intersections():
    tools = ToolCalendar({"lift": 2})
    tools.reserve("left", "lift", 10, 20)
    tools.reserve("right", "lift", 20, 30)
    assert tools.check("lift", 10, 30) is None
    tools.reserve("entire", ("lift",), 10, 30)
    assert tools.check("lift", 0, 11) == "TOOL_UNAVAILABLE"
    assert tools.check("lift", 29, 31) == "TOOL_UNAVAILABLE"
    assert tools.check("lift", 0, 10) is None and tools.check("lift", 30, 40) is None
    tools.release("left")
    assert tools.check("lift", 10, 20) is None and tools.check("lift", 10, 21) == "TOOL_UNAVAILABLE"
    tools.release("right")
    assert tools.check("lift", 10, 30) is None
    assert tools.reservations() == (("entire", "lift", 10, 30),)


def test_multi_tool_checkout_uses_all_requested_quantities_or_none():
    inventory = {"A": 1, "B": 2, "C": 0}
    tools = ToolCalendar(inventory)
    inventory["B"] = 0
    with pytest.raises(TypeError):
        tools.capacity["A"] = 3
    assert tools.check("C", 0, 40) == "TOOL_UNAVAILABLE"
    assert tools.check("c", 0, 40) == "TOOL_UNKNOWN"
    tools.reserve("prior", "B", -1, 3)
    before = tools.reservations()
    for request, reason in [
        (("A", "B", "B"), "TOOL_UNAVAILABLE"),
        (("A", "missing"), "TOOL_UNKNOWN"),
        (("A", "A"), "TOOL_UNAVAILABLE"),
    ]:
        assert tools.check_all(request, 0, 4) == reason
        with pytest.raises(LedgerError, match=reason):
            tools.reserve("proposed", request, 0, 4)
        assert tools.reservations() == before
        assert tools.check("A", 0, 4) is None
    with pytest.raises(LedgerError, match="ASSIGNMENT_EXISTS"):
        tools.reserve("prior", "A", 8, 9)
    tools.reserve("next", iter(("A", "B", "B")), 3, 7)
    assert (
        tools.reservations().count(("next", "B", 3, 7)) == 2
        and tools.check("B", 3, 4) == "TOOL_UNAVAILABLE"
    )
    tools.release("next")
    tools.release("not-a-tool-user")
    assert tools.reservations() == before and tools.check_all(("B", "B"), 3, 7) is None


def test_inner_rollback_and_outer_commit_are_independent():
    tools = ToolCalendar({"lift": 1})
    tools.reserve("old", "lift", 0, 10)
    with tools.transaction():
        tools.release("old")
        tools.reserve("replacement", "lift", 0, 10)
        with pytest.raises(LedgerError, match="TOOL_UNAVAILABLE"), tools.transaction():
            tools.release("replacement")
            tools.reserve("earlier", "lift", -5, 5)
            tools.reserve("later", "lift", 4, 15)
        assert tools.reservations() == (("replacement", "lift", 0, 10),)
    assert tools.check("lift", -5, 0) is None
    assert tools.check("lift", 9, 10) == "TOOL_UNAVAILABLE"


def test_outer_failure_restores_committed_inner_swap_and_preserves_copy():
    tools = ToolCalendar({"lift": 1, "cart": 2})
    tools.reserve("a", ("cart", "lift"), 10, 20)
    tools.reserve("b", ("cart", "cart"), 20, 30)
    before = tools.reservations()
    with pytest.raises(RuntimeError, match="abort"), tools.transaction():
        tools.release("a")
        with tools.transaction():
            tools.release("b")
            tools.reserve("a", ("cart", "cart"), 20, 30)
            tools.reserve("b", ("cart", "lift"), 10, 20)
        independent = tools.copy()
        assert independent.reservations() == tools.reservations() != before
        raise RuntimeError("abort")
    assert tools.reservations() == before
    independent.release("b")
    assert independent.check("lift", 10, 20) is None
    assert tools.check("lift", 10, 20) == "TOOL_UNAVAILABLE"


@pytest.mark.parametrize("limit", (-1, 2.1, True, "1"))
def test_invalid_capacity_is_never_rounded(limit):
    with pytest.raises(ValueError):
        ToolCalendar({"lift": limit})


@pytest.mark.parametrize(("start", "end"), [(1, 1), (3, 0), (True, 5), (1, 1.5)])
def test_invalid_interval_cannot_modify_checkout(start, end):
    tools = ToolCalendar({"lift": 1})
    assert tools.check("lift", start, end) == "SEGMENTS_INVALID"
    with pytest.raises(LedgerError, match="SEGMENTS_INVALID"):
        tools.reserve("a", "lift", start, end)
    assert not tools.reservations()


def _expected(capacity, reservations, requested, start, end):
    """Brute-force every occupied physical minute, independently of the interval index."""
    for item, count in Counter(requested).items():
        if item not in capacity:
            return "TOOL_UNKNOWN"
        for instant in range(start, end):
            used = sum(tools.count(item) for tools, a, b in reservations.values() if a <= instant < b)
            if used + count > capacity[item]:
                return "TOOL_UNAVAILABLE"
    return None


@pytest.mark.parametrize("seed", (13, 39, 40, 1305))
def test_interval_index_matches_independent_minute_counts_with_rollbacks(seed):
    rng = Random(seed)
    inventory = {"A": 1, "B": 2, "C": 4}
    tools = ToolCalendar(inventory)
    accepted = {}
    for idx in range(500):
        start = rng.randrange(-20, 80)
        end = start + rng.randrange(1, 35)
        requested = tuple(rng.choices(("A", "B", "C", "?"), weights=(4, 5, 8, 1), k=rng.randint(1, 3)))
        if accepted and rng.randrange(4) == 0:
            dropped = rng.choice(tuple(accepted))
            tools.release(dropped)
            del accepted[dropped]
        expected = _expected(inventory, accepted, requested, start, end)
        assert tools.check_all(requested, start, end) == expected
        if expected:
            with pytest.raises(LedgerError, match=expected):
                tools.reserve(str(idx), requested, start, end)
        elif rng.randrange(3) == 0:
            with pytest.raises(RuntimeError), tools.transaction():
                tools.reserve(str(idx), requested, start, end)
                if accepted:
                    tools.release(rng.choice(tuple(accepted)))
                raise RuntimeError
        else:
            tools.reserve(str(idx), requested, start, end)
            accepted[str(idx)] = requested, start, end
        assert tools.reservations() == tuple(
            sorted(
                (ident, tool, a, b) for ident, (supplies, a, b) in accepted.items() for tool in supplies
            )
        )
        for item in inventory:
            assert tools.check(item, start, end) == _expected(inventory, accepted, (item,), start, end)


def test_nonpositive_quantity_cannot_undo_another_checkout():
    tools = ToolCalendar({"cart": 2})
    tools.reserve("original", ("cart", "cart"), 10, 20)
    for n in (0, -1, True, "2"):
        with pytest.raises(LedgerError, match="TOOL_UNAVAILABLE"):
            tools.reserve("bad", {"cart": n}, 10, 20)
    assert tools.check("cart", 10, 20) == "TOOL_UNAVAILABLE"
    tools.release("original")
    tools.reserve("replacement", {"cart": 2}, 10, 20)
    assert tools.check("cart", 10, 20) == "TOOL_UNAVAILABLE"


def test_every_three_checkout_pattern_on_five_minutes():
    periods = [(a, b) for a in range(5) for b in range(a + 1, 6)]
    for periods_in_use in combinations_with_replacement(periods, 3):
        calendar = ToolCalendar({"lift": 3})
        for idx, (start, end) in enumerate(periods_in_use):
            calendar.reserve(str(idx), "lift", start, end)
        occupied = [sum(a <= t < b for a, b in periods_in_use) for t in range(5)]
        for start, end in periods:
            free = 3 - max(occupied[start:end])
            for n in (1, 2, 3):
                expected = None if n <= free else "TOOL_UNAVAILABLE"
                assert calendar.check_all(("lift",) * n, start, end) == expected
        for idx in (1, 2, 0):
            calendar.release(str(idx))
        assert not calendar.reservations()
        assert calendar.check_all(("lift",) * 3, 0, 5) is None
