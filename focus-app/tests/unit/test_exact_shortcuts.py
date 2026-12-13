"""D-20. Compare bounded scheduling shortcuts with exact decisions on the same inputs."""

from dataclasses import replace
from itertools import combinations
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.contracts.runs import RoleDemand
from focus.engine.crew_selection import preference_key
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.max.optimizer.slots import Bounds, SlotSearch, _fit, _SlotReuse
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_crew_selection import _choose, _cut
from tests.unit.test_eligibility import bundle, holding
from tests.unit.test_ledger_properties import _ledger
from tests.unit.test_shifts import DAY, FALL, SPRING


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def test_single_calendar_traversal_matches_regular_then_ot():
    rng = Random(3001)
    saw = set()
    for day, number in ((DAY, 1), (DAY, 2), (FALL, 3), (SPRING, 3)):
        for ot in (0, 15, 60):
            shift = fixture_shift(day, number, ot)
            for _ in range(150):
                start = rng.randint(shift.start - 1, shift.end)
                duration = rng.randint(1, shift.regular_cap + 65)
                expected = shift.advance(start, duration)
                if not expected:
                    expected = shift.advance(start, duration, shift.maximum_ot_minutes)
                assert _fit(shift, start, duration) == expected
                saw.add(None if not expected else expected[1][-1][2])
    assert saw == {None, False, True}


def test_shift_coverage_memo_is_exact_with_overlaps_touching_and_gaps(policy):
    rng = Random(3002)
    rows = (
        holding("a", "A", 0, 40, ident="first"),
        holding("a", "A", 40, 61, ident="second"),
        holding("a", "B", 19, 80, windows=((41, 47),)),
        holding("a", "C", 10, 96, revoked=87),
    )
    ctx, ledger = _cut(policy, holdings=rows)
    auth = ctx.eligibility
    cache = _SlotReuse(auth, ledger, ctx._qualified)
    window = (0, 100)
    with patch.object(auth, "bundle_intervals", wraps=auth.bundle_intervals) as calls:
        for request in (bundle(), bundle("A"), bundle("AB", "C"), bundle("A", "C"), bundle("D")):
            cache.intervals("a", request, window)
            for _ in range(250):
                start, end = sorted(rng.sample(range(101), 2))
                expected = auth.check_bundle("a", request, start, end).status == "allowed"
                actual = ctx.qualifies_within("a", request, window, start, end)
                assert actual == expected
        assert calls.call_count == 5
    assert not ctx.qualifies_within("a", bundle("A"), window, 39, 41)
    assert not ctx.qualifies_within("a", bundle("AB"), window, 39, 48)


def test_person_conflict_bisect_matches_linear_utc_scan():
    rng = Random(3003)
    ledger = _ledger(("a",), shifts=(("day", 0, 500), ("night", 300, 750)))
    for n in range(24):
        start = n * 24
        label = "day" if start < 410 else "night"
        ledger.book(str(n), ("a",), 1, label, label, ((start, start + 8, False),))
    for overlap in (False, True):
        if overlap:
            # End ordering differs from start ordering in this overlapping carry-in.
            ledger.add_locked("carry", "a", 344, 510, "WORK", 2, "night", "night")
        timeline = ledger.items("a")
        for _ in range(500):
            start = rng.randrange(300, 490)
            end = start + rng.randint(1, 9)
            expected = any(row.start < end and start < row.end for row in timeline)
            actual = ledger.person_conflict("a", "day", "day", ((start, end, False),))
            assert bool(actual) == expected
            assert ledger._overlaps("a", "day", start, end, other_only=True) == any(
                row.start < end and start < row.end and row.shift_id != "day" for row in timeline
            )


def test_cap_and_singleton_probe_match_exhaustive_booking(policy):
    rng = Random(3004)
    members = "abcdef"
    wins = set()
    for _ in range(160):
        cap = rng.randint(1, len(members))
        ctx, ledger = _cut(policy, members, cap=cap)
        active = set(rng.sample(members, rng.randint(0, cap)))
        for who in sorted(active):
            ledger.book(
                who, (who,), rng.choice([1, 2]), "S1", "T1-S1", ((0, rng.randint(1, 65), False),)
            )
        seats = rng.randint(1, 3)
        order = sorted(members, key=lambda p: preference_key(ctx, ledger, p, "T1", 1, "S1", 50, 70))
        if cap - len(active) < seats:
            order.sort(key=lambda p: p not in active)
        expected = None
        for crew in combinations(order, seats):
            over = len(active.union(crew)) > cap
            assert bool(ledger.cap_problem("T1-S1", crew, "WORK")) == over
            try:
                expected = ledger.plan("next", crew, 1, "S1", "T1-S1", ((50, 70, False),))
            except LedgerError:
                continue
            break
        with patch.object(ledger, "plan", wraps=ledger.plan) as probe:
            actual, _ = _choose((ctx, ledger), count=seats)
        if seats == 1:
            tried = [c.args[1] for c in probe.call_args_list]
            assert len(tried) == len(set(tried))
        assert (actual.booking if actual else None) == expected
        if actual:
            wins.add(len(actual.crew))
            # A selected probe never commits. A later conflict must still prevent commit.
            who = actual.crew[0]
            ledger.book("between", (who,), 1, "S1", "T1-S1", ((50, 70, False),))
            with pytest.raises(LedgerError, match="PERSON_OVERLAP"):
                ledger.commit(actual.booking)
    assert wins == {1, 2, 3}


def test_start_skipping_matches_every_open_minute_and_final_failure(policy):
    rng = Random(3005)
    shift = fixture_shift(DAY, 1)
    first = shift.regular_windows[0][0]
    people = tuple("abcd")
    pool = "pool"
    windows = {
        (p, shift.id): PersonWindow(
            p,
            shift.id,
            pool,
            shift.regular_windows,
            shift.ot_windows,
            shift.regular_cap,
            shift.maximum_ot_minutes,
        )
        for p in people
    }
    outcomes = set()
    for _ in range(70):
        cap = rng.randint(1, 3)
        count = rng.randint(1, 3)
        rows = tuple(
            holding(p, "A", first + rng.randint(0, 30), first + rng.randint(45, 150)) for p in people
        )
        ctx, _ = _cut(policy, people, holdings=rows)
        demand = RoleDemand("T1", "MECHANIC", count, replace(bundle("A"), count=count))
        phase = SimpleNamespace(
            id="phase",
            line=2,
            kind="WORK",
            role_demands=(demand,),
            elapsed_minutes=rng.randint(8, 45),
            retained_crew_from=None,
        )
        ctx.phases[phase.id] = phase
        ctx.pool_for = lambda team, sid: SimpleNamespace(id=pool)
        ctx.pool_members = lambda requested: frozenset(people)
        bounds = Bounds(first, first + rng.randint(15, 55), None, first + rng.randint(54, 134))
        locks = [(p, rng.randint(1, 70)) for p in rng.sample(people, rng.randint(0, cap))]
        observed = []
        for exhaustive in (True, False):
            ledger = DutyLedger(
                windows, TravelPolicy.from_policy(policy), {pool: cap}, ("WORK", "TRAVEL")
            )
            for person, duration in locks:
                ledger.book(person, (person,), 1, shift.id, pool, ((first, first + duration, False),))
            result = DecodeResult(ledger)
            search = SlotSearch(ctx, result, exhaustive)
            search._shifts[phase.line] = (shift,)
            choice, reason = search.find(phase, bounds, "next")
            observed.append((choice, reason, ledger.all_items()))
        assert observed[0] == observed[1]
        outcomes.add(reason.split(":")[1].strip() if ":" in reason else reason)
    assert "" in outcomes and "CREW_UNQUALIFIED" in outcomes and "ACTIVATION_CAP" in outcomes
