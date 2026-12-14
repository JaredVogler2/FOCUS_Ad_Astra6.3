"""Compare horizon coverage and bounded native inputs against per-start evidence."""

from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.eligibility import NotPlaceable
from focus.engine.max.optimizer import slots, sweep_trial
from focus.native import PROTOCOL
from focus.policy import load_policy_set
from tests.unit.test_crew_selection import _choose, _cut
from tests.unit.test_eligibility import authority, bundle, holding
from tests.unit.test_outgoing_transfer import trial_search


def _calendar():
    return {
        "early": SimpleNamespace(start=0, end=95, ot_windows=((95, 105),)),
        "late": SimpleNamespace(start=100, end=180, ot_windows=((180, 200),)),
    }


def test_horizon_clips_one_piece_with_no_stitching():
    auth = authority(
        holding("p", "A", end=200),
        holding("p", "B", end=200, windows=((58, 65),)),
        holding("p", "C", start=200, end=None),
        holding("p", "D", end=100, ident="first"),
        holding("p", "D", 100, 200, ident="second"),
        holding("p", "E", end=200, revoked=198),
    )
    cache = slots._SlotReuse(auth, None, shifts=_calendar())
    assert cache._horizon == (0, 200)
    with patch.object(auth, "bundle_intervals", wraps=auth.bundle_intervals) as read:
        for window in ((0, 100), (100, 200), (88, 150), (180, 200)):
            assert cache.intervals("p", bundle("A"), window) == (window,)
            assert not cache.intervals("p", bundle("C"), window)
        assert cache.intervals("p", bundle("E"), (185, 198)) == ((185, 198),)
        assert cache.intervals("p", bundle("E"), (185, 200)) == ((185, 198),)
        assert not cache.intervals("p", bundle("E"), (198, 200))
        assert read.call_count == 3
    # Requests beyond the final OT minute cannot reuse absence during this cut.
    assert cache.intervals("p", bundle("C"), (200, 201)) == ((200, 201),)
    with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
        cache.intervals("p", bundle("A"), (False, 100))
    with pytest.raises(NotPlaceable):
        cache.intervals("p", SimpleNamespace(census="unknown", groups=()), (0, 100))
    for req in (bundle("B"), bundle("D"), bundle("E"), bundle("BD", "E"), bundle("BA", "D")):
        for start in (0, 57, 60, 65, 99, 100, 176, 197):
            for end in (start + 1, start + 3, 200):
                pieces = cache.intervals("p", req, (start, end))
                assert pieces == auth.bundle_intervals("p", req, (start, end))
                ok = auth.check_bundle("p", req, start, end).status == "allowed"
                assert (pieces == ((start, end),)) == ok


@pytest.mark.parametrize("limit", (1, 16384))
def test_alternatives_expiry_and_rank_match_per_booking_evidence(limit, monkeypatch):
    rng = Random(2601027)
    monkeypatch.setattr(slots, "_REUSE_LIMIT", limit)
    policy = load_policy_set(load_settings({})).planning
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
    cache = slots._SlotReuse(ctx.eligibility, ledger, ctx._qualified, _calendar())
    for _ in range(180):
        window = rng.choice(((0, 105), (100, 200), (0, 200), (180, 200)))
        start = rng.randrange(*window)
        end = rng.randint(start + 1, window[1])
        request = {
            "bundle": rng.choice((bundle("A"), bundle(), bundle("AB"), bundle("A", "B"))),
            "count": rng.randint(1, 3),
            "segments": ((start, end, False),),
        }
        assert _choose(cut, **request) == _choose(cut, window=window, _reuse=cache, **request)
        assert len(cache._coverage) <= limit and len(cache._applicable) <= limit


class MinuteSweep:
    """Compute seat availability independently on the shortened wire input."""

    PROTOCOL = PROTOCOL

    def candidate_starts(self, bounds, regular, members):
        first, last, duration, count, room = bounds
        self.seats = len(members)
        possible = False
        spans = []
        for minute in range(first, last + 1):
            seats = [
                active
                for active, ranges, certificates in members
                if any(a <= minute < b for a, b in ranges)
                and any(a <= minute and minute + duration <= b for a, b in certificates)
            ]
            if len(seats) < count or sum(seats) + room < count:
                continue
            possible = True
            if any(a <= minute < b for a, b in regular):
                if spans and spans[-1][1] == minute:
                    spans[-1] = spans[-1][0], minute + 1
                else:
                    spans.append((minute, minute + 1))
        return possible, spans


@pytest.mark.parametrize("count", (1, 2, 3))
def test_native_prefix_never_decides_crew_or_overlooks_activation(count):
    policy = load_policy_set(load_settings({})).planning
    kernel = MinuteSweep()
    outcomes = []
    for exhaustive in (True, False):
        search, phase, bounds = trial_search(
            policy, count=count, duration=25, line=1, exhaustive=exhaustive, people="abcdef", starts=()
        )
        ctx = search.ctx
        ctx.snapshot = SimpleNamespace(namespace="FIXTURE")
        shift = search.shifts(1)[0]
        order = tuple(ctx.members)
        # The first people visited are available but lower ranked.
        ctx._reserve = {(p, shift.id): 1 for p in order[:count]}
        with sweep_trial.enabled(kernel):
            booking, reason = search.find(phase, bounds, "next")
        assert booking and not reason and set(booking.crew).isdisjoint(order[:count])
        outcomes.append((booking, search.ledger.all_items()))
    assert outcomes[0] == outcomes[1]
    assert kernel.seats == count

    # Enough unactivated people are free, but only the final active person
    # can fill the last seat. The sweep must still read that person's gaps.
    start = shift.regular_windows[0][0]
    search.ledger.remove("next")
    search.ledger.pool_caps = {"team": count}
    search.ledger.book("prior", (order[-1],), 1, shift.id, "team", ((start, start + 20, False),))
    args = (ctx, search.ledger, phase, shift, "team", start, start + 40)
    reference = tuple(slots._possible(*args))
    with sweep_trial.enabled(kernel) as trial:
        assert tuple(slots._possible(*args, search._cache)) == reference
    assert reference[0] == start + 20
    assert kernel.seats == (1 if count == 1 else len(order))
    assert not trial.receipt()["fallbacks"]


def test_overlapping_alternatives_match_direct_shift_queries():
    rng = Random(2601028)
    for _ in range(24):
        rows = []
        for code in "ABC":
            for ident in range(2):
                start = rng.randrange(-24, 160)
                end = rng.randrange(start + 1, 250)
                gap = rng.randrange(start, end)
                rows.append(
                    holding(
                        "p",
                        code,
                        start,
                        end,
                        ident=f"{code}{ident}",
                        windows=((gap, gap + 7),) if rng.randrange(3) == 0 else (),
                    )
                )
        auth = authority(*rows)
        cache = slots._SlotReuse(auth, None, shifts=_calendar())
        for _ in range(80):
            req = rng.choice((bundle("A"), bundle("AB"), bundle("AB", "BC"), bundle("A", "B", "C")))
            window = tuple(sorted(rng.sample(range(201), 2)))
            assert cache.intervals("p", req, window) == auth.bundle_intervals("p", req, window)
