"""Released counts are verified at the CLI, worker, snapshot and receipt boundaries."""

from copy import deepcopy

import pytest

from focus.codec import strict_loads
from focus.commands import InvalidArguments
from focus.data.scale_fixture import CUTOFF, SEED
from focus.simulation import benchmark, release_window
from focus.simulation.benchmark_receipts import validate_receipt
from focus.simulation.released_fleet import TARGETS, expected_window


def _args(*argv):
    return benchmark._args(["--out", "trials", *argv])


@pytest.mark.parametrize("target", TARGETS)
def test_binds_jobs_to_fixed_aircraft_seed_and_window(target):
    args = _args("--suite", "released", "--sizes", "50", "--released-jobs", str(target))
    assert args.sizes == [50] and args.released_jobs == target and args.seed == SEED
    assert args.engine == "python" and args.solver == "off"
    window = expected_window(target)
    doc = {
        "suite": "released",
        "fleet": f"released_{target}_50",
        "seed": SEED,
        "fleet_counts": {"aircraft": 50, "all_jobs": target, "open_jobs": target},
        "cutoff": CUTOFF,
        "release_window": window,
    }
    deliveries = [
        {
            "line": r["line"],
            "state": "CONDITIONAL",
            "finish_minute": 1,
            "penalty_cents": 0,
            "daily_rate_cents": 100,
            "first_unplaced": None,
        }
        for r in window["lines"]
    ]
    doc["purposes"] = {
        "EXECUTABLE": {"objective": {"unplanned_open_jobs_by_reason": {}}, "deliveries": deliveries},
        "FORECAST": {
            "objective": {
                "unplanned_open_jobs_by_reason": {},
                "unplanned_open_jobs": 0,
                "cost_known": 50,
            },
            "disposition_counts": {"CONDITIONAL": target},
            "completion_states": {"CONDITIONAL": 50},
            "deliveries": deliveries,
        },
    }
    release_window.validate_window(doc)
    for change in (
        {"seed": 7},
        {"fleet": "dated_50"},
        {"fleet_counts": {**doc["fleet_counts"], "open_jobs": target - 1}},
        {"release_window": {**window, "visible_rework": 0}},
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            release_window.validate_window(doc | change)
    deliveries[0]["finish_minute"] = None
    with pytest.raises(ValueError, match="DATED_FORECAST_INCOMPLETE"):
        release_window.validate_window(doc)


@pytest.mark.parametrize(
    "flags",
    [
        "--suite released --sizes 50",
        "--suite released --sizes 50 --released-jobs 135001",
        "--suite released --sizes 49 --released-jobs 135000",
        "--suite released --sizes 50 --released-jobs 135000 --seed 3",
        "--suite dated --sizes 50 --released-jobs 135000",
    ],
)
def test_ambiguous_counts_fail_before_acquisition(flags):
    with pytest.raises(InvalidArguments):
        _args(*flags.split())


def test_relabelled_control_is_ineligible(small_measurement):
    control = deepcopy(small_measurement)
    control.update(suite="released", fleet="released_135000_50", release_window=expected_window(135000))
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(control)


def test_timeout_records_requested_work_without_claiming_a_plan(tmp_path, monkeypatch):
    def timeout(request, *_):
        assert request["size"] == 50 and request["released_jobs"] == 135000
        raise ValueError("BENCHMARK_TIMEOUT")

    monkeypatch.setattr(benchmark, "_child", timeout)
    result = benchmark.benchmark(
        ["--suite", "released", "--sizes", "50", "--released-jobs", "135000", "--out", str(tmp_path)]
    )
    assert result["status"] == "invalid"
    report = strict_loads((tmp_path / "released_135000/50/python.failure.json").read_bytes())
    assert report["reason"] == "BENCHMARK_TIMEOUT" and not report["passed"]
    assert report["requested_released_jobs"] == 135000 and report["decision_digest"] is None
