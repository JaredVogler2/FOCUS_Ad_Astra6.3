"""Compare bounded counts of distinct people with the uncached event sweep."""

from random import Random
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from tests.unit.test_eligibility import authority, holding
from tests.unit.test_outgoing_transfer import trial_search
from tests.unit.test_saturated_slots import _role, _starts


@pytest.fixture
def team():
    policy = load_policy_set(load_settings({})).planning
    search, _, _ = trial_search(
        policy, count=1, duration=15, line=1, exhaustive=False, people="abcdef", starts=()
    )
    return search._cache, search.ctx, search.shifts(1)[0]


@pytest.mark.parametrize("count", [1, 2, 3])
def test_full_coverage_stops_at_required_number_of_people(team, count):
    cache, ctx, shift = team
    first = shift.regular_windows[0][0]
    with patch.object(cache, "free", wraps=cache.free) as free:
        assert _starts(cache, ctx, shift, 1, 15, (_role(count),), first, first + 30)[0] == first
        assert free.call_count == count


def test_alternative_certificates_do_not_fill_multiple_seats(team):
    cache, ctx, shift = team
    start = shift.regular_windows[0][0]
    cache.eligibility = ctx.eligibility = authority(
        holding("a", "A", shift.start, None),
        holding("a", "B", shift.start, None),
        holding("b", "B", shift.start, None),
        holding("c", "C", start, start + 30),
    )
    assert not _starts(cache, ctx, shift, 1, 15, (_role(3, "AB"),))
    assert _starts(cache, ctx, shift, 1, 15, (_role(2, "AB"),))
    # Adding an expiring alternative must keep the exact qualification endpoint.
    assert _starts(cache, ctx, shift, 1, 15, (_role(3, "ABC"),)) == tuple(range(start, start + 16))
    # Only one of the two qualified people is active in this saturated pool.
    cache.ledger.pool_caps = {"team": 2}
    cache.ledger.book("first", ("a", "c"), 1, shift.id, "team", ((start, start + 15, False),))
    assert not _starts(cache, ctx, shift, 1, 15, (_role(2, "AB"),))


def test_only_breaks_do_not_poison_empty_cache(team):
    cache, ctx, shift = team
    first = shift.regular_windows[0][1]
    last = shift.regular_windows[1][0] - 1
    assert last >= first
    assert not _starts(cache, ctx, shift, 1, 1, (_role(1),), first, last)
    assert not cache._empty


def test_partial_activation_and_wide_bounds_keep_the_event_sweep(team):
    cache, ctx, shift = team
    first = shift.regular_windows[0][0]
    cache.ledger.pool_caps = {"team": 3}
    with patch.object(slots, "_seat_mask", side_effect=AssertionError):
        assert _starts(cache, ctx, shift, 1, 15, (_role(1),), first, first + 4096)
        assert _starts(cache, ctx, shift, 1, 15, (_role(1), _role(2)))
        cache.ledger.book("first", ("a", "b"), 1, shift.id, "team", ((first, first + 15, False),))
        # Four inactive people are idle, but only one activation remains.
        assert _starts(cache, ctx, shift, 1, 15, (_role(2),))[0] == first + 15
        cache.ledger.pool_caps = {"team": 6}
        assert _starts(cache, ctx, shift, 1, 15, (_role(4),))[0] == first


def test_fragmented_masks_across_breaks_and_releases(team):
    cache, ctx, shift = team
    rng = Random(240626)
    width = shift.cutoff_instant - shift.start + 1
    for _ in range(120):
        first = shift.start + rng.randrange(width)
        last = rng.randint(first, shift.cutoff_instant)
        bits = rng.getrandbits(last - first + 1)
        expected = [t for t in slots._minutes(shift, first, last) if (bits >> (t - first)) & 1]
        assert list(slots._masked_minutes(shift, first, bits)) == expected

    for i, person in enumerate("abcdef"):
        for j, (a, b) in enumerate(shift.regular_windows):
            t = rng.randint(a, b - 15)
            cache.ledger.book(f"{i}-{j}", (person,), 1, shift.id, "team", ((t, t + 15, False),))
        for _ in range(30):
            first = shift.start + rng.randrange(width)
            last = rng.randint(first, shift.cutoff_instant)
            _starts(
                cache,
                ctx,
                shift,
                rng.randint(1, 2),
                rng.randint(1, 90),
                (_role(rng.randint(1, 3)),),
                first,
                last,
            )
