"""Reconstruct every feasible set, release, inspection and assignment lower bound."""

import json
from datetime import date, timedelta
from fractions import Fraction
from importlib import import_module
from itertools import combinations, pairwise, permutations, product
from pathlib import Path
from random import Random

import pytest

slots = import_module("evidence.30.points_next.slots")
audit = import_module("evidence.30.dated.audit")
DATA = json.loads(Path(__file__).with_name("slots.json").read_bytes())


def test_scope_and_frozen_terms():
    assert DATA == slots.receipt() and DATA["synthetic"]
    lines = DATA["lines"]
    expected = audit._prices(2601027, range(1201, 1251))
    assert [r["line"] for r in lines] == list(expected)
    assert len(lines) == len({r["key"] for r in lines}) == 50
    assert sum(r["estimated"] for r in lines) == 10
    for row in lines:
        code, model, _, estimated, amount = expected[row["line"]]
        assert (row["customer"], row["model"], row["estimated"]) == (code, model, estimated)
        assert Fraction(row["daily_cents"]) == amount > 0
        due = audit._midnight(date.fromisoformat(row["cs744_unload"]) + timedelta(days=3))
        assert due == row["due"] + DATA["cut_utc_minute"]
    now, backup = DATA["capacity"], DATA["next_start"]
    assert now < backup
    for row in lines[:6]:
        backup += row["spm"]
        assert backup == row["backup_finish"]
    assert all(r["spm"] == r["backup_finish"] == 0 for r in lines[6:])
    starts, duration = DATA["qa_starts"], DATA["qa_minutes"]
    intervals = sorted([(t, t + duration) for t in starts] + [tuple(b) for b in DATA["protected_qa"]])
    assert len(starts) == 56 and intervals[0][0] == now
    assert all(right <= next_left for (_, right), (next_left, _) in pairwise(intervals))


def test_independent_repricing_and_optimality_certificates():
    rows, starts, scale = DATA["lines"], DATA["qa_starts"], DATA["units_per_cent"]
    all_sets = set()
    for mask in product((False, True), repeat=6):
        selected = [r for r, bit in zip(rows[:6], mask, strict=True) if bit]
        if sum(r["spm"] for r in selected) <= DATA["capacity"]:
            all_sets.add("".join(r["key"] for r in selected))
    assert len(all_sets) == 40 and all_sets == DATA["alternatives"].keys()
    for done, proof in DATA["alternatives"].items():
        assignment, u, v = proof["slots"], proof["u"], proof["v"]
        assert len(set(assignment)) == len(assignment) == len(u) == len(rows)
        assert all(0 <= j < len(starts) for j in assignment)
        assert len(v) == len(starts) and max(v) <= 0
        total = isolated = Fraction()
        for i, row in enumerate(rows):
            start = starts[assignment[i]]
            release = max(
                row["ready"], DATA["capacity"] if row["key"] in done else row["backup_finish"]
            )
            assert release <= start
            rate = Fraction(row["daily_cents"]) / 1440
            soonest = next(t for t in starts if t >= release)
            isolated += max(0, soonest + DATA["qa_minutes"] + row["tail"] - row["due"]) * rate
            for j, t in enumerate(starts):
                if t >= release:
                    late = max(0, t + DATA["qa_minutes"] + row["tail"] - row["due"])
                    assert u[i] + v[j] <= late * rate * scale
                    if j == assignment[i]:
                        total += late * rate
        assert isolated == Fraction(proof["isolated_cents"]) <= total
        assert total == Fraction(proof["cents"]) == Fraction(sum(u) + sum(v), scale)


def test_fleet_selection_shared_qa_displacement_and_monotonicity():
    case = slots.fleet()
    assert case.plan == frozenset("ABCF") and case.costs[case.plan] == Fraction(176806433609, 3168)
    assert len(set(case.costs.values())) == 21
    assert case.loss("ABC") == 0 < case.loss("CDF") < case.loss("")
    assert case.loss("AF") > case.loss("ACF") + case.loss("ABF")
    for done, cost in case.costs.items():
        assert len(case.finishes[done]) == 50
        assert cost >= case.costs[case.plan]
        assert all(case.costs[done - {job}] >= cost for job in done)
    other = case.finishes[frozenset("CDF")]
    assert (
        sum(other[k] != finish for k, finish in case.finishes[case.plan].items() if k.startswith("L"))
        == 22
    )


def test_match_against_exhaustive_assignment_and_reject_damaged_proof():
    random = Random(20260415)
    for size in range(2, 6):
        for _ in range(8):
            # The diagonal remains feasible. Test sparse, rectangular, tied and zero costs.
            matrix = [
                [
                    random.randrange(8) if r == c or random.randrange(3) else None
                    for c in range(size + 1)
                ]
                for r in range(size)
            ]
            best = min(
                sum(matrix[i][j] for i, j in enumerate(cols))
                for cols in permutations(range(size + 1), size)
                if all(matrix[i][j] is not None for i, j in enumerate(cols))
            )
            total, match, u, v = slots.certify(matrix)
            assert best == total
            with pytest.raises(ValueError, match="NONZERO_DUAL_GAP"):
                slots.verify(matrix, match, [u[0] - 1, *u[1:]], v)
            with pytest.raises(ValueError, match="INVALID_ASSIGNMENT_CERTIFICATE"):
                slots.verify(matrix, [match[1], *match[1:]], u, v)
    with pytest.raises(ValueError, match="INFEASIBLE_QA"):
        slots.certify([[1, None], [0, None]])


def test_ignoring_contention_reverses_some_preferences():
    alternatives = DATA["alternatives"]
    shared = {key: Fraction(row["cents"]) for key, row in alternatives.items()}
    isolated = {key: Fraction(row["isolated_cents"]) for key, row in alternatives.items()}
    deltas = [
        (shared[a] - shared[b]) * (isolated[a] - isolated[b]) for a, b in combinations(alternatives, 2)
    ]
    assert len(deltas) == 780 and deltas.count(0) == 19
    assert sum(v < 0 for v in deltas) == 95
    assert shared["AB"] < shared["ACF"] and isolated["AB"] > isolated["ACF"]
    assert all(
        sum(row["spm"] for row in DATA["lines"] if row["key"] in key) == 60 for key in ("AB", "ACF")
    )
