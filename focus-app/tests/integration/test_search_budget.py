"""A96 full solves, synthetic controls and the open DEC-34 doubling decision."""

import subprocess
import sys
from decimal import Decimal
from fractions import Fraction
from itertools import product
from pathlib import Path
from types import MappingProxyType

import pytest

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.contracts.planning import ValidationReceipt
from focus.policy import Policy
from focus.simulation import budget_study as study
from focus.simulation.budget_study import PURPOSES, SEED, Fleet, doubling_rule, measure, study_cut
from focus.validation.plan import REQUIRED_CHECKS

ROOT = Path(__file__).resolve().parents[2]
DEMO = Fleet("demo")


@pytest.fixture(scope="module")
def snapshot():
    return study_cut(DEMO, "owner")


def _cli(path, *args, seed=1, ok=True):
    proc = subprocess.run(
        [sys.executable, "tools/search_budget_study.py", *args, "--out", str(path)],
        check=False,
        cwd=ROOT,
        env={"PYTHONHASHSEED": str(seed)},
        text=True,
        capture_output=True,
        timeout=120,
    )
    if not ok:
        assert proc.returncode == 2 and not path.exists()
        return proc.stderr
    assert proc.returncode == 0, proc.stderr[-1000:]
    raw = path.read_bytes()
    report = strict_loads(raw)
    assert raw == canonical_bytes(report)
    assert strict_loads(proc.stdout)["runs"] == len(report["runs"])
    return report


@pytest.mark.parametrize("purpose", PURPOSES)
def test_a96_budget_split_reported(snapshot, purpose):
    trial = measure(snapshot, DEMO, purpose, 30, 3, 1)
    total = trial["first_pass_ms"] + trial["search_ms"]
    assert trial["search_share"] == format(Decimal(trial["search_ms"]) / max(total, 1), ".6f")
    assert trial["stop_reason"] == "MOVE_LIMIT" and trial["repeatable"]
    assert trial["moves"] == 3 and trial["repair_attempts"] <= 1
    assert 0 <= trial["accepted_moves"] <= trial["moves"] + trial["repair_attempts"]
    assert trial["valid"] and trial["required_skips"] == trial["violations"] == 0
    assert set(trial["check_counts"]) >= set(REQUIRED_CHECKS)
    assert trial["validated_candidates"] == 2 + trial["moves"] + trial["repair_attempts"]
    assert trial["jobs"] == len(snapshot.census.jobs)
    assert trial["cost_unknown_aircraft"] == len(trial["cost_unknown_lines"])
    assert isinstance(trial["controllable_known_cents"], Fraction)
    assert abs(Decimal(trial["late_days"]) * 1440 - trial["late_minutes"]) < Decimal("0.00001")


def test_first_pass_over_budget_flagged(snapshot):
    bounded = measure(snapshot, DEMO, "EXECUTABLE", 30, 0, 0)
    timed = measure(snapshot, DEMO, "EXECUTABLE", Decimal("0.000001"), 3, 0)
    assert "FIRST_PASS_OVER_BUDGET" in timed["warnings"]
    assert timed["stop_reason"] == "DEADLINE" and not timed["repeatable"]
    assert timed["moves"] == 0 and timed["validated_candidates"] == 2
    for key in (
        "snapshot_id",
        "jobs",
        "assignments",
        "decision_digest",
        "check_counts",
        "valid",
        "required_skips",
        "violations",
    ):
        assert timed[key] == bounded[key]


def test_move_bound_runs_repeat_and_clock_runs_are_labeled(snapshot, tmp_path):
    args = ("--fleets", "demo", "--moves", "2", "--budgets", "30", "--purposes", "FORECAST")
    first, second = [_cli(tmp_path / f"{seed}.json", *args, seed=seed)["runs"][0] for seed in (1, 231)]
    assert first["repeatable"] and second["repeatable"]
    assert first["stop_reason"] == second["stop_reason"] == "MOVE_LIMIT"
    for key in (
        "snapshot_id",
        "decision_digest",
        "controllable_known_cents",
        "accepted_moves",
        "check_counts",
        "travel_wait_minutes",
        "ot_minutes",
        "completion_unknown_lines",
    ):
        assert first[key] == second[key]
    timed = measure(snapshot, DEMO, "FORECAST", Decimal("0.000001"), 2, 0)
    assert timed["stop_reason"] == "DEADLINE" and not timed["repeatable"]


def test_per_purpose_budgets(snapshot, monkeypatch):
    # Probe the same optimizer construction path with distinct purpose values.
    original = Policy.map
    budgets = {"EXECUTABLE": 9, "FORECAST": 37}

    def configured(policy, key):
        if key == "optimizer.budget_seconds_by_purpose":
            return MappingProxyType(budgets)
        return original(policy, key)

    monkeypatch.setattr(Policy, "map", configured)
    for purpose in PURPOSES:
        trial = measure(snapshot, DEMO, purpose, None, 0, 0)
        assert trial["budget_seconds"] == budgets[purpose] and trial["valid"]
    del budgets["EXECUTABLE"]
    trial = measure(snapshot, DEMO, "EXECUTABLE", None, 0, 0)
    assert trial["budget_seconds"] == snapshot.policy.int("optimizer.budget_seconds")


def test_search_budget_study_outputs_decision_block(tmp_path):
    report = _cli(
        tmp_path / "study.json",
        "--fleets",
        "demo,scale_5",
        "--purposes",
        "EXECUTABLE",
        "--budgets",
        "30,60",
        "--moves",
        "0,1",
        "--repairs",
        "0,2",
        "--workers",
        "2",
    )
    assert report["rates"] == "airline_economic_proxy (D-31)" and report["synthetic"]
    assert report["shape"] == "template"
    assert report["hardware"]["python"] and report["config"]["purposes"] == ["EXECUTABLE"]
    assert report["peak_rss_mb"] > 0
    for fleet in report["fleets"]:
        assert fleet["window"]["forecast_reserve_seconds"] == 600
        assert fleet["counts"]["all_jobs"] >= fleet["counts"]["open_jobs"] > 0
    assert report["decision"]["authority"] == "open_decision"
    assert report["decision"]["decision_ref"] == "DEC-34"
    assert len(report["runs"]) == 16
    assert {
        (r["fleet"], r["budget_seconds"], r["max_moves"], r["max_repairs"]) for r in report["runs"]
    } == set(product(("demo", "scale_5"), (30, 60), (0, 1), (0, 2)))
    for row in report["runs"]:
        proof = decode_canonical(canonical_bytes(row["validation"]), ValidationReceipt)
        assert proof.valid and proof.kind == "FINAL" and proof.id == row["validation_id"]
        assert proof.check_counts == row["check_counts"] and proof.candidate_id == row["candidate_id"]
        assert row["seed"] == SEED and row["valid"] and row["violations"] == row["required_skips"] == 0
        assert row["moves"] == row["max_moves"] and row["repair_attempts"] <= row["max_repairs"]
        assert set(row["controllable_known_cents"]) == {"num", "den"}
        assert row["budget_ceiling_ms"] == 420_000 - row["snapshot_load_ms"] - row["context_ms"]
    assert report["decision"]["executable_budget_seconds"] is None


def test_cost_steering_none_fleet_excluded_from_budget_decision(tmp_path):
    inputs = study._sources(DEMO)
    for dataset in ("econ_term", "econ_rate_table", "econ_customer_operator"):
        inputs.datasets[dataset]["rows"] = []
        inputs.datasets[dataset]["receipt"]["certified_empty"] = True
    snapshot = study._admit(tmp_path, DEMO, inputs, "missing")
    row = measure(snapshot, DEMO, "EXECUTABLE", 30, 1, 0)
    assert row["cost_steering"] == "none" and row["cost_unknown_aircraft"] == DEMO.aircraft
    assert set(row["rate_unknown_lines"]) == set(snapshot.census.lines)
    decision = doubling_rule([row], [{"fleet": "demo", "seed": SEED, "mix_sha": "demo"}])
    proposal = decision["by_purpose"]["EXECUTABLE"]
    assert proposal["excluded"] == [{"fleet": "demo", "seed": SEED, "reason": "NO_COST_STEERING"}]
    assert not proposal["eligible_fleets"] and decision["executable_budget_seconds"] is None


def test_flat_rate_control_is_admitted_and_does_not_recommend_a_budget(snapshot):
    flat = study_cut(DEMO, "flat")
    pairs = lambda s: [
        (e.customer_code, e.minor_model, e.due_minute) for e in s.sections["economics"].values()
    ]
    assert pairs(flat) == pairs(snapshot)
    assert flat.id != snapshot.id and flat.policy_id == snapshot.policy_id
    assert {r.daily_rate_cents for r in flat.sections["economics"].values()} == {100 * study.FLAT_USD}
    assert len({r.daily_rate_cents for r in snapshot.sections["economics"].values()}) > 1
    row = measure(flat, DEMO, "EXECUTABLE", 30, 1, 2)
    decision = doubling_rule([row], [], rates="flat")
    assert decision["by_purpose"]["EXECUTABLE"]["reason"] == "FLAT_RATE_CONTROL"
    assert decision["executable_budget_seconds"] is None


def test_templates_vary_actual_aircraft_mix_by_seed():
    def mix(seed):
        docs = study._sources(Fleet("scale_10", seed)).datasets
        return [(r["CustomerCode"], r["MinorModel"]) for r in docs["econ_aircraft_mapping"]["rows"]]

    assert mix(SEED) == mix(SEED) != mix(SEED + 1)


def test_production_shape_rejects_template_fleets(tmp_path):
    assert "FLEET_SHAPE_MISMATCH" in _cli(
        tmp_path / "production.json", "--shape", "production", ok=False
    )


def test_production_study_loads_and_prices_both_arms(monkeypatch):
    """A reduced source-path integration probe. No production-scale timing assertions."""
    from focus.data import fullscale_fixture as fixtures

    def reduced(n, seed):
        return fixtures.build_fleet(
            fixtures.FleetSpec(
                aircraft=n, seed=seed, baseline_tasks=16, rework_tasks=8, horizon_days=38
            )
        )

    monkeypatch.setattr(fixtures, "build_production_fixture", reduced)
    prices = {}
    for rates in ("owner", "flat"):
        report = study.study(
            fleets=[Fleet("production_1")], purposes=PURPOSES, budgets=(30,), moves=(0,), rates=rates
        )
        assert report["shape"] == "production" and report["synthetic"]
        fleet = report["fleets"][0]
        assert fleet["counts"]["all_jobs"] == 24
        prices[rates] = fleet["rates"][0]
        assert {r["purpose"] for r in report["runs"]} == set(PURPOSES)
        for row in report["runs"]:
            assert row["valid"] and row["inventory_complete"]
            assert row["required_skips"] == row["violations"] == 0
            assert row["snapshot_id"] == fleet["snapshot_id"]
    # A uniform aircraft override has no rate-table operator. The source
    # customer, model and contractual reference date remain unchanged.
    assert prices["owner"]["operator"] and prices["flat"]["operator"] is None
    assert prices["flat"]["selector"] == "AIRCRAFT_OVERRIDE"
    for key in ("customer", "model", "cs744_unload", "due_minute"):
        assert prices["owner"][key] == prices["flat"][key] is not None
    assert prices["flat"]["daily_rate_cents"] == 100 * study.FLAT_USD
    assert prices["owner"]["daily_rate_cents"] != prices["flat"]["daily_rate_cents"]


def _pairs(changes):
    # Two priceable synthetic cohorts. Clock-stopped trials may change when
    # the wall-time budget doubles. Move-limited controls repeat throughout.
    fleets, rows = [], []
    for size in (51, 100):
        name = f"scale_{size}"
        fleets.append({"fleet": name, "seed": size, "mix_sha": str(size)})
        for i, cents in enumerate(changes):
            for moves in (3, 10):
                price = cents if size == 51 and moves == 10 else changes[0]
                rows.append(
                    {
                        "fleet": name,
                        "seed": size,
                        "aircraft": size,
                        "purpose": "FORECAST",
                        "budget_seconds": 30 * 2**i,
                        "max_moves": moves,
                        "max_repairs": 2,
                        "first_pass_ms": 1000,
                        "search_ms": 1000,
                        "warnings": [],
                        "repeatable": moves == 3,
                        "stop_reason": "MOVE_LIMIT" if moves == 3 else "DEADLINE",
                        "snapshot_id": name,
                        "decision_digest": str(price),
                        "cost_steering": "partial",
                        "controllable_known_cents": price,
                        "cost_unknown_lines": [1331],
                        "completion_unknown_lines": [1331],
                    }
                )
    return rows, fleets


def test_doubling_is_exact_and_preserves_the_largest_repeatable_bound():
    rows, fleets = _pairs((10000, 9900, 9750, 9690))
    report = doubling_rule(rows, fleets)
    assert report["forecast_budget_seconds"] == 120
    assert (report["max_moves"], report["max_repairs"]) == (3, 2)
    pairs = report["by_purpose"]["FORECAST"]["comparisons"]
    assert [pair["max_saving"] for pair in pairs] == [
        Fraction(1, 100),
        Fraction(150, 9900),
        Fraction(60, 9750),
    ]
    assert all(pair["pairs"] == 4 and pair["identical_decisions"] == 3 for pair in pairs)


@pytest.mark.parametrize("field", ("completion_unknown_lines", "cost_unknown_lines"))
def test_equal_unknown_counts_with_different_lines_are_not_comparable(field):
    rows, fleets = _pairs((10000, 9999))
    rows[3][field] = [1332]
    decision = doubling_rule(rows, fleets)
    assert decision["forecast_budget_seconds"] is None
    assert decision["by_purpose"]["FORECAST"]["reason"] == "INCOMPARABLE_COSTS"


def test_move_bound_replay_and_input_identity_are_required():
    rows, fleets = _pairs((10000, 10000))
    report = doubling_rule(rows, fleets)
    assert report["by_purpose"]["FORECAST"]["reason"] == "IDENTICAL_DECISIONS"
    rows[2]["decision_digest"] = "different"
    with pytest.raises(ValueError, match="NONREPEATABLE_MOVE_BOUND"):
        doubling_rule(rows, fleets)
    rows[2]["snapshot_id"] = "different"
    with pytest.raises(ValueError, match="MISMATCHED_BUDGET_INPUTS"):
        doubling_rule(rows, fleets)
