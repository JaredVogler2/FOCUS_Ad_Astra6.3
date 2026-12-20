"""Independently reconcile the synthetic study's coverage and economic totals."""

from fractions import Fraction
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.simulation.benchmark_receipts import read_receipt, released_repeatable

STUDY = Path(__file__).parent


def _cents(amount):
    return Fraction(amount["num"], amount["den"]) if isinstance(amount, dict) else Fraction(amount)


def test_diagnostic_is_distinct_from_the_failed_attempt():
    run = read_receipt(STUDY / "diagnostic.json")
    failed = strict_loads((STUDY / "primary.failure.json").read_bytes())
    assert failed["reason"] == "BENCHMARK_TIMEOUT" and failed["stage"] == "schedule_forecast"
    assert not failed["passed"] and failed["decision_digest"] is None
    assert failed["config"] != run["config"] and failed["source_sha"] == run["source_sha"]
    assert run["config"]["max_moves"] == run["config"]["max_repairs"] == 0
    assert released_repeatable(run)
    assert run["elapsed_ms"] > 900_000
    prior = failed["progress"]["purposes"]["EXECUTABLE"]
    assert prior["valid"] and prior["decision_digest"] == run["decision_digest"]
    profile = strict_loads((STUDY / "input_profile.json").read_bytes())["run"]
    assert profile["counts"] == run["fleet_counts"] == failed["fleet_counts"]


def test_configured_completion_is_not_a_repeatable_control():
    run = read_receipt(STUDY / "configured-258fffd.json")
    prior = read_receipt(STUDY / "diagnostic.json")
    assert run["commit"].startswith("258fffd") and not run["dirty"]
    assert run["experiment"]["mode"] == "POLICY_DEFAULTS"
    assert run["experiment"]["overrides"] == {}
    assert (run["config"]["max_moves"], run["config"]["max_repairs"]) == (400, 20)
    assert run["elapsed_ms"] == 1882604 and not released_repeatable(run)
    assert run["hardware"]["vcpu"] == 1
    for key in ("snapshot_id", "source_run_id", "admission", "fleet_counts", "release_window"):
        assert run[key] == prior[key]
    for name in ("EXECUTABLE", "FORECAST"):
        plan = run["purposes"][name]
        assert not plan["repeatable"] and plan["stop_reason"] == "DEADLINE"
        assert plan["moves"] == plan["accepted_moves"] == 0
        assert plan["first_pass_ms"] > plan["budget_seconds"] * 1000
        assert "FIRST_PASS_OVER_BUDGET" in plan["warnings"]
        assert not plan["global_optimality_proven"]
        for key in ("decision_digest", "assignments", "coverage", "deliveries", "objective", "duties"):
            assert plan[key] == prior["purposes"][name][key]


@pytest.mark.parametrize("file", ["diagnostic.json", "configured-258fffd.json"])
def test_released_jobs_and_exact_forecast_penalty(file):
    plans = read_receipt(STUDY / file)["purposes"]
    for plan in plans.values():
        assert plan["valid"] and plan["inventory_complete"] and plan["coverage_nonzero"]
        assert plan["violations"] == plan["required_skips"] == 0
        assert plan["dispositions"] == 135000 and len(plan["deliveries"]) == 50
    current = plans["EXECUTABLE"]
    assert current["disposition_counts"] == {"SCHEDULED": 42963, "BLOCKED": 92037}
    assert current["objective"]["unplanned_open_jobs_by_reason"] == {
        "PART_NOT_RECEIVED": 19867,
        "PREDECESSOR_NOT_EXECUTABLE": 72170,
    }
    unknown = [r for r in current["deliveries"] if r["finish_minute"] is None]
    assert len(unknown) == 40
    assert all(r["delay_minutes"] is None and r["penalty_cents"] is None for r in unknown)
    forecast = plans["FORECAST"]
    assert forecast["disposition_counts"] == {"CONDITIONAL": 135000}
    total = Fraction()
    late = minutes = 0
    for row in forecast["deliveries"]:
        delay = max(0, row["finish_minute"] - row["due_minute"])
        penalty = _cents(row["daily_rate_cents"]) * delay / 1440
        assert row["delay_minutes"] == delay and _cents(row["penalty_cents"]) == penalty
        late += delay > 0
        minutes += delay
        total += penalty
    assert (late, minutes, total) == (30, 232380, Fraction(36680519881, 33))
