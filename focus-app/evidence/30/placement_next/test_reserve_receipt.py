"""Reconcile recorded reserve work with archived schedules and raw timings."""

import json
from hashlib import sha256
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent


def test_paired_reserve_coverage_and_prior_plans():
    report = json.loads((HERE / "results.json").read_bytes())
    prior = json.loads((HERE.parent / "solver_next/results.json").read_bytes())
    assert report["synthetic"] is True and report["base"] == "142c065"
    assert report["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert report["before"].keys() == report["after"].keys() == {"frontier.py"}
    assert report["before"] != report["after"]
    for key in ("spec", "policy", "snapshot", "fleet", "hashseed"):
        assert report[key] == prior[key]
    decoder = report["decoder"]
    for key in ("state_sha", "usage", "attempts", "bookings"):
        assert decoder[key] == prior["decoder"][key]
    before, after = decoder["counts"]["before"], decoder["counts"]["after"]
    assert before["adjustments"] == 72828
    assert before["proof_reads"] == after["proof_reads"] == after["adjustments"] == 18458
    arms = ["before", "after"]
    samples = decoder["samples"]
    assert [s["arm"] for s in samples] == (arms + arms[::-1]) * 3
    for arm in arms:
        for metric in ("cpu_ns", "wall_ns"):
            times = [s[metric] for s in samples if s["arm"] == arm]
            assert min(times) > 0 and median(times) == decoder["medians"][arm][metric]
    assert set(report["solves"]) == {"EXECUTABLE", "FORECAST"}
    for purpose, solve in report["solves"].items():
        order = arms if purpose == "EXECUTABLE" else arms[::-1]
        assert [s["arm"] for s in solve["samples"]] == order
        assert all(s["wall_ns"] > 0 and s["cpu_ns"] > 0 for s in solve["samples"])
        assert solve["matched"] == prior["solves"][purpose]["matched"]
        facts = solve["matched"]["facts"]
        assert facts["required_skips"] == facts["violations"] == 0
        assert facts["checks"]["V2"] == report["fleet"]["edges"]
        assert facts["checks"]["E_INVENTORY"] == report["fleet"]["all_jobs"]
        assert facts["checks"]["E_ECONOMICS"] == 50
