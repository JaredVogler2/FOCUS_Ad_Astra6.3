"""The short work filter must agree with full, individually booked, read-only probes."""

from dataclasses import replace
from random import Random
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine.duty_types import LedgerError
from focus.engine.ledger import DutyLedger
from focus.policy import load_policy_set
from tests.unit.test_crew_selection import _choose, _cut, _multirole
from tests.unit.test_eligibility import bundle, holding


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _compare(cut, **changes):
    ledger = cut[1]
    initial = ledger.all_items(), ledger.bookings(), ledger.active("T1-S1")
    actual = _choose(cut, **changes)
    with patch.object(ledger, "fits_without_transfer", return_value=False):
        expected = _choose(cut, **changes)
    assert actual == expected
    assert (ledger.all_items(), ledger.bookings(), ledger.active("T1-S1")) == initial
    return actual


@pytest.mark.parametrize("seats", [1, 2, 3])
def test_evaluates_only_the_selected_full_crew_but_rechecks_at_commit(policy, seats):
    cut = _multirole(policy) if seats == 3 else _cut(policy)
    ledger = cut[1]
    ledger.book("prior", tuple("abc"), 1, "S1", "T1-S1", ((10, 28, False),))
    with patch.object(ledger, "plan", wraps=ledger.plan) as plan:
        selected, reason = _choose(cut, count=seats)
        assert reason == "SELECTED" and selected.booking.crew == selected.crew
        assert [call.args[1] for call in plan.call_args_list] == [selected.crew]
    assert _compare(cut, count=seats) == (selected, reason)
    ledger.book("conflict", (selected.crew[0],), 1, "S1", "T1-S1", ((50, 51, False),))
    with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
        ledger.commit(selected.booking)


def test_global_failures_must_precede_activation_or_absent_free_heads(policy):
    cut = _cut(policy, cap=1)
    ledger = cut[1]
    ledger.book("held", ("a",), 1, "S1", "T1-S1", ((25, 38, False),))
    for params, expected in (
        ({"assignment_id": "held"}, "ASSIGNMENT_EXISTS"),
        ({"tools": ("unknown",)}, "TOOL_UNKNOWN"),
        ({"tools": ""}, "TOOL_UNKNOWN"),
        ({"line": None}, "DUTY_TARGET_UNKNOWN"),
        ({"kind": "TRAVEL"}, "DUTY_KIND_INVALID"),
        ({}, "ACTIVATION_CAP"),
    ):
        choice, reason = _compare(cut, count=2, **params)
        assert not choice and reason.startswith(expected)


def test_seeded_probes_preserve_preferences_and_precise_failures(policy):
    rng = Random(30041)
    people = "abcdef"
    outcomes = set()
    for _ in range(160):
        cap = rng.randint(1, 6)
        cut = _cut(
            policy,
            people,
            cap=cap,
            holdings=tuple(holding(p, "A", end=rng.choice((55, 85, 195))) for p in people),
        )
        ledger = cut[1]
        windows = {
            k: replace(
                w,
                regular=((0, 90), (110, 160)),
                ot=((160, 180),),
                regular_cap=rng.randint(65, 140),
                ot_cap=rng.randint(0, 20),
            )
            for k, w in ledger.windows.items()
        }
        ledger = DutyLedger(windows, ledger.travel, ledger.pool_caps, ledger.counted_kinds)
        for person in rng.sample(people, rng.randint(0, cap)):
            ledger.book(
                person,
                (person,),
                rng.choice((1, 2)),
                "S1",
                "T1-S1",
                ((5, rng.choice((20, 48, 64)), False),),
            )
        if rng.randrange(2):
            ledger.add_locked("prior", "b", 100, 105, "OTHER", None, "S1", "T1-S1")
        if rng.randrange(3) == 0:
            ledger.add_locked("cross", "c", 45, 55, "OTHER", 1, "previous", None)
        if rng.randrange(4) == 0:
            ledger.travel = replace(ledger.travel, same_aircraft_minutes=2)
        spans = rng.choice(
            (
                ((50, 70, False),),
                ((50, 65, True),),  # an inaccurate OT flag still goes through the authority
                ((70, 90, False), (110, 150, False)),
                ((80, 110, False),),
                ((144, 160, False), (160, 173, True)),
                ((155, 175, False),),
            )
        )
        _, reason = _compare(
            (cut[0], ledger),
            count=rng.randint(1, 3),
            bundle=rng.choice((bundle("A"), bundle())),
            segments=spans,
        )
        outcomes.add(reason.partition(":")[0])
    assert {"SELECTED", "CREW_UNAVAILABLE", "CREW_UNQUALIFIED", "ACTIVATION_CAP"} <= outcomes
