"""Cross-check the optimized slot probes with exact qualification and booking requests."""

from dataclasses import replace
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.contracts.runs import RequirementBundle
from focus.engine.ledger import transfer_interval
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from tests.unit.test_crew_selection import _change, _choose, _cut, _multirole
from tests.unit.test_eligibility import bundle, holding
from tests.unit.test_ledger import _s1


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _equivalent(cut, cache, **args):
    _, ledger = cut
    before = ledger.all_items(), ledger.bookings(), ledger.active("T1-S1")
    # Neither whole-window intervals nor constant-roster or cap shortcuts
    # feed the direct control. Compare every preference and proposed row.
    direct = _choose(cut, **args)
    optimized = _choose(cut, window=(0, 200), _reuse=cache, **args)
    assert direct == optimized
    assert before == (ledger.all_items(), ledger.bookings(), ledger.active("T1-S1"))
    return optimized


def test_individual_credentials_cannot_be_stitched_and_ranks_remain_exact(policy):
    rows = (
        holding("a", "A", end=200),
        holding("a", "B", end=120),
        holding("b", "A", 0, 100, ident="left"),
        holding("b", "A", 100, 200, ident="right"),
        holding("c", "A", end=200, windows=((88, 115),)),
        holding("c", "B", end=200, revoked=64),
        holding("d", "A", end=200, status="SUSPENDED"),
    )
    cut = _cut(policy, holdings=rows)
    ctx, ledger = cut
    cache = slots._SlotReuse(ctx.eligibility, ledger, ctx._qualified)
    args = {"bundle": bundle("A"), "count": 1}
    expected = {
        (20, 30): ("a", "b", "c"),
        (90, 105): ("a",),
        (110, 135): ("a", "b"),
        (160, 165): ("a", "b", "c"),
    }
    for start, end in (*expected, *reversed(expected)):
        selected, _ = _equivalent(cut, cache, segments=((start, end, False),), **args)
        assert tuple(sorted(p for p, _ in selected.preference)) == expected[start, end]
        assert dict(selected.preference)["a"][1] == (2 if end <= 120 else 1)
    assert cache.qualified(ctx.members, args["bundle"], (0, 200)) is None
    assert cache.applicable("a", "T1", (0, 200)) is None


@pytest.mark.parametrize("limit,code", [(3, "CREW_SEARCH_BOUND"), (4, "ACTIVATION_CAP")])
def test_inadequate_activation_room_preserves_exact_strict_search_limit(policy, limit, code):
    cut = _cut(_change(policy, "crew.search_bound_combinations", limit), cap=2)
    ctx, ledger = cut
    cache = slots._SlotReuse(ctx.eligibility, ledger, ctx._qualified)
    ledger.book("active", ("a",), 1, "S1", "T1-S1", ((0, 20, False),))
    choice, reason = _equivalent(cut, cache, count=3)
    assert not choice and reason.startswith(code)
    assert _equivalent(cut, cache, count=2)[0].crew[0] == "a"
    for args in ({"assignment_id": "active"}, {"tools": ("missing",)}, {"exact_crew": ("c", "d")}):
        assert not _equivalent(cut, cache, count=2, **args)[0]
    # "OTHER" uses no counted work. The cap shortcut must not apply here.
    assert _equivalent(cut, cache, count=3, kind="OTHER")[0]


def test_constant_coverage_only_avoids_identical_queries_and_survives_eviction(policy, monkeypatch):
    monkeypatch.setattr(slots, "_REUSE_LIMIT", 2)
    rows = tuple(
        holding(p, c, end=201)
        for p, codes in zip("abc", ("AB", "ABC", "AC"), strict=True)
        for c in codes
    )
    cut = _cut(policy, holdings=rows)
    ctx, ledger = cut
    cache = slots._SlotReuse(ctx.eligibility, ledger)
    with patch.object(ctx, "qualifies_within", side_effect=AssertionError):
        for request in (bundle("A"), bundle("B"), bundle("C"), bundle("A"), bundle("AB", "C")):
            for count in (1, 2, 3):
                _equivalent(cut, cache, count=count, bundle=request)
            assert 0 < len(cache._qualified) <= 2
            assert 0 < len(cache._applicable) <= 2
    # No reusable proof from one authority or roster can grant an assignment under another.
    other = _cut(policy, holdings=(holding("d", "B", end=201),))
    assert _equivalent(other, cache, bundle=bundle("B"))[0].crew == ("d",)
    assert not _equivalent(cut, cache, bundle=RequirementBundle((), "MECHANIC", 1, "unknown", ()))[0]
    with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
        _choose(cut, _reuse=cache, window=(False, 200))


def test_multiple_roles_exact_crew_and_physical_changes_are_always_probed(policy):
    cut = _multirole(policy)
    ctx, ledger = cut
    cache = slots._SlotReuse(ctx.eligibility, ledger)
    with patch.object(cache, "qualified", side_effect=AssertionError):
        _equivalent(cut, cache, count=3)
        _equivalent(cut, cache, count=3, exact_crew=("a", "b", "c"))
    cut = _cut(policy, cap=3)
    ctx, ledger = cut
    cache = slots._SlotReuse(ctx.eligibility, ledger)
    initial = _equivalent(cut, cache, count=2)
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.add_locked("other_shift", "a", 40, 60, "WORK", 1, "previous", None)
        ledger.book("line-change", ("b",), 2, "S1", "T1-S1", ((2, 49, False),))
        assert _equivalent(cut, cache, count=2)[0].crew == ("c", "d")
        raise RuntimeError
    assert _equivalent(cut, cache, count=2) == initial


def _full_walk(ledger, shift, phase, first, stop):
    """Reference traversal starting at the first recorded duty, without a binary search."""
    window = ledger.windows["P", shift.id]
    left = max(first, window.span[0])
    right = min(stop, window.span[1] - phase.elapsed_minutes + 1)
    for row in ledger.shift_items("P", shift.id):
        if row.kind == "TRAVEL" and not row.locked:
            continue
        bound = row.start
        if not row.locked and shift.regular_cap == shift.open_minutes:
            bound -= phase.elapsed_minutes - 1
            if row.line is not None and shift.in_regular_window(row.start):
                bound -= ledger.travel.minutes(phase.line, True, row.line)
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


def test_arrival_bisection_matches_full_walk_even_at_derived_travel_and_overlapping_locks(policy):
    shift, ledger = _s1(policy)
    s = shift.start
    for i in range(7):
        start = s + 15 + i * 25
        ledger.book(str(i), ("P",), 1 + i % 2, shift.id, "team", ((start, start + 9, False),))
    rng = Random(301718)
    for phase in (
        SimpleNamespace(line=1, elapsed_minutes=10),
        SimpleNamespace(line=2, elapsed_minutes=52),
        SimpleNamespace(line=3, elapsed_minutes=110),
    ):
        for first in range(s - 15, shift.end + 45):
            stop = first + rng.randrange(1, 421)
            actual = tuple(slots._free(ledger, "P", shift, phase, first, stop))
            assert actual == tuple(_full_walk(ledger, shift, phase, first, stop))
        ledger.add_locked("overlap", "P", s + 130, s + 250, "OTHER", None, shift.id, "team")
        ledger.travel = replace(ledger.travel, unknown_origin_minutes=None)
