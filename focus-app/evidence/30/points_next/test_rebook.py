"""Check a frozen-calendar repair against enumeration and unsupported input."""

import json
from importlib import import_module
from itertools import permutations
from pathlib import Path
from random import Random

import pytest

trial = import_module("evidence.30.points_next.rebook")
slots = trial.slots


def test_same_price_as_145_fresh_assignments_and_independent_archive():
    result = json.loads(json.dumps(trial.report()))
    expected = json.loads((Path(__file__).parent / "rebook.json").read_text())
    for item in (expected, result):
        assert all(t > 0 for t in item.pop("median_ns").values())
    assert result == expected
    assert result["checks"] == 145 and result["tight_bounds"] == 10
    assert result["counts"] == {"bound_reversals": 352, "unequal": 10083}


def test_arbitrary_reservations_and_nonuniform_delays():
    rng = Random(413)
    for _ in range(200):
        n = rng.randint(1, 5)
        m = n + rng.randint(0, 2)

        def row(i, m=m):
            return [rng.randrange(1000) if j == i or rng.randrange(4) else None for j in range(m)]

        initial = [row(i) for i in range(n)]
        changed = [r if rng.randrange(2) else row(i) for i, r in enumerate(initial)]
        price, bound, assigned = trial.repair(initial, slots.certify(initial), changed)
        brute = min(
            sum(changed[i][j] for i, j in enumerate(cols))
            for cols in permutations(range(m), n)
            if all(changed[i][j] is not None for i, j in enumerate(cols))
        )
        assert len(set(assigned)) == n
        assert bound <= price == brute


def test_refuse_unpriced_or_incompatible_context():
    base = [[1, 3, 8], [4, 2, 9]]
    proof = slots.certify(base)
    for fault in ([[0, None, None], [1, None, None]], [[None] * 3, base[1]], [base[0]]):
        with pytest.raises(ValueError):
            trial.repair(base, proof, fault)
    with pytest.raises(ValueError, match="STALE_BASE"):
        trial.repair(base, (5, *proof[1:]), base)
    for row in ((20, 39, 0, 0, 0, 0), (20, 40, 30, 60, 0, 0), (20,), (False, 0, 0, 0, 0, 0)):
        with pytest.raises(ValueError, match="INVALID_CHECKPOINT"):
            trial.calendar(slots.inputs(), 11, row)
