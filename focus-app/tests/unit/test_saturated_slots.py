"""Saturated pools must give exactly the prior start stream and final probe."""

from dataclasses import replace
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.contracts.runs import RoleDemand
from focus.engine.duty_types import LedgerError, PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer import slots
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_crew_selection import _cut
from tests.unit.test_eligibility import bundle, holding
from tests.unit.test_outgoing_transfer import trial_search
from tests.unit.test_shifts import DAY, FALL, SPRING


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _role(count, *groups):
    return RoleDemand("T1", "MECHANIC", count, replace(bundle(*groups), count=count))


def _starts(cache, ctx, shift, line, duration, roles, first=None, last=None):
    phase = SimpleNamespace(role_demands=roles, line=line, elapsed_minutes=duration)
    first = first if first is not None else shift.start
    last = last if last is not None else shift.cutoff_instant
    args = ctx, cache.ledger, phase, shift, "team", first, last
    direct = tuple(slots._possible(*args))
    assert tuple(slots._possible(*args, cache)) == direct
    return direct


def _packed(policy, exhaustive=False):
    search, phase, bounds = trial_search(
        policy, count=2, duration=30, line=1, exhaustive=exhaustive, starts=()
    )
    shift = search.shifts(1)[0]
    ledger = search.ledger
    crew = ("a", "b", "c")
    ledger.pool_caps = {"team": 3}
    start = shift.regular_windows[0][0]
    ledger.book("head", crew, 1, shift.id, "team", ((start, start + 30, False),))
    ledger.book("after", crew, 2, shift.id, "team", ((start + 75, start + 90, False),))
    tail = [(start + 90, shift.regular_windows[0][1]), *shift.regular_windows[1:]]
    for i, (left, right) in enumerate(tail):
        ledger.book(str(i), crew, 2, shift.id, "team", ((left, right, False),))
    return search, phase, bounds


def test_repeated_change_of_aircraft_keeps_both_exact_edges_and_removable_walk(policy):
    search, _, _ = _packed(policy)
    cache, ctx, shift = search._cache, search.ctx, search.shifts(1)[0]
    start = shift.regular_windows[0][0]
    role = (_role(2),)
    assert slots._gap_limit(cache.ledger, "a", shift) == 30
    with patch.object(cache, "free", wraps=cache.free) as free:
        assert _starts(cache, ctx, shift, 1, 31, role) == ()
        assert free.call_count == 3
        # A different line, release and duration would miss the usual empty cache.
        assert _starts(cache, ctx, shift, 3, 32, role, start + 5) == ()
        assert _starts(cache, ctx, shift, 2, 35, role) == ()
        assert free.call_count == 3
        assert _starts(cache, ctx, shift, 1, 30, role) == (start + 30,)
        assert _starts(cache, ctx, shift, 2, 30, role) == (start + 45,)
        assert free.call_count == 9


def test_indices_follow_removal_uncounted_insert_nested_rollback_cap_and_activation(policy):
    search, _, _ = _packed(policy)
    cache, ctx, shift = search._cache, search.ctx, search.shifts(1)[0]
    ledger = cache.ledger
    start = shift.regular_windows[0][0]

    def blocked():
        for n in (31, 35, 45):
            assert not _starts(cache, ctx, shift, 2, n, (_role(2),))

    blocked()
    ledger.pool_caps = {"team": 4}
    assert _starts(cache, ctx, shift, 1, 60, (_role(1),))[0] == start
    assert not _starts(cache, ctx, shift, 1, 60, (_role(2),))
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.add_locked("carry", "d", start - 20, start, "WORK", 1, "previous", "team")
        assert _starts(cache, ctx, shift, 1, 60, (_role(1),))[0] == start
        assert _starts(cache, ctx, shift, 1, 75, (_role(1),))[0] == start
        blocked()
        raise RuntimeError
    ledger.pool_caps = {"team": 3}
    with pytest.raises(RuntimeError), ledger.transaction():
        ledger.remove("after")
        assert _starts(cache, ctx, shift, 1, 45, (_role(2),)) == (start + 30,)
        with pytest.raises(RuntimeError), ledger.transaction():
            ledger.book(
                "uncounted",
                ("a", "b"),
                2,
                shift.id,
                "team",
                ((start + 75, start + 90, False),),
                "OTHER",
            )
            blocked()
            assert _starts(cache, ctx, shift, 1, 45, (_role(1),)) == (start + 30,)
            raise RuntimeError
        assert _starts(cache, ctx, shift, 1, 45, (_role(2),)) == (start + 30,)
        raise RuntimeError
    blocked()


def test_geometry_identity_not_only_display_id_controls_next_regular_window(policy):
    search, _, _ = _packed(policy)
    cache, ctx, shift = search._cache, search.ctx, search.shifts(1)[0]
    start, end = shift.regular_windows[0]
    # With the next start now in a break, _free cannot reserve an onward walk.
    ranges = ((start, start + 75), (start + 80, end), *shift.regular_windows[1:])
    other = replace(shift, regular_windows=ranges, open_minutes=425, regular_cap=425)
    for geometry in (shift, other, shift):
        for duration in (40, 45):
            actual = _starts(cache, ctx, geometry, 1, duration, (_role(2),))
            assert (start + 30 in actual) == (geometry is other)


@pytest.mark.parametrize("duration", (30, 31, 75))
def test_primed_index_matches_exhaustive_placement_or_final_failure(policy, duration):
    runs = []
    for exhaustive in (True, False):
        search, phase, bounds = _packed(policy, exhaustive)
        phase.elapsed_minutes = duration
        if not exhaustive:
            for n in (37, 43):
                assert not _starts(search._cache, search.ctx, search.shifts(1)[0], 2, n, (_role(1),))
        booking, reason = search.find(phase, bounds, "next")
        ledger = search.ledger
        runs.append((booking, reason, ledger.all_items(), ledger.bookings(), ledger.active("team")))
    assert runs[0] == runs[1]
    assert search.result.attempts == 1
    if duration == 30:
        assert booking.crew == ("a", "b")
    else:
        assert booking is None and reason.startswith("NO_FEASIBLE_PLACEMENT: ")


def test_multi_role_unknown_zero_count_and_uncounted_demand_stay_on_old_paths(policy):
    search, _, _ = _packed(policy)
    cache, ctx, shift = search._cache, search.ctx, search.shifts(1)[0]
    start = shift.regular_windows[0][0]
    role = _role(1)
    unknown = replace(role, bundle=replace(bundle(), census="unknown"))
    with patch.object(cache, "active_with_room", side_effect=AssertionError):
        for roles in ((role, role), (unknown,), (_role(0),)):
            _starts(cache, ctx, shift, 4, 35, roles)
        cache.ledger.counted_kinds = frozenset(("TRAVEL",))
        assert _starts(cache, ctx, shift, 2, 35, (role,))[0] == start


@pytest.mark.parametrize("seed", [2601027, 301871])
def test_start_stream_across_geometry_and_history(policy, seed, monkeypatch):
    rng = Random(seed)
    monkeypatch.setattr(slots, "_REUSE_LIMIT", 5)
    successful = empty = 0
    for i in range(36):
        day, number = ((DAY, 1), (DAY, 2), (FALL, 3), (SPRING, 3))[i % 4]
        ot = rng.choice((0, 60))
        shift = fixture_shift(day, number, ot)
        start = shift.regular_windows[0][0]
        ctx, _ = _cut(
            policy,
            "abcd",
            holdings=(holding("a", "A", start, start + 50), holding("b", "A", start + 30, shift.end)),
        )
        ctx.pool_members = lambda pool, members=ctx.members: members
        windows = {
            (p, shift.id): PersonWindow(
                p, shift.id, "team", shift.regular_windows, shift.ot_windows, shift.regular_cap, ot
            )
            for p in ctx.members
        }
        travel = replace(
            TravelPolicy.from_policy(policy),
            same_aircraft_minutes=rng.choice((0, 0, 8)),
            changed_aircraft_minutes=rng.choice((0, 5, 15, 21)),
        )
        ledger = DutyLedger(windows, travel, {"team": 3}, ("WORK", "TRAVEL"))
        for p in "abc":
            ledger.book(f"{p}-initial", (p,), 1, shift.id, "team", ((start, start + 6, False),))
            for n in range(30):
                a, b = rng.choice(shift.regular_windows + shift.ot_windows)
                t = rng.randrange(a, b)
                end = min(t + rng.randint(5, 55), b)
                try:
                    ledger.book(
                        f"{p}-{n}",
                        (p,),
                        rng.randrange(1, 4),
                        shift.id,
                        "team",
                        ((t, end, t >= shift.end),),
                    )
                except LedgerError:
                    pass
        if i % 3 == 0:
            t = shift.regular_windows[0][1]
            ledger.add_locked("protected", "a", t, t + 4, "OTHER", None, shift.id, "team")
        cache = slots._SlotReuse(ctx.eligibility, ledger)
        for n in range(24):
            first = rng.randint(start, shift.cutoff_instant - 1) if n % 3 == 0 else shift.start
            last = rng.randint(first, shift.cutoff_instant) if n % 5 == 0 else shift.cutoff_instant
            roles = (_role(rng.randint(1, 3)),) if n % 4 else (_role(1, "A"),)
            starts = _starts(
                cache, ctx, shift, rng.randint(1, 4), rng.randint(1, 90), roles, first, last
            )
            successful += bool(starts)
            empty += not starts
        if shift.regular_cap < shift.open_minutes:
            assert not cache._saturated
        else:
            assert 0 < cache._indexed_seats <= 5
    assert successful and empty
