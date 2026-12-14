"""Check the last possible start before a transfer across breaks without using the filter."""

from dataclasses import replace
from random import Random
from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer import slots
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_ledger import _s1
from tests.unit.test_outgoing_transfer import trial_search
from tests.unit.test_shifts import DAY, FALL, SPRING


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _minutes(ledger, shift, duration, target, stop):
    phase = SimpleNamespace(line=target, elapsed_minutes=duration)
    spans = slots._free(ledger, "P", shift, phase, shift.start, stop)
    return {t for a, b in spans for t in range(a, b) if shift.valid_start(t)}


def _exhaustive(ledger, shift, duration, target, stop):
    accepted = set()
    for t in range(shift.start, stop):
        if not shift.valid_start(t):
            continue
        fit = shift.advance(t, duration, shift.maximum_ot_minutes)
        if fit is None:
            continue
        try:
            ledger.plan("probe", ("P",), target, shift.id, "team", fit[1])
        except LedgerError:
            continue
        accepted.add(t)
    return accepted


@pytest.mark.parametrize(
    ("next_start", "target", "last"),
    [
        (210, 2, 155),  # Last 10 work minutes, then a 15-minute walk before the break.
        (215, 2, 170),  # Walk exactly fits after the break.
        (220, 2, 175),  # Split job straddles the break before a full walk.
        (205, 1, 175),  # Same line needs no walk.
        (335, 2, 275),  # A later protected lunch also forces the walk earlier.
    ],
)
def test_tight_last_minute_inclusive_before_next_assignment(policy, next_start, target, last):
    shift, ledger = _s1(policy)
    start = shift.start
    stop = start + next_start
    ledger.book("later", ("P",), 1, shift.id, "team", ((stop, stop + 5, False),))
    survivors = _minutes(ledger, shift, 10, target, stop)
    assert max(survivors) == start + last
    assert survivors == _exhaustive(ledger, shift, 10, target, stop)


def test_person_window_gap_and_rollback_change_the_last_walk(policy):
    shift, ledger = _s1(policy)
    key = "P", shift.id
    start = shift.start
    regular = shift.regular_windows
    cache = slots._SlotReuse(None, ledger)
    phase = SimpleNamespace(line=2, elapsed_minutes=30)
    stop = start + 225

    def first_gap():
        return cache.free("P", shift, phase, shift.start, stop)

    original = first_gap()
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.book("later", ("P",), 1, shift.id, "team", ((stop, stop + 5, False),))
        assert first_gap() == ((start + 15, start + 161),)
        shorter = (regular[0], (start + 215, regular[1][1]), *regular[2:])
        ledger.windows = {key: replace(ledger.windows[key], regular=shorter)}
        # Only ten minutes before the next booking are available after the break.
        assert first_gap() == ((start + 15, start + 136),)
        assert _minutes(ledger, shift, 30, 2, stop) == _exhaustive(ledger, shift, 30, 2, stop)
        raise RuntimeError
    assert first_gap() == original


@pytest.mark.parametrize(("day", "number"), [(DAY, 1), (DAY, 2), (SPRING, 3), (FALL, 3)])
def test_all_valid_starts_survive_breaks_ot_and_partial_caps(policy, day, number):
    rng = Random(2601027)
    checked = 0
    for _ in range(12):
        shift = fixture_shift(day, number, 60)
        left, right = rng.choice(shift.regular_windows[1:])
        deadline = rng.randrange(left, min(left + 40, right))
        duration = rng.choice((5, 20, 75, 130, 190, 245))
        target = rng.choice((1, 2))
        cost = rng.choice((0, 5, 15, 30))
        travel = replace(TravelPolicy.from_policy(policy), changed_aircraft_minutes=cost)
        windows = shift.regular_windows
        window = PersonWindow("P", shift.id, "team", windows, shift.ot_windows, shift.regular_cap, 60)
        ledger = DutyLedger({("P", shift.id): window}, travel, {"team": 1}, ("WORK", "TRAVEL"))
        ledger.book("later", ("P",), 1, shift.id, "team", ((deadline, deadline + 1, False),))
        exact = _exhaustive(ledger, shift, duration, target, deadline)
        assert exact <= _minutes(ledger, shift, duration, target, deadline)
        checked += len(exact)
    assert checked


def test_intrashift_lock_in_break_and_reduced_budget_use_original_bound(policy):
    shift, ledger = _s1(policy)
    s = shift.start
    ledger.add_locked("break", "P", s + 185, s + 190, "WORK", 1, shift.id, "team")
    exact = _exhaustive(ledger, shift, 20, 1, s + 185)
    assert s + 170 in exact <= _minutes(ledger, shift, 20, 1, s + 185)
    # Regular budget can expire before a later regular duty. Preserve the chance
    # to finish in OT even when there are too few regular minutes before it.
    shift, ledger = _s1(policy)
    reduced = replace(shift, regular_cap=10, cutoff_coord=10, cutoff_instant=s + 25)
    ledger.book("later", ("P",), 1, shift.id, "team", ((s + 205, s + 215, False),))
    assert (
        s + 15
        in _exhaustive(ledger, reduced, 60, 1, s + 205)
        <= _minutes(ledger, reduced, 60, 1, s + 205)
    )


@pytest.mark.parametrize("count", [1, 2, 3])
def test_required_last_failure_and_first_later_success_match_exhaustive(policy, count):
    for stop in (210, 250):
        outcomes = []
        attempts = []
        for exhaustive in (True, False):
            search, phase, bounds = trial_search(
                policy, count=count, duration=10, line=2, exhaustive=exhaustive, starts=(210,)
            )
            shift = search.shifts(phase.line)[0]
            bounds = replace(bounds, start=shift.start + 156)
            result = search.find(phase, bounds, "probe", before=shift.start + stop)
            outcomes.append((result, search.ledger.all_items(), search.ledger.bookings()))
            attempts.append(search.result.attempts)
        assert outcomes[0] == outcomes[1]
        assert attempts[0] > attempts[1] == 1
        booking, reason = outcomes[1][0]
        if stop == 210:
            assert booking is None and "CREW_UNAVAILABLE" in reason
        else:
            assert booking.segments[0][0] == shift.start + 235 and not reason
