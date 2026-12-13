"""Necessary-condition misses can outlive a probe, never a change to the relevant duty."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.contracts.runs import RoleDemand
from focus.engine.duty_types import PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_crew_selection import _cut
from tests.unit.test_eligibility import bundle, holding
from tests.unit.test_shifts import DAY


@pytest.fixture
def cut():
    policy = load_policy_set(load_settings({})).planning
    shift = fixture_shift(DAY, 1)
    start = shift.regular_windows[0][0]
    ctx, _ = _cut(policy, "ab", holdings=(holding("a", "A", start, start + 40),))
    role = RoleDemand("T1", "MECHANIC", 1, bundle("A"))
    phase = SimpleNamespace(
        id="phase",
        line=1,
        kind="WORK",
        role_demands=(role,),
        elapsed_minutes=12,
        retained_crew_from=None,
    )
    ctx.phases[phase.id] = phase
    ctx.pool_for = lambda team, s: SimpleNamespace(id="team")
    ctx.pool_members = lambda pid: ctx.members
    windows = {
        (person, shift.id): PersonWindow(
            person, shift.id, "team", shift.regular_windows, (), shift.regular_cap, 0
        )
        for person in ctx.members
    }
    ledger = DutyLedger(windows, TravelPolicy.from_policy(policy), {"team": 1}, ("WORK", "TRAVEL"))
    cache = slots._SlotReuse(ctx.eligibility, ledger, ctx._qualified)

    def starts(*, demand=role, duration=12, line=1, first=0, last=30):
        p = SimpleNamespace(role_demands=(demand,), line=line, elapsed_minutes=duration)
        args = ctx, ledger, p, shift, "team", start + first, start + last
        expected = list(slots._possible(*args))
        actual = list(slots._possible(*args, cache))
        assert actual == expected
        return actual

    return ctx, phase, ledger, shift, start, cache, starts


def test_miss_avoids_resweep_but_never_masks_distinct_demand(cut, monkeypatch):
    _, phase, _, _, start, cache, starts = cut
    monkeypatch.setattr(slots, "_REUSE_LIMIT", 3)
    with patch.object(cache, "free", wraps=cache.free) as free:
        assert starts(first=29) == []
        assert free.call_count == 1
        assert starts(first=29) == []
        assert free.call_count == 1
        assert starts(first=29, duration=11) == [start + 29]
        assert starts(first=28) == [start + 28]
        other = replace(phase.role_demands[0], bundle=bundle())
        assert starts(first=29, demand=other) == [start + 29, start + 30]
    for n in range(12):
        assert starts(line=n + 1, first=29) == []
        assert 0 < len(cache._empty) <= 3


def test_failed_seat_is_reopened_on_removal_and_rollback_of_uncounted_work(cut):
    _, _, ledger, shift, start, _, starts = cut
    expected = starts()
    assert expected
    task = ("busy", ("a",), 2, shift.id, "team", ((start, start + 50, False),), "OTHER")
    ledger.book(*task)
    assert starts() == [] and ledger.active("team") == frozenset()
    ledger.remove("busy")
    assert starts() == expected
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.book(*task)
        assert starts() == []
        with pytest.raises(RuntimeError), ledger.transaction():
            ledger.remove("busy")
            assert starts() == expected
            raise RuntimeError
        assert starts() == []
        raise RuntimeError
    assert starts() == expected


def test_cross_shift_activation_rollback_and_cap_changes(cut):
    _, _, ledger, _, start, _, starts = cut
    expected = starts()
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.add_locked("prev", "b", start - 20, start, "WORK", 1, "previous", "team")
        assert starts() == [] and ledger.active("team") == {"b"}
        ledger.pool_caps = {"team": 2}
        assert starts() == expected
        ledger.pool_caps = {"team": 1}
        assert starts() == []
        raise RuntimeError
    assert starts() == expected


def test_miss_still_replays_final_skipped_attempt_and_observes_new_cap(cut):
    ctx, phase, ledger, shift, start, _, _ = cut
    bounds = slots.Bounds(start, start, None, None)
    ledger.book("other", ("b",), 1, shift.id, "team", ((start + 60, start + 70, False),))
    result = DecodeResult(ledger)
    search = slots.SlotSearch(ctx, result, False)
    search._shifts[phase.line] = (shift,)
    exhaustive = slots.SlotSearch(ctx, result, True)
    exhaustive._shifts = search._shifts
    expected = exhaustive.find(phase, bounds, "next", before=start + 16)
    assert expected == (None, "NO_FEASIBLE_PLACEMENT: ACTIVATION_CAP: team")
    for _ in range(2):
        before = result.attempts
        assert search.find(phase, bounds, "next", before=start + 16) == expected
        assert result.attempts == before + 1
    ledger.remove("other")
    assert search.find(phase, bounds, "next")[0].crew == ("a",)
