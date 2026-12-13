"""Compare pruned departures to every regular start and the physical booking authority."""

from dataclasses import replace
from random import Random
from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.contracts.runs import RoleDemand
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_crew_selection import _cut
from tests.unit.test_eligibility import bundle
from tests.unit.test_ledger import _s1
from tests.unit.test_shifts import DAY, FALL, SPRING


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _starts(ledger, shift, phase):
    first = shift.regular_windows[0][0]
    return {
        start
        for left, right in slots._free(ledger, "P", shift, phase, first, shift.cutoff_instant + 1)
        for start in range(left, right)
        if shift.valid_start(start)
    }


def test_exact_departure_boundary_survives_and_derivable_walk_can_move(policy):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    ledger.book("first", ("P",), 1, shift.id, "team", ((t, t + 10, False),))
    ledger.book("last", ("P",), 2, shift.id, "team", ((t + 80, t + 100, False),))
    assert [(d.start, d.end) for d in ledger.items("P") if d.kind == "TRAVEL"] == [(t + 10, t + 25)]
    phase = SimpleNamespace(line=1, elapsed_minutes=18)
    starts = _starts(ledger, shift, phase)
    assert t + 10 in starts and t + 47 in starts and t + 48 not in starts
    assert t + 62 in _starts(ledger, shift, SimpleNamespace(line=2, elapsed_minutes=18))
    # The old trip can be moved. A later departure cannot reach the last job.
    with pytest.raises(LedgerError, match="TRAVEL_INFEASIBLE"):
        ledger.plan("late", ("P",), 1, shift.id, "team", ((t + 48, t + 66, False),))
    ledger.book("exact", ("P",), 1, shift.id, "team", ((t + 47, t + 65, False),))
    assert [(d.start, d.end) for d in ledger.items("P") if d.kind == "TRAVEL"] == [(t + 65, t + 80)]


def test_no_walk_to_locks_or_unlocated_duty(policy):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    phase = SimpleNamespace(line=1, elapsed_minutes=10)
    ledger.book("unlocated", ("P",), None, shift.id, "team", ((t + 20, t + 22, False),), "OTHER")
    ledger.add_locked("lock", "P", t + 70, t + 75, "WORK", 2, shift.id, "team")
    for start in (t + 10, t + 60):
        assert start in _starts(ledger, shift, phase)
        ledger.plan("ok", ("P",), 1, shift.id, "team", ((start, start + 10, False),))


def test_cached_bound_changes_with_geometry_and_rollback(policy):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    phase = SimpleNamespace(line=2, elapsed_minutes=15)
    cache = slots._SlotReuse(None, ledger)

    def probe(geometry):
        return cache.free("P", geometry, phase, t, t + 16)

    open_range = probe(shift)
    assert open_range == ((t, t + 16),)
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.book("next", ("P",), 1, shift.id, "team", ((t + 29, t + 30, False),))
        assert not probe(shift)
        # Same display ID and same rows, distinct break geometry.
        ranges = ((t, t + 20), (t + 30, shift.regular_windows[0][1]), *shift.regular_windows[1:])
        other = replace(shift, regular_windows=ranges, open_minutes=420, regular_cap=420)
        assert probe(other) == ((t, t + 15),)
        assert not probe(shift)
        raise RuntimeError
    assert probe(shift) == open_range


@pytest.mark.parametrize("seed", [2601027, 301871])
def test_every_feasible_minute_survives_shift_breaks_dst_and_mixed_lines(policy, seed):
    rng = Random(seed)
    successes = pruned = 0
    for i in range(30):
        day, number = rng.choice(((DAY, 1), (DAY, 2), (FALL, 3), (SPRING, 3)))
        ot = rng.choice((0, 60))
        shift = fixture_shift(day, number, ot)
        first = shift.regular_windows[0][0]
        window = PersonWindow(
            "P", shift.id, "team", shift.regular_windows, shift.ot_windows, shift.regular_cap, ot
        )
        travel = replace(
            TravelPolicy.from_policy(policy),
            same_aircraft_minutes=rng.choice((0, 0, 5)),
            changed_aircraft_minutes=rng.choice((0, 7, 15, 23)),
        )
        ledger = DutyLedger({("P", shift.id): window}, travel, {"team": 1}, ("WORK", "TRAVEL"))
        for n in range(12):
            left, right = rng.choice(shift.regular_windows)
            start = rng.randrange(left, right)
            try:
                ledger.book(
                    str(n),
                    ("P",),
                    rng.randrange(1, 4),
                    shift.id,
                    "team",
                    ((start, min(start + rng.randint(1, 24), right), False),),
                )
            except LedgerError:
                pass
        if i % 2:
            start = first + rng.randint(0, 100)
            ledger.add_locked("cross", "P", start, start + 20, "WORK", 2, "preceding", None)
        if i % 3 == 0:
            start = shift.regular_windows[0][1]
            ledger.add_locked("break", "P", start, start + 3, "OTHER", None, shift.id, "team")
        phase = SimpleNamespace(
            line=rng.randrange(1, 4), elapsed_minutes=rng.choice((5, 10, 15, 25, 52, 100))
        )
        starts = _starts(ledger, shift, phase)
        for minute in range(first, shift.cutoff_instant + 1):
            fit = shift.advance(minute, phase.elapsed_minutes, ot)
            if not fit:
                continue
            try:
                ledger.plan("proposal", ("P",), phase.line, shift.id, "team", fit[1])
            except LedgerError:
                pruned += minute not in starts
            else:
                assert minute in starts, (i, minute, phase, ledger.all_items())
                successes += 1
    assert successes and pruned


def trial_search(
    policy,
    *,
    count,
    duration,
    line,
    exhaustive,
    people="abcd",
    starts=(55, 108, 162, 238, 286, 367, 419, 470),
):
    """Minimal full-shift case for comparing actual crew probes and all duty rows."""
    shift = fixture_shift(DAY, 1, 0)
    s = shift.start
    ctx, _ = _cut(policy, people)
    demand = RoleDemand("T1", "MECHANIC", count, replace(bundle(), count=count))
    phase = SimpleNamespace(
        id="phase",
        line=line,
        kind="WORK",
        role_demands=(demand,),
        elapsed_minutes=duration,
        retained_crew_from=None,
    )
    ctx.phases[phase.id] = phase
    ctx.pool_for = lambda team, sid: SimpleNamespace(id="team")
    ctx.pool_members = lambda pool: ctx.members
    windows = {
        (p, shift.id): PersonWindow(
            p, shift.id, "team", shift.regular_windows, (), shift.regular_cap, 0
        )
        for p in people
    }
    ledger = DutyLedger(
        windows, TravelPolicy.from_policy(policy), {"team": len(people)}, ("WORK", "TRAVEL")
    )
    for i, offset in enumerate(starts):
        ledger.book(str(i), tuple(people), 1, shift.id, "team", ((s + offset, s + offset + 10, False),))
    result = DecodeResult(ledger)
    search = slots.SlotSearch(ctx, result, exhaustive)
    search._shifts[phase.line] = (shift,)
    bounds = slots.Bounds(s, s, None, None)
    return search, phase, bounds


@pytest.mark.parametrize("duration", [10, 20, 25, 30, 35, 52])
def test_exact_start_crew_travel_and_last_skipped_reason(policy, duration):
    observed = []
    attempts = []
    for exhaustive in (True, False):
        search, phase, bounds = trial_search(
            policy, count=2, duration=duration, line=2, exhaustive=exhaustive
        )
        booking, reason = search.find(phase, bounds, "next")
        observed.append((booking, reason, search.ledger.all_items(), search.ledger.bookings()))
        attempts.append(search.result.attempts)
    assert observed[0] == observed[1]
    if duration == 30:
        assert booking is None and reason == "NO_FEASIBLE_PLACEMENT: CREW_UNAVAILABLE: 0 of 2 free"
        assert attempts[1] == 1 < attempts[0]
    elif duration == 25:
        assert booking and booking.crew == ("a", "b")
        assert booking.segments[0][0] == bounds.start + 15
