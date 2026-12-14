"""Independent arithmetic checks for the archived production pull-ahead pair."""

import json
from fractions import Fraction
from pathlib import Path

from focus.performance.score import formula, round_half_up
from tools.scoring_lab.facts import grading

DATA = json.loads(Path(__file__).with_name("backfill.json").read_bytes())


def minutes(item):
    return {name: Fraction(value) for name, value in item["spm"].items()}


def demo(c):
    return formula(c["B"], c["E"], c["Cp"], c["Uc"], c["O"], grading())


def test_pair_scope_and_missing_cost():
    assert DATA["synthetic"] and DATA["seed"] == 2601027 and DATA["policy"] == grading().semantic_sha
    cuts = DATA["common_forecasts"]
    assert DATA["matched_decisions"] == 2 * len(cuts) == 12
    assert [c["known_finishes"] for c in cuts] == [50, 31, 49, 31, 38, 34]
    assert Fraction(cuts[0]["fleet_cents"]) == Fraction(454337933, 32)
    assert all(c["fleet_cents"] is None for c in cuts[1:])
    for arm in (DATA["NONE"], DATA["IN_SEQUENCE"]):
        assert arm["cross_team_wait_person_minutes"] == {"TEAM": 4022, "EXTERNAL": 23}
        assert arm["production"]["team_shifts"] == {"demonstration": 85, "neutral": 95}
        assert arm["QA"]["team_shifts"] == {"demonstration": 6}
        assert arm["production"]["skip_counts"] == {"MUST": 77, "PLAN": 4, "FILL": 20}
        assert sum(sum(arm[k]["units"].values()) for k in ("production", "QA")) == 517


def test_no_cross_shift_or_qa_substitution():
    qa = DATA["NONE"]["QA"]
    assert qa == DATA["IN_SEQUENCE"]["QA"]
    assert minutes(qa)["Uc"] == 25 and minutes(qa)["S_M"] > 25
    assert qa["same_shift_overlap_spm"] == "0" and qa["sc2_changed_shifts"] == 0
    assert DATA["NONE"]["production"]["sc2_changed_shifts"] == 0
    prod = DATA["IN_SEQUENCE"]["production"]
    rows = prod["offplan_shifts"]
    assert prod["sc2_changed_shifts"] == len(rows) == 2
    assert [r["chosen_must_skip_spm"] for r in rows] == ["240", "80"]
    assert [r["demo_without_pull"] for r in rows] == ["57.1", "86.7"]
    assert [(r["demo"], r["sc2"]) for r in rows] == [("60.0", "59.2"), ("88.7", "87.3")]
    assert (
        sum(Fraction(r["same_shift_overlap_spm"]) for r in rows)
        == Fraction(prod["same_shift_overlap_spm"])
        == 60
    )
    for row in [*rows, *qa["offplan_shifts"]]:
        c = minutes(row)
        match = min(c["Uc"], c["S_M"])
        assert match == Fraction(row["same_shift_overlap_spm"])
        result = demo(c)
        assert str(result.score) == row["demo"]
        assert str(round_half_up(result.final - 50 * match / c["B"], 1)) == row["sc2"]


def test_partial_segment_changes_credit_window():
    a, b = (DATA[k]["production"] for k in ("NONE", "IN_SEQUENCE"))
    x, y = minutes(a), minutes(b)
    assert x["D"] == y["D"] == 17745
    assert str(demo(x).score) == a["pooled_demo"] == "58.0"
    assert str(demo(y).score) == b["pooled_demo"] == "58.1"
    assert y["Uc"] - x["Uc"] == 60
    segment = DATA["shifted_segment"]
    assert segment["NONE"] == "EARNED" and segment["IN_SEQUENCE"] == "MISSED"
    assert not segment["skipped_by_choice"] and segment["tier"] == "MUST"
    assert segment["reason"] == "COMPLETION_CREDITED_ELSEWHERE_OR_LATE"
    assert segment["early_shift"] < segment["planned_shift"]
    assert x["Cp"] - y["Cp"] == y["S_M"] - x["S_M"] == Fraction(segment["spm"]) == 20
    assert y["Cp"] + y["Uc"] - x["Cp"] - x["Uc"] == 40
    assert b["worked_person_minutes"]["extra"] == 58
