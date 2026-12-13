"""Every clipped start range must match a fresh walk of the physical shift."""

from dataclasses import replace
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer import slots
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_ledger import _s1
from tests.unit.test_shifts import DAY, FALL, SPRING


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def test_absent_lines_share_a_walk_but_known_locations_and_durations_stay_distinct(policy):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    for n, line in enumerate((1, 2, 1)):
        a = t + n * 70
        ledger.book(str(n), ("P",), line, shift.id, "team", ((a, a + 10, False),))
    cache = slots._SlotReuse(None, ledger)
    direct = slots._free

    def check(line, first, stop, minutes=10):
        args = "P", shift, SimpleNamespace(line=line, elapsed_minutes=minutes), first, stop
        got = cache.free(*args)
        assert got == tuple(direct(ledger, *args))
        assert cache.free(*args) is got
        return got

    with patch.object(slots, "_free", wraps=direct) as walk:
        for line in range(3, 51):
            check(line, t + line, t + line + 140)
        assert walk.call_count == 1
        assert check(3, t, t + 150) != check(1, t, t + 150)
        assert check(3, t, t + 150) != check(2, t, t + 150)
        check(4, t, t + 150, 11)
        assert walk.call_count == 4


def test_geometry_tracks_window_travel_and_rollback(policy):
    shift, ledger = _s1(policy)
    key = "P", shift.id
    t = shift.regular_windows[0][0]
    ledger.book("base", ("P",), 1, shift.id, "team", ((t, t + 35, False),))
    phase = SimpleNamespace(line=2, elapsed_minutes=20)
    cache = slots._SlotReuse(None, ledger)

    def check(geometry=shift):
        args = "P", geometry, phase, t, t + 145
        got = cache.free(*args)
        assert got == tuple(slots._free(ledger, *args))
        return got

    assert check() == ((t + 50, t + 145),)
    ledger.travel = replace(ledger.travel, changed_aircraft_minutes=25)
    assert check() == ((t + 60, t + 145),)
    ledger.windows = {key: replace(ledger.windows[key], regular=((t, t + 100),), ot=())}
    assert check() == ((t + 60, t + 81),)
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.book("nested", ("P",), 2, shift.id, "team", ((t + 65, t + 85, False),))
        assert not check()
        ledger.remove("base")
        assert check()
        raise RuntimeError
    assert check() == ((t + 60, t + 81),)


def test_custom_travel_policy_cannot_assume_all_other_lines_cost_the_same(policy):
    class PerLine(TravelPolicy):
        def minutes(self, origin_line, origin_known, target_line):
            return target_line

    shift, ledger = _s1(policy)
    ledger.travel = PerLine(0, 15, None, "MUSTER_AT_FIRST_ASSIGNMENT", False)
    t = shift.regular_windows[0][0]
    ledger.book("base", ("P",), 1, shift.id, "team", ((t, t + 35, False),))
    cache = slots._SlotReuse(None, ledger)
    for line in (4, 5, 4, 11):
        phase = SimpleNamespace(line=line, elapsed_minutes=20)
        assert cache.free("P", shift, phase, t, t + 80) == ((t + 35 + line, t + 80),)


@pytest.mark.parametrize("limit", [3, 16384])
def test_exact_clips_across_breaks_dst_overlaps_and_locks(policy, limit, monkeypatch):
    rng = Random(26788)
    monkeypatch.setattr(slots, "_REUSE_LIMIT", limit)
    for i in range(32):
        day, number = ((DAY, 1), (DAY, 2), (SPRING, 3), (FALL, 3))[i % 4]
        ot = rng.choice((0, 60))
        shift = fixture_shift(day, number, ot)
        window = PersonWindow(
            "P", shift.id, "team", shift.regular_windows, shift.ot_windows, shift.regular_cap, ot
        )
        travel = replace(
            TravelPolicy.from_policy(policy),
            same_aircraft_minutes=rng.choice((0, 3)),
            changed_aircraft_minutes=rng.choice((0, 7, 15, 30)),
            unknown_origin_minutes=rng.choice((None, 0, 15)),
        )
        ledger = DutyLedger({("P", shift.id): window}, travel, {"team": 1}, ("WORK", "TRAVEL"))
        cache = slots._SlotReuse(None, ledger)
        for n in range(16):
            a, b = rng.choice(window.regular + window.ot)
            start = rng.randrange(a, b)
            end = min(start + rng.randrange(1, 35), b)
            try:
                ledger.book(
                    str(n),
                    ("P",),
                    rng.randrange(1, 5),
                    shift.id,
                    "team",
                    ((start, end, a >= shift.end),),
                )
            except LedgerError:
                pass
        for n in range(120):
            if n in (40, 80):
                a = shift.regular_windows[0][1]
                ledger.add_locked(f"lock{n}", "P", a - n, a + 7, "OTHER", None, shift.id, "team")
            first = rng.randint(shift.start, shift.cutoff_instant)
            stop = rng.randint(first + 1, shift.cutoff_instant + 1)
            phase = SimpleNamespace(line=rng.randint(1, 50), elapsed_minutes=rng.choice((1, 10, 52)))
            args = "P", shift, phase, first, stop
            assert cache.free(*args) == tuple(slots._free(ledger, *args))
            assert len(cache._ranges) <= limit and len(cache._geometry) <= limit
