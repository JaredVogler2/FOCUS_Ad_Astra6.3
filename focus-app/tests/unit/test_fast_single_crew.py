"""Booking-only selection must agree with exhaustive individual crew probes."""

from dataclasses import replace
from random import Random
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine.duty_types import LedgerError
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer.slots import _SlotReuse
from focus.policy import PolicyError, load_policy_set
from tests.unit.test_crew_selection import (
    _POOL,
    _SHIFT,
    _WINDOW,
    _book,
    _change,
    _choose,
    _cut,
    _multirole,
)
from tests.unit.test_eligibility import bundle, holding


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _request(cut):
    ctx, ledger = cut
    return {"window": _WINDOW, "_reuse": _SlotReuse(ctx.eligibility, ledger, ctx._qualified)}


def _compare(cut, **request):
    ledger = cut[1]
    before = ledger.all_items(), ledger.bookings(), ledger.active(_POOL)
    actual, reason = _choose(cut, _booking_only=True, **request)
    normal = _choose(cut, **request)
    with patch.object(ledger, "fits_without_transfer", return_value=False):
        expected, status = _choose(cut, **request)
    assert normal == (expected, status)
    assert reason == status
    if expected:
        assert expected.preference
        assert actual in (expected, replace(expected, preference=()))
    else:
        assert actual is None
    assert (ledger.all_items(), ledger.bookings(), ledger.active(_POOL)) == before
    return actual, reason


@pytest.mark.parametrize("count", (1, 2, 4))
def test_only_selected_crew_needs_transfer_derivation(policy, count):
    people = tuple(f"m{i:02}" for i in range(30))
    cut = _cut(policy, people, cap=20)
    ctx, ledger = cut
    for p in people[10:]:
        _book(ledger, p, 20, line=2)
    # Inactive people sort before all active people by raw preference.
    ctx._reserve["m10", _SHIFT] = 2
    request = dict(**_request(cut), count=count)
    with patch.object(ledger, "plan", wraps=ledger.plan) as plan:
        selected, reason = _choose(cut, **request, _booking_only=True)
        assert reason == "SELECTED" and selected.crew == people[11 : 11 + count]
        assert [call.args[1] for call in plan.call_args_list] == [selected.crew]
        assert not selected.preference
        for rows in selected.booking.new_shift_items.values():
            assert tuple(row.kind for row in rows) == ("WORK", "TRAVEL", "WORK")
    with patch.object(ledger, "plan", wraps=ledger.plan) as plan:
        normal, _ = _choose(cut, **request)
        assert normal == replace(selected, preference=normal.preference)
        assert normal.considered == normal.qualified == len(normal.preference) == 30
        assert plan.call_count == 20 + (count > 1)
    # A successful trial remains an uncommitted proposal.
    ledger.book("later", selected.crew, 1, _SHIFT, _POOL, ((50, 51, False),))
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.commit(selected.booking)


@pytest.mark.parametrize(("cap", "expected"), ((3, ("d", "c", "a")), (5, ("a", "b", "e"))))
def test_partial_activation_uses_same_rank_and_one_combination(policy, cap, expected):
    cut = _cut(_change(policy, "crew.search_bound_combinations", 1), "abcde", cap=cap)
    ctx, ledger = cut
    for p in "cd":
        _book(ledger, p, 10)
    ctx._reserve = {("c", _SHIFT): 2, ("d", _SHIFT): 1}
    choice, _ = _compare(cut, count=3, **_request(cut))
    assert choice.crew == expected and not choice.preference


def test_failed_first_walk_rechecks_free_people_before_charging_bound(policy):
    cut = _cut(_change(policy, "crew.search_bound_combinations", 1), cap=2)
    ctx, ledger = cut
    _book(ledger, "a", 45, line=2)
    _book(ledger, "b", 35, line=2)
    ctx._reserve["b", _SHIFT] = 1
    request = _request(cut)
    selected, _ = _compare(cut, **request)
    assert selected.crew == ("b",)
    assert tuple(p for p, _ in selected.preference) == ("b", "c", "d")
    # Within a savepoint the first choice changes, then reverts on rollback.
    with pytest.raises(RuntimeError, match="rollback"), ledger.transaction():
        ledger.remove("before-a")
        assert _compare(cut, **request)[0].crew == ("a",)
        raise RuntimeError("rollback")
    assert _compare(cut, **request)[0] == selected


@pytest.mark.parametrize(
    ("limit", "count", "expected"),
    ((0, 1, "CREW_SEARCH_BOUND"), (1, 2, "CREW_SEARCH_BOUND"), (6, 2, "ACTIVATION_CAP")),
)
def test_search_bound_and_infeasible_activation_are_distinct(policy, limit, count, expected):
    cut = _cut(_change(policy, "crew.search_bound_combinations", limit), cap=1)
    _book(cut[1], "d", 20, line=2)
    choice, reason = _compare(cut, **_request(cut), count=count)
    assert choice is None and reason.startswith(expected)


def test_malformed_budget_does_not_mask_an_unavailable_crew(policy):
    cut = _cut(_change(policy, "crew.search_bound_combinations", False), "ab", cap=2)
    for p in "ab":
        _book(cut[1], p, 45, line=2)
    request = _request(cut)
    assert _compare(cut, **request)[1] == "CREW_UNAVAILABLE: 0 of 1 free"
    for flag in (True, False):
        with pytest.raises(PolicyError, match="POLICY_TYPE_MISMATCH"):
            _choose(cut, _booking_only=flag, **request, line=2)


def test_fallback_keeps_global_errors_exact_commitments_and_role_matching(policy):
    cut = _cut(policy, cap=1)
    _book(cut[1], "a", 25)
    for changes, error in (
        ({"assignment_id": "before-a"}, "ASSIGNMENT_EXISTS"),
        ({"tools": ("missing",)}, "TOOL_UNKNOWN"),
        ({"kind": "TRAVEL"}, "DUTY_KIND_INVALID"),
        ({"line": None}, "DUTY_TARGET_UNKNOWN"),
        ({"segments": ((60, 50, False),)}, "SEGMENTS_INVALID"),
        ({"exact_crew": ("b",)}, "ACTIVATION_CAP"),
    ):
        choice, reason = _compare(cut, **_request(cut), **changes)
        assert choice is None and reason.startswith(error)
    exact, code = _compare(cut, **_request(cut), exact_crew=("a",))
    assert code == "EXACT_CREW" and exact.preference
    multi = _multirole(policy)
    choice, _ = _compare(multi, **_request(multi), count=3)
    assert choice.crew == ("b", "c", "a") and choice.preference
    # Incompatible coverage and non-counted work bypass the shortcut.
    assert _compare(cut, **_request(multi))[0].preference
    ledger = cut[1]
    uncounted = cut[0], DutyLedger(ledger.windows, ledger.travel, ledger.pool_caps, ("TRAVEL",))
    assert _compare(uncounted, **_request(uncounted))[0].preference


def test_seeded_ranked_selection_matches_full_probe_and_error_text(policy):
    rng = Random(30071)
    people = "abcdefg"
    outcomes = set()
    for _ in range(200):
        cap = rng.randint(0, len(people))
        ctx, base = _cut(
            _change(policy, "crew.search_bound_combinations", rng.choice((1, 5, 100))),
            people,
            cap=cap,
            holdings=tuple(holding(p, "A", end=rng.choice((65, 130, 200))) for p in people),
        )
        ctx._reserve = {(p, _SHIFT): rng.randrange(3) for p in people}
        windows = {
            (p, _SHIFT): replace(
                base.windows[p, _SHIFT],
                regular=((0, 90), (110, 160)),
                ot=((160, 180),),
                regular_cap=rng.randrange(65, 140),
                ot_cap=rng.randrange(8, 21),
            )
            for p in people
        }
        ledger = DutyLedger(windows, base.travel, base.pool_caps, base.counted_kinds)
        for p in rng.sample(people, rng.randint(0, cap)):
            _book(ledger, p, rng.choice((10, 35, 44, 61)), line=rng.choice((1, 2)))
        if rng.randrange(3) == 0:
            ledger.add_locked("other", "a", 40, 50, "OTHER", 1, "previous", None)
        if rng.randrange(3) == 0:
            ledger.add_locked("later", "b", 115, 117, "WORK", 2, _SHIFT, _POOL)
        if rng.randrange(3) == 0:
            ledger.travel = replace(ledger.travel, same_aircraft_minutes=2)
        cut = ctx, ledger
        _, reason = _compare(
            cut,
            **_request(cut),
            count=rng.randint(1, 3),
            bundle=rng.choice((bundle("A"), bundle())),
            segments=rng.choice(
                (
                    ((50, 70, False),),
                    ((50, 65, True),),
                    ((70, 90, False), (110, 150, False)),
                    ((144, 160, False), (160, 173, True)),
                )
            ),
        )
        outcomes.add(reason.partition(":")[0])
    assert {
        "SELECTED",
        "CREW_UNAVAILABLE",
        "CREW_UNQUALIFIED",
        "ACTIVATION_CAP",
        "CREW_SEARCH_BOUND",
    } <= outcomes
