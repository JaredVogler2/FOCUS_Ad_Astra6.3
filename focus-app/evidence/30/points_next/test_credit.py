"""Cross-check job shares by independent permutations and explicit prerequisite closure."""

import json
from fractions import Fraction
from importlib import import_module
from itertools import permutations
from math import factorial
from pathlib import Path

import pytest

from tools.scoring_lab.fleet_choice import Withheld
from tools.scoring_lab.precedence_credit import explain, shared_credit

ROOT = Path(__file__).parent
EMPTY, A, B, AB = map(frozenset, ("", "A", "B", "AB"))
STUDY = import_module("evidence.30.points_next.credit")


def test_full_replay_and_independent_orders():
    receipt = json.loads((ROOT / "credit.json").read_bytes())
    assert STUDY.report() == receipt
    rows = json.loads((ROOT / "recurring.json").read_bytes())["rows"]
    costs = {frozenset(row["first"] + row["second"]): Fraction(row["period"]) for row in rows}
    assert len(costs) == len(rows) == 57
    changed = 0
    for record, row in zip(receipt["histories"], rows, strict=True):
        assert record["period"] == row["display"]
        done = frozenset(row["first"] + row["second"])
        for method in ("ordered", "shared"):
            n = 0
            shares = dict.fromkeys(done, Fraction())
            for order in permutations(done):
                if method == "ordered" and "A" in done and order.index("A") < order.index("G"):
                    continue
                n += 1
                previous = 0
                for i, job in enumerate(order):
                    present = frozenset(order[: i + 1])
                    actual = present if "G" in present else present - {"A"}
                    shares[job] += costs[actual] - previous
                    previous = costs[actual]
            measured = record[method]
            exact = {k: Fraction(v) for k, v in measured["exact"].items()}
            assert exact == {k: v / n for k, v in shares.items()}
            assert sum(exact.values()) == costs[done]
            assert measured["orders"] == n
            assert sum(map(Fraction, measured["display"].values())) == Fraction(record["period"])
        if "A" in done:
            assert Fraction(record["shared"]["exact"]["G"]) > Fraction(record["ordered"]["exact"]["G"])
            changed += 1
        else:
            assert record["shared"] == record["ordered"]
    assert changed == 15
    assert receipt["histories"][0]["shared"]["display"] == {
        "A": "18.7",
        "B": "29.2",
        "D": "32.6",
        "G": "19.5",
    }


@pytest.mark.parametrize("fn", [explain, shared_credit])
def test_reject_bad_history(fn):
    valid = {"A": B, "B": EMPTY}
    points = {EMPTY: 0, B: 1, AB: 75}
    for case, needs, prices in (
        ("PREDECESSOR_CYCLE", {"A": B, "B": A}, points),
        ("MISSING_PREDECESSOR", {"A": frozenset("C"), "B": EMPTY}, points),
        ("MISSING_HISTORY", {"A": B}, points),
        ("INVALID_OR_MISSING_PREFIX", valid, {EMPTY: 0, AB: 75}),
        ("INVALID_OR_MISSING_PREFIX", valid, {**points, B: False}),
        ("INVALID_OR_MISSING_PREFIX", valid, {**points, AB: 101}),
        ("NONZERO_ORIGIN", valid, {**points, EMPTY: 3}),
        ("NEGATIVE_CONTRIBUTION_REVIEW", valid, {**points, AB: 0}),
    ):
        with pytest.raises(Withheld, match=case):
            fn(AB, needs, prices)
    with pytest.raises(Withheld, match="EXPLANATION_TOO_LARGE"):
        fn(frozenset("ABCDEFGHIJK"), {}, {})


def test_diamond_and_contested_gate():
    # G → {A,B} → C. Every downstream contribution depends on G.
    full = frozenset("GABC")
    needs = {"G": EMPTY, "A": frozenset("G"), "B": frozenset("G"), "C": AB}
    ledger = {frozenset(k): 0 for k in ("", "G", "GA", "GB", "GAB")}
    ledger[full] = 100
    assert explain(full, needs, ledger).shares["C"] == 100
    split = shared_credit(full, needs, ledger)
    assert split.shares == dict.fromkeys(full, 25)
    assert split.orders == 24


def test_ten_job_bound():
    jobs = frozenset("ABCDEFGHIJ")
    scores = {EMPTY: 0}
    for key in jobs:
        for prior, value in list(scores.items()):
            scores[prior | {key}] = value + 10
    result = shared_credit(jobs, dict.fromkeys(jobs, EMPTY), scores)
    assert result.orders == factorial(10)
    assert result.states == 1024
    assert result.shares == dict.fromkeys(jobs, 10)


def test_browser_evidence_matches_rebuilt_view():
    from hashlib import sha256

    view = import_module("evidence.30.points_next.period_view")
    receipt = json.loads((ROOT / "period-browser.json").read_bytes())
    document = (ROOT / "period.html").read_bytes()
    assert document == view.render().encode()
    assert sha256(document).hexdigest() == receipt["html_sha256"]
    assert receipt["widths"] == [320, 375, 430, 768, 960, 1280, 1600]
    assert receipt["offline"] and not receipt["errors"]
    assert receipt["checks_per_width"] == [114] * 7
