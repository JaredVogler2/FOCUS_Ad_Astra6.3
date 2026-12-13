"""R17.9. Slot reuse must preserve exhaustive placement, exact duty and failure reasons."""

from dataclasses import replace
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.eligibility import NotPlaceable
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.max.optimizer.slots import Bounds, SlotSearch, _SlotReuse
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_decoder import _check, _decode, _task, small
from tests.unit.test_eligibility import authority, bundle, holding
from tests.unit.test_engine_context import S1, _phase, snapshot
from tests.unit.test_ledger import _s1
from tests.unit.test_shifts import DAY, FALL, SPRING

__all__ = ["small", "snapshot"]


def state(decoded):
    return (
        decoded.placements,
        decoded.deferred,
        decoded.satisfied,
        decoded.milestones,
        decoded.waits,
        decoded.ledger.all_items(),
        decoded.ledger.bookings(),
        decoded.ledger.tools.reservations(),
        decoded.commitment_results,
        decoded.kept,
        decoded.rehomed,
        decoded.hints_deferred,
        decoded.paths_used,
    )


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST", "SCENARIO"])
def test_fleet_decisions_match_without_reuse_and_with_frequent_evictions(snapshot, purpose):
    cases = []
    for limit in (0, 1, slots._REUSE_LIMIT):
        with patch.object(slots, "_REUSE_LIMIT", limit):
            ctx = EngineContext.from_snapshot(snapshot, purpose)
            decoded = _decode(ctx)
            check = _check(ctx, decoded)
            assert check.valid and not check.required_skips and not check.violations
            cases.append((state(decoded), decoded.attempts, check.check_counts))
    assert cases[0] == cases[1] == cases[2]


def test_exact_placement_repair_and_defense_match_exhaustive_dispatch(small):
    ctx = EngineContext.from_snapshot(small)
    a, b = _phase(ctx, 1301, "A1"), _phase(ctx, 1302, "B1")
    first = ctx.shifts[S1].regular_windows[0][0]
    crew = _decode(ctx).placements[a.id].crew
    defended = _task(a, first, crew)
    same_slot = replace(_task(b, first, crew), day_offset=3)
    later = replace(same_slot, start=first + 110)
    for hints, kept, rehomed in (
        (same_slot, 0, 1),
        (later, 1, 0),
        (replace(later, crew=("absent",)), 0, 1),
    ):
        params = {"defended": {a.id: defended}, "hints": {b.id: hints}}
        exhaustive = _decode(ctx, exhaustive=True, **params)
        with patch.object(slots, "_REUSE_LIMIT", 0):
            without = _decode(ctx, **params)
        accelerated = _decode(ctx, **params)
        assert state(exhaustive) == state(without) == state(accelerated)
        assert without.attempts == accelerated.attempts
        assert accelerated.commitment_results[0].outcome == "KEPT"
        assert (accelerated.kept, accelerated.rehomed) == (kept, rehomed)
        if kept:
            assert accelerated.placements[b.id].start == later.start


def test_grouped_intervals_preserve_validity_gaps_and_revocation_across_cuts():
    current = authority(
        holding("P", "A", windows=((40, 60),)),
        holding("P", "B", 40, 55),
        holding("P", "C", revoked=75),
    )
    role = bundle(("A", "B"), ("C",))
    cache = _SlotReuse(current, None)
    with patch.object(current, "bundle_intervals", wraps=current.bundle_intervals) as query:
        assert cache.intervals("P", role, (0, 100)) == ((0, 40), (40, 55), (60, 75))
        assert cache.intervals("P", replace(role, count=2), (0, 100)) == ((0, 40), (40, 55), (60, 75))
        assert query.call_count == 1
        assert cache.intervals("P", role, (70, 90)) == ((70, 75),)
        assert cache.intervals("Q", role, (0, 100)) == ()
        assert cache.intervals("Q", role, (0, 100)) == ()
        assert cache.intervals("P", bundle(("A",), ("B",)), (0, 100)) == ()
        assert cache.intervals("P", bundle(), (0, 100)) == ((0, 100),)
        assert query.call_count == 5
        with pytest.raises(NotPlaceable, match="REQUIREMENTS_UNKNOWN"):
            cache.intervals("P", replace(bundle(), census="unknown"), (0, 100))
    changed = authority(holding("P", "A"), holding("P", "C", revoked=10))
    assert _SlotReuse(changed, None).intervals("P", role, (0, 100)) == ((0, 10),)


def test_free_ranges_track_transfer_lock_remove_and_nested_rollback():
    shift, ledger = _s1(load_policy_set(load_settings({})).planning)
    s = shift.start
    cache = _SlotReuse(None, ledger)

    def ranges(line=1, elapsed=30):
        phase = SimpleNamespace(line=line, elapsed_minutes=elapsed)
        args = "P", shift, phase, s + 15, s + 301
        answer = cache.free(*args)
        assert answer == tuple(slots._free(ledger, *args))
        assert cache.free(*args) is answer
        return answer

    empty = ranges()
    ledger.book("prior", ("P",), 2, shift.id, "team", ((s + 15, s + 175, False),))
    prior = ranges()
    assert prior[0][0] == s + 215  # 15 min transfer must wait for the protected break.
    assert ranges(2)[0][0] == s + 175

    with pytest.raises(RuntimeError, match="outer"), ledger.transaction():
        ledger.book("next", ("P",), 1, shift.id, "team", ((s + 270, s + 290, False),))
        later = ranges()
        assert later != prior and later != ranges(elapsed=60)
        with pytest.raises(RuntimeError, match="inner"), ledger.transaction():
            ledger.remove("prior")
            assert ranges() != later
            raise RuntimeError("inner")
        assert ranges() == later
        raise RuntimeError("outer")
    assert ranges() == prior
    ledger.remove("prior")
    assert ranges() == empty
    ledger.add_locked("carry", "P", s + 15, s + 55, "TRAVEL", 2, shift.id, "team")
    assert ranges()[0][0] == s + 70


def test_same_shift_cache_never_approves_cross_shift_overlap_or_extra_activation(small):
    ctx = EngineContext.from_snapshot(small)
    p = _phase(ctx, 1301, "A1")
    choice = _decode(ctx).placements[p.id]
    shift = ctx.shifts[S1]
    first = shift.regular_windows[0][0]
    bounds = Bounds(first, first, None, None)
    assignment = digest_id("ASG", (small.id, p.id, 1))
    result = DecodeResult(ctx.new_ledger())
    ledger = result.ledger
    search = SlotSearch(ctx, result, False)
    search._shifts[p.line] = (shift,)

    def place():
        return search.find(p, bounds, assignment)

    initial, _ = place()
    assert initial.crew == choice.crew
    ledger.remove(assignment)
    # The physical lock is in a different shift and leaves our cached tuple unchanged.
    ledger.add_locked("carry", choice.crew[0], first - 10, first + 30, "TOOL", 1302, "previous", None)
    after, _ = place()
    assert after.segments[0][0] == first + 30
    ledger.remove(assignment)
    (other,) = ctx.pool_members(choice.pool_id).difference(choice.crew)
    ledger.book("other", (other,), 1301, S1, choice.pool_id, ((first + 75, first + 90, False),))
    assert len(ledger.active(choice.pool_id)) == ledger.pool_caps[choice.pool_id]
    fast = place()
    assert fast[0] is None
    oracle = SlotSearch(ctx, result, True)
    oracle._shifts[p.line] = (shift,)
    assert oracle.find(p, bounds, assignment) == fast
    ledger.remove("other")
    assert place()[0].segments[0][0] == first + 30


def test_last_fit_reuse_matches_every_minute_on_dst_breaks_overtime_and_finish_bounds():
    rng = Random(17013)
    cache = _SlotReuse(None, None)
    for day, number in ((DAY, 1), (FALL, 3), (SPRING, 3)):
        for ot in (0, 60):
            shift = fixture_shift(day, number, ot)
            for _ in range(20):
                first = rng.randint(shift.start, shift.cutoff_instant)
                last = rng.randint(first, shift.cutoff_instant)
                phase = SimpleNamespace(elapsed_minutes=rng.choice((10, 45, 120, 350)))
                floor = rng.choice((first - 10, first + 50, shift.end + 1))
                latest = rng.choice((None, shift.end - 10, shift.end + 45))
                bounds = Bounds(first, floor, last, latest)
                expected = None
                for minute in range(first, last + 1):
                    result = slots._fit(shift, minute, phase.elapsed_minutes)
                    if result and result[0] >= floor and (latest is None or result[0] <= latest):
                        expected = result[1]
                for _ in range(2):
                    assert cache.last_fit(shift, first, last, phase, bounds) == expected


def test_three_bounded_tables_include_negative_fit_results(monkeypatch):
    monkeypatch.setattr(slots, "_REUSE_LIMIT", 2)
    shift, ledger = _s1(load_policy_set(load_settings({})).planning)
    cache = _SlotReuse(authority(), ledger)
    phase = SimpleNamespace(elapsed_minutes=800, line=1)
    with patch.object(slots, "_last_fit", wraps=slots._last_fit) as probe:
        for index in range(10):
            s = shift.start + 15 + index
            for _ in range(2):
                assert cache.last_fit(shift, s, s + 2, phase, Bounds(s, s, None, None)) is None
                assert cache.free("P", shift, phase, s, s + 3) == ()
                assert cache.intervals("P", bundle(("A",)), (s, s + 3)) == ()
            assert all(1 <= len(table) <= 2 for table in (cache._fits, cache._ranges, cache._intervals))
        assert probe.call_count == 10


def test_last_fit_retains_hard_floors_deadlines_and_exact_window_geometry():
    cache = _SlotReuse(None, None)
    shift = fixture_shift(DAY, 1)
    start = shift.cutoff_instant
    phase = SimpleNamespace(elapsed_minutes=45)
    end, segments = shift.advance(start, phase.elapsed_minutes, 60)
    assert segments[-1][2]
    bounds = Bounds(start, start, start, end)
    cases = (
        (shift, bounds, segments),
        (shift, replace(bounds, end=end + 1), None),
        (shift, replace(bounds, latest=end - 1), None),
        (fixture_shift(DAY, 1, ot_minutes=0), bounds, None),
        (shift, replace(bounds, end=end), segments),
        (shift, bounds, segments),
    )
    for candidate, limits, expected in cases:
        assert cache.last_fit(candidate, start, start, phase, limits) == expected
