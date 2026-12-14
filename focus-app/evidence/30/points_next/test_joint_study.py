"""Audit the complete two-team comparison from the matching receipts."""

import json
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from importlib import import_module
from itertools import combinations
from pathlib import Path

lab = import_module("evidence.30.points_next.joint_study")
DATA = json.loads(Path(__file__).with_name("joint.json").read_bytes())
ROWS = DATA["outcomes"]


def test_all_choices_one_grade_and_no_duplicate_value():
    assert lab.report() == DATA and DATA["synthetic"] and not DATA["adopted"]
    teams, _, _, plan, prices = lab.study()
    assert len(prices) == len(ROWS) == 30
    for choice, cost in prices.items():
        row = ROWS[lab.label(choice)]
        assert Fraction(row["cost_cents"]) == cost
        independent = sum(
            prices[(plan - jobs) | (choice & jobs)] - prices[plan] for jobs in teams.values()
        )
        assert Fraction(row["error_cents"]) == independent - cost + prices[plan]
        assert sum(Decimal(v) for v in row["job_points"].values()) == Decimal(row["display"])
        assert set(row["job_points"]) == row["earned"].keys() == choice
        assert row["recovered"].keys() == choice - plan
        assert row["missed"].keys() == plan - choice
        for measure, earned, gap in (
            ("points", Fraction(row["points"]), 100 - Fraction(row["points"])),
            ("cents", prices[frozenset()] - cost, cost - prices[plan]),
        ):
            values = {
                name: sum(Fraction(s[measure]) for s in row[name].values())
                for name in ("earned", "missed", "recovered")
            }
            assert values["earned"] == earned
            assert values["missed"] - values["recovered"] == gap
        assert sum(Fraction(t["share"]) for t in row["teams"].values()) == Fraction(row["points"])
    assert (ROWS["ACE"]["loss_usd"], ROWS["ACE"]["separate_usd"]) == ("7,212.72", "11,362.55")
    assert (ROWS["BE"]["loss_usd"], ROWS["BE"]["separate_usd"]) == ("31,577.90", "27,897.43")


def test_no_more_expensive_pair_wins_a_joint_or_retained_team_grade():
    teams, _, _, plan, prices = lab.study()
    counts = Counter()
    for left, right in combinations(sorted(prices, key=prices.get), 2):
        if prices[left] == prices[right]:
            continue
        counts["strict"] += 1
        a, b = ROWS[lab.label(left)], ROWS[lab.label(right)]
        assert Fraction(a["points"]) > Fraction(b["points"])
        assert Decimal(a["display"]) > Decimal(b["display"])
        for team, jobs in teams.items():
            if left - jobs != right - jobs:
                continue
            first, second = a["teams"][team], b["teams"][team]
            if Fraction(first["share"]) < Fraction(second["share"]):
                assert team == "T1" and left == frozenset("BD") and right == frozenset("CD")
                counts["share_reversed"] += 1
            if first["review"] or second["review"]:
                counts["review"] += 1
                continue
            counts["retained_pair"] += 1
            assert Fraction(first["points"]) > Fraction(second["points"])
            assert Decimal(first["display"]) > Decimal(second["display"])
    assert counts == {"strict": 423, "share_reversed": 1, "review": 48, "retained_pair": 75}
    for done in prices:
        for team, jobs in teams.items():
            grade = ROWS[lab.label(done)]["teams"][team]
            if grade["review"]:
                assert grade["points"] is grade["display"] is None
                continue
            original = ROWS[lab.label(done & jobs | (plan - jobs))]["teams"][team]
            assert grade["points"] == original["points"]
    assert DATA["stats"]["retained"] == 44
    assert DATA["stats"]["BETTER_THAN_PLAN"] == 12 and DATA["stats"]["ORDER_CHANGED"] == 4


def test_same_work_cross_team_reversal_goes_to_review():
    assert ROWS["ABD"]["teams"]["T1"]["display"] == "100.0"
    assert ROWS["ACD"]["teams"]["T1"]["display"] == "90.6"
    assert ROWS["ACE"]["teams"]["T1"]["review"] == "BETTER_THAN_PLAN"
    assert ROWS["ABE"]["teams"]["T1"]["review"] == "BETTER_THAN_PLAN"
    assert ROWS["B"]["teams"]["T1"]["review"] == ROWS["C"]["teams"]["T1"]["review"] == "ORDER_CHANGED"
    for key in ("ABE", "ACE", "BE"):
        assert ROWS[key]["teams"]["T2"]["display"] == "27.8"
