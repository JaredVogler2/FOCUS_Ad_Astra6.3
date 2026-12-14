"""Differential checks for overlapping per-team eligibility masks."""

from random import Random

import pytest

from focus.engine.frontier import ReadyReserve, _Coverage
from tests.unit.test_ready_reserve_scale import _Counted, _fixture, _scan


def test_shift_counts_carries_and_borrows_match_scalar_reference():
    rng = Random(381551)
    width = 361
    # Shift 0 passes through every power of two up to 256. Other shifts
    # include arbitrary holes across machine words, and the last is closed.
    masks = [(rng.getrandbits(width - 1) | 1) for _ in range(320)]
    remove = masks.copy()
    rng.shuffle(remove)
    coverage = _Coverage()
    scalar = [0] * width
    for delta, events in ((1, masks), (-1, remove)):
        for mask in events:
            old = coverage.covered
            for i in range(width):
                scalar[i] += delta * (mask >> i & 1)
            expected = sum(1 << i for i, n in enumerate(scalar) if n)
            assert coverage.change(mask, delta) == old ^ expected
            assert coverage.covered == expected
            assert len(coverage.planes) <= len(masks).bit_length()
            for i in rng.sample(range(width), 10):
                represented = sum((plane >> i & 1) << j for j, plane in enumerate(coverage.planes))
                assert represented == scalar[i]
    assert not coverage.covered and not any(coverage.planes)
    with pytest.raises(AssertionError, match="READY_MASK_UNDERFLOW"):
        coverage.change(1, -1)


def test_only_first_and_last_coverage_adjusts_rank():
    ctx = _fixture(400, stagger=True)
    reserve = _Counted(ctx)
    # Find a pool covered by overlapping masks for a single approved bundle.
    keys = {}
    for ident, (team, ordinal, mask) in reserve._roles.items():
        for shift, bit in reserve._bits.items():
            if bit & mask:
                keys.setdefault((team, ordinal, shift), {}).setdefault(mask, ident)
    (team, _, shift), ids = max(keys.items(), key=lambda pair: len(pair[1]))
    assert len(ids) > 3
    key = team, shift
    missing = object()
    assert reserve.get(key, missing) is missing
    assert reserve.get(("unknown", shift), missing) is missing
    with pytest.raises(KeyError):
        _ = reserve[key]
    for ident in ids.values():
        reserve.update_ready((ident, ident), ())
        assert reserve.get(key) == reserve[key] == 1
        assert reserve.adjustments == 1
    for ident in reversed(tuple(ids.values())):
        reserve.update_ready((), (ident, ident))
        assert reserve.get(key, 0) == bool(reserve._ready)
    assert reserve.adjustments == 2
    assert not reserve._multiplicity


def test_staggered_removal_and_lazy_pool_queries_match_full_scan():
    rng = Random(382017)
    ctx = _fixture(600, stagger=True, revoked=True)
    reserve = ReadyReserve(ctx)
    ids = list(ctx.phases)
    active = set()
    for index in range(100):
        if index == 50:
            reserve.reset()
            active.clear()
        added = rng.choices(ids, k=rng.randint(1, 18))
        removed = rng.choices(ids, k=rng.randint(1, 24))
        active.difference_update(removed)
        active.update(added)
        reserve.update_ready(added, removed)
        for pool in rng.sample(tuple(ctx.pools.values()), 3):
            assert reserve._current(pool.id) == _scan(ctx, active, pool)
    reserve.update_ready((), ids)
    assert not reserve and not reserve._multiplicity
