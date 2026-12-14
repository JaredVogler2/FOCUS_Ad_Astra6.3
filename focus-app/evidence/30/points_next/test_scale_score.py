"""Cost ordering, canonical scoring parity and stale-revision controls."""

import json
from dataclasses import replace
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median

import pytest

from tools.scoring_lab.fleet_choice import Withheld
from tools.scoring_lab.three_prices import protected_points

HERE = Path(__file__).parent
scale = import_module("evidence.30.points_next.scale_score")
bounded = import_module("evidence.30.points_next.three_prices")


def test_three_prices_against_exhaustive_matching_and_precision_limit():
    output = bounded.report()
    expected = json.loads((HERE / "three_prices.json").read_bytes())
    assert expected.pop("three_matches_ns") > 0 and output.pop("three_matches_ns") > 0
    assert json.loads(json.dumps(output)) == expected
    assert output["counts"] == {
        "different_prices": 10083,
        "display_ties": 0,
        "wrong_exact_order": 0,
        "equal_prices": 357,
        "execution_hidden": 330,
    }
    assert output["indistinguishable_from_full_plan"] == 1
    assert len(str(2**5000)) == 1506


def test_worst_execution_beats_best_at_one_price_step_and_rejects_missing_coverage():
    args = {"planned": 10, "idle": 10**22, "comparable": True, "certified": True}
    for p in (10, 10**18, 10**22 - 1):
        assert protected_points(**args, observed=p, execution=0) > protected_points(
            **args, observed=p + 1, execution=100
        )
    args.update(observed=10, execution=Fraction(11, 5), idle=10)
    assert protected_points(**args) == args["execution"]
    for invalid in (
        {"observed": 10.0},
        {"observed": None},
        {"idle": 9},
        {"planned": 11},
        {"execution": 101},
        {"comparable": False},
        {"certified": None},
    ):
        with pytest.raises(Withheld):
            protected_points(**(args | invalid))


def test_stress_archive_with_independent_earned_minutes():
    results = [json.loads(row) for row in (HERE / "scale_score.jsonl").read_text().splitlines()]
    assert len(results) == 9
    for n, ms, correction in [(3185, 22, 4), (250000, 1752, 161), (375000, 2108, 171)]:
        samples = [r for r in results if r["units"] == n]
        assert len(samples) == 3
        assert round(median(r["initial_ns"] for r in samples) / 1e6) == ms
        assert round(median(r["refresh_ns"] for r in samples) / 1e6) == correction
        for r in samples:
            assert r["synthetic"] and r["verified_rebuild"]
            assert r["teams"] == 30 and r["lines"] == 50
            assert r["driver_sha"] == sha256((HERE / "scale_score.py").read_bytes()).hexdigest()
            assert r["policy"] == scale.grading().policy_id
            assert r["changes"] == (n + 100) // 101
            assert r["initial"] == samples[0]["initial"] and r["revised"] == samples[0]["revised"]
            assert r["initial"]["team_sha"] != r["revised"]["team_sha"]
        for revised, key in [(False, "initial"), (True, "revised")]:
            planned = relieved = earned = 0
            for i in range(n):
                amount = 20 + i % 37
                planned += amount
                excused = i % 11 == 0 or i % 23 == 0
                done = not excused and i % 7 != 0
                if revised and i % 101 == 0:
                    excused, done = False, not done
                relieved += amount * excused
                earned += amount * done
            for name, qty in zip(
                ("planned", "relieved", "earned"), (planned, relieved, earned), strict=True
            ):
                assert Fraction(samples[0][key][name]) == Fraction(qty, 3)
    trial = scale.run(3185)
    for k in ("initial", "revised"):
        assert trial[k] == results[0][k]


def test_no_duplicate_or_out_of_cut_revisions():
    policy = scale.grading()
    totals = scale.full(3185, policy)
    row = (0, scale.unit(0, scale.prior(0)), scale.unit(0, scale.correction(0)))
    assert scale.refresh(totals, [], policy, 3185) == totals
    for changes in (
        [row, row],
        [(0, row[2], row[1])],
        [(0, row[1], replace(row[2], status="PENDING"))],
        [(0, row[1], scale.unit(50, "EARNED"))],
        [(3185, row[1], row[2])],
    ):
        with pytest.raises(ValueError, match="REBUILD_REQUIRED"):
            scale.refresh(totals, changes, policy, 3185)
    assert scale.full(3185, policy) == totals


def test_checkpoint_explorer_saved_results():
    html = (HERE / "checkpoints.html").read_bytes()
    result = json.loads((HERE / "checkpoints-browser.json").read_bytes())
    assert sha256(html).hexdigest() == result["sha256"]
    assert html.decode() == import_module("evidence.30.points_next.checkpoint_view").render()
    assert result["offline"] and len(result["checks"]) == 7
    assert all(v["line_comparisons"] == 7250 and v["outcomes"] == 145 for v in result["checks"])
