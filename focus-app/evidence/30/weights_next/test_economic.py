"""Replay five weighting policies against identical priced alternatives."""

import json
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from importlib import import_module
from pathlib import Path

import pytest

study = import_module("evidence.30.weights_next.economic")
data = json.loads(Path(__file__).with_name("economic.json").read_bytes())


def test_economic_replay_and_control():
    assert study.report() == data
    assert data["synthetic"] and not data["adopted"] and data["reference_matched"]
    assert data["control"] == "80/20"
    grid, qa = data["grid"], data["shared_qa_50"]
    assert (grid["contexts"], grid["contexts_with_unequal_costs"], grid["choices"]) == (128, 113, 1515)
    assert (qa["contexts"], qa["choices"]) == (1, 40)
    assert (grid["different_cost"], qa["different_cost"]) == (9022, 761)
    baseline = json.loads(study.REFERENCE.read_bytes())
    for name, rows in data["examples"].items():
        for key, row in rows.items():
            old = baseline["examples"][name]["outcomes"][key]
            assert row["scores"]["80/20"] == old["current"]
            assert row["above_plan_cents"] == old["loss_cents"]
            assert str(row["planned_spm"]) == old["planned_spm"]
            assert str(row["extra_spm"]) == old["extra_spm"]


@pytest.mark.parametrize(
    ("name", "reversals", "ties"),
    [
        ("grid", [1494, 1515, 1551, 1544, 1569], [327, 318, 319, 359, 336]),
        ("shared_qa_50", [143, 143, 148, 148, 147], [12, 12, 12, 12, 17]),
    ],
)
def test_all_unequal_cost_pairs_accounted_for_in_each_policy(name, reversals, ties):
    group = data[name]
    baseline = group["splits"]["80/20"]["displayed"]
    for label, wrong, tied in zip(study.SPLITS, reversals, ties, strict=True):
        row = group["splits"][label]
        counts = row["displayed"]
        assert counts == row["exact"]
        assert sum(counts.values()) == group["different_cost"]
        assert (counts["reversed"], counts["tie"]) == (wrong, tied)
        assert abs(sum(row["share_of_cost_gap_ppm"].values()) - 1_000_000) <= 1
        assert sum(row["contexts_by_reversals_vs_80"].values()) == group["contexts"]
        changes = row["change_from_80"]
        for mark in study.ORDER:
            assert sum(changes[mark + "_to_" + end] for end in study.ORDER) == baseline[mark]
            assert sum(changes[start + "_to_" + mark] for start in study.ORDER) == counts[mark]


def test_some_substitutions_help_and_others_hurt_in_same_fleet():
    rows = data["examples"]["qa50"]

    def points(job, label):
        return Decimal(rows[job]["scores"][label])

    for cheap, expensive in (("AC", "DF"), ("AD", "BEF")):
        assert Fraction(rows[cheap]["above_plan_cents"]) < Fraction(rows[expensive]["above_plan_cents"])
    assert points("AC", "80/20") < points("DF", "80/20")
    assert points("AC", "60/40") > points("DF", "60/40")
    assert points("AD", "80/20") > points("BEF", "80/20")
    assert points("AD", "60/40") < points("BEF", "60/40")
    short = data["examples"]["short_gate"]
    assert Fraction(short["BCD"]["above_plan_cents"]) == Fraction(8500000, 9)
    assert set(short["A"]["scores"].values()) == {"20.0"}
    assert min(map(Decimal, short["BCD"]["scores"].values())) == 92


def test_same_cost_outcomes_contribute_no_votes_or_cost_gap():
    case = study.oracle.examples()[0]
    flat = replace(case, costs=dict.fromkeys(case.costs, Fraction(0)))
    counts = study.compare([flat])
    assert counts["contexts_with_unequal_costs"] == 0
    assert counts["equal_cost"] == len(flat.costs) * (len(flat.costs) - 1) // 2
    for row in counts["splits"].values():
        assert set(row["share_of_cost_gap_ppm"].values()) == {None}
        assert not any(row["displayed"].values())
        assert row["contexts_by_reversals_vs_80"]["same"] == 1
