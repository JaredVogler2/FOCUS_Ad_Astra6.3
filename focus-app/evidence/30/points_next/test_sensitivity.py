"""What changes if an independent prerequisite slips by one inspection slot?"""

import json
from fractions import Fraction
from importlib import import_module
from itertools import combinations
from pathlib import Path

import pytest

lab = import_module("evidence.30.points_next.sensitivity")
DATA = json.loads(Path(__file__).with_name("sensitivity.json").read_bytes())


def test_late_readiness_never_rewrites_a_score():
    case = lab.slots.fleet()
    table = lab.build(case)
    assert DATA["synthetic"] and DATA["minutes"] == 20
    assert [row["line"] for row in DATA["lines"]] == list(range(1201, 1251))
    assert DATA["scenarios_requiring_plan_review"] == 0
    assert DATA["scenarios_with_reversals"] == 7
    flips = set()
    count = 0
    for row in DATA["lines"]:
        add = {frozenset(k): Fraction(v) for k, v in row["increase_cents"].items()}
        assert all(v > 0 for v in add.values()) and add.keys() <= case.costs.keys()
        changed = {a: c + add.get(a, 0) for a, c in case.costs.items()}
        assert min(changed.values()) == changed[case.plan] and row["plan_still_best"]
        assert (
            changed[frozenset("ACF")] - changed[frozenset("AB")]
            == Fraction(row["acf_minus_ab_cents"])
            > 0
        )
        if row["line"] == 1208:
            assert changed == lab.reprice(1208)
            with pytest.raises(lab.Withheld, match="ORDER_CHANGED"):
                table.reviewed_points(frozenset("CF"), alternatives=[changed], certified=True)
            assert table.points(case.plan) == table.reviewed_points(
                case.plan, alternatives=[changed], certified=True
            )
        reversed_pairs = {
            (a, b)
            for a, b in combinations(case.costs, 2)
            if (changed[a] - changed[b]) * (case.costs[a] - case.costs[b]) < 0
        }
        assert row["reversals"] == len(reversed_pairs)
        count += len(reversed_pairs)
        flips.update(reversed_pairs)
    assert count == DATA["total_reversals"] == 244
    assert len(flips) == DATA["distinct_pairs_reversed"] == 128
    assert (
        lab.review(case, DATA["lines"])
        == DATA["unchanged_if_all_scenarios_plausible"]
        == [
            "",
            "ABC",
            "ABCF",
            "E",
            "EF",
            "F",
        ]
    )


def test_uncertain_review_never_defaults_to_zero_change():
    case = lab.slots.fleet()
    table = lab.build(case)
    for scenarios, certified in (
        ([], True),
        ([case.costs], False),
        ([{}], True),
        ([dict(case.costs) | {case.plan: None}], True),
    ):
        with pytest.raises(lab.Withheld):
            table.reviewed_points(case.plan, alternatives=scenarios, certified=certified)
