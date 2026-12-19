"""Released jobs are a first-cut inventory, independent of subsequent floor throughput."""

from unittest.mock import Mock

import pytest

from focus.data.fullscale_fixture import FleetSpec
from focus.sim import execute, runner
from focus.simulation.released_fleet import TARGETS, fleet_spec


@pytest.mark.parametrize("target", TARGETS)
def test_preset_freezes_fleet_independently_of_floor_seed(monkeypatch, tmp_path, target):
    run = Mock(return_value={"repeatable": True})
    monkeypatch.setattr(runner, "simulate", run)
    runner.main(["--db", str(tmp_path / "floor.db"), "--released-jobs", str(target), "--seed", "3"])
    options = run.call_args.kwargs
    assert options["released_jobs"] == target
    assert options["fleet"] == fleet_spec(target)
    assert options["fleet"].seed == 2601027
    assert options["seed"] == 3


def test_no_preset_keeps_historical_defaults_and_seed_override(monkeypatch, tmp_path):
    run = Mock(return_value={"repeatable": True})
    monkeypatch.setattr(runner, "simulate", run)
    args = ["--db", str(tmp_path / "floor.db"), "--seed", "3"]
    runner.main(args)
    assert run.call_args.kwargs["fleet"] == FleetSpec(seed=3)
    runner.main([*args, "--fleet-seed", "8"])
    assert run.call_args.kwargs["fleet"] == FleetSpec(seed=8)


def test_simulation_rejects_a_mislabeled_fleet(tmp_path):
    db = tmp_path / "mismatched.db"
    with pytest.raises(ValueError, match="INVALID_SIMULATION_DESIGN"):
        runner.simulate(db, days=1, fleet=fleet_spec(120000), seed=3, released_jobs=135000)
    assert not db.exists()


@pytest.mark.parametrize(
    "conflict",
    [
        "--aircraft 49",
        "--fleet-seed 1",
        "--baseline-tasks 4500",
        "--rework-tasks 3000",
        "--horizon-days 90",
        "--release-lead-days 29",
        "--mode reference",
        "--team-count 5",
        "--rework-weights 1 1 1 1",
    ],
)
def test_conflicting_parameters_fail_before_database_creation(tmp_path, capsys, conflict):
    db = tmp_path / "floor.db"
    with pytest.raises(SystemExit) as exc:
        runner.main(["--db", str(db), "--released-jobs", "135000", *conflict.split()])
    assert exc.value.code == 2 and not db.exists()
    assert conflict.split()[0] in capsys.readouterr().err


def test_initial_release_checks_then_allows_throughput_and_new_repairs(monkeypatch, tmp_path):
    # Reduced profile for a real six-shift floor run.
    fleet = FleetSpec(
        aircraft=2,
        horizon_days=60,
        seed=3,
        baseline_tasks=16,
        rework_tasks=8,
        release_lead_days=30,
        cs722_profile=True,
        etrac_dates="complete",
        rework_weights=(1, 1, 4, 4),
    )
    window = {
        "etrac_dates": "complete",
        "lines": [
            {
                "line": 1201,
                "stations": [
                    [700, "2026-10-08", 4, 1],
                    [9901, "2026-10-14", 4, 1],
                    [722, "2026-10-20", 4, 3],
                    [9903, "2026-10-26", 4, 1],
                ],
            },
            {"line": 1202, "stations": [[700, "2026-11-25", 4, 0]]},
        ],
    }
    monkeypatch.setattr(runner, "fleet_spec", lambda _: fleet)
    expected = Mock(return_value=window)
    monkeypatch.setattr(runner, "expected_window", expected)
    finishes = Mock(wraps=execute.finish)
    monkeypatch.setattr(execute, "finish", finishes)
    receipt = runner.simulate(
        tmp_path / "small.db",
        days=2,
        fleet=fleet,
        seed=3,
        released_jobs=26,
        max_moves=0,
        max_repairs=0,
    )
    expected.assert_called_once_with(26)
    cuts = receipt["release_window"]
    assert cuts[0]["source_open"] == receipt["initial_released_jobs"] == 26
    assert cuts[3]["released_rework"] == 1
    assert receipt["repeatable"] and receipt["invalid_plans"] == 0
    assert receipt["daily_completed_jobs"]["2026-10-26"] > 0
    assert receipt["daily_completed_jobs"]["2026-10-27"] >= 0
    assert sum(receipt["daily_completed_jobs"].values()) == finishes.call_count
