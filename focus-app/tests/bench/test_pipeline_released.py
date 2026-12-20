"""Exercise synthetic SQL workload selection without opening a database connection."""

from contextlib import nullcontext
from copy import deepcopy

import pytest

from focus.commands import InvalidArguments
from focus.config import load_settings
from focus.data import fullscale_fixture
from focus.data.registry import REGISTRY
from focus.data.scale_fixture import CUTOFF, SEED
from focus.policy import load_policy_set
from focus.simulation import benchmark, benchmark_pipeline, release_window
from focus.simulation.released_fleet import SQL_WORKLOADS, expected_window, fleet_spec
from tools import benchmark_replica, benchmark_sql, load_source_replica


@pytest.mark.parametrize(("name", "target"), SQL_WORKLOADS.items())
def test_released_sql_requires_its_own_size_seed_and_window(tmp_path, name, target):
    def args(size, *extra):
        return benchmark._args(
            ["--suite", "pipeline", "--workload", name, "--sizes", size, "--out", str(tmp_path), *extra]
        )

    assert args("50").workload == name
    for bad in (("1",), ("1,50",), ("50", "--seed", "7"), ("50", "--released-jobs", str(target))):
        with pytest.raises(InvalidArguments):
            args(*bad)
    doc = {
        "suite": "pipeline",
        "fleet": f"{name}_50",
        "seed": SEED,
        "fleet_counts": {"aircraft": 50, "all_jobs": target, "open_jobs": target},
        "release_window": expected_window(target),
        "samples": [{"window": {"data_cut_utc": CUTOFF}} for _ in range(3)],
    }
    release_window.validate_window(doc)
    for change in (
        {"seed": SEED + 1},
        {"fleet": "dated-722_50"},
        {"fleet": f"released_{target}_50"},
        {"fleet_counts": doc["fleet_counts"] | {"open_jobs": target - 1}},
        {"release_window": release_window.expected(50, dated=True, cs722=True)},
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            release_window.validate_window(doc | change)


def test_primary_sql_replica_checked_once_and_bound_to_every_sample(tmp_path, monkeypatch):
    policies = load_policy_set(load_settings({}))
    loaded = []

    def load(target, scenario, *, fixture):
        assert fixture.spec == fleet_spec(135_000)
        _, rows = load_source_replica._source(fixture, None, REGISTRY["etracs_active"])
        dates = [row["ETRAC_ECD"] for row in rows]
        assert dates and all(dates)
        loaded.append(fixture.size)
        return {"master_task_list": 135_000, "econ_aircraft_mapping": 50, "etracs_active": len(dates)}

    def cycle(cfg, policies, stores, cut, empty, *, runtime_limit, progress, options):
        assert progress.state["replica_released_jobs"] == 135_000
        assert cut == CUTOFF
        return {
            "sample": options["sample"],
            "report": {"scope": cfg.scope_key},
            "total_ms": 10,
            "peak_rss_mb": {},
            "window": {},
            "engineering": {},
            "decision_digest": "a" * 64,
        }

    monkeypatch.setattr(benchmark_replica, "_target", lambda: None)
    monkeypatch.setattr(benchmark_replica, "load", load)
    monkeypatch.setattr(benchmark_replica, "SqlConnectionFactory", lambda _: None)
    monkeypatch.setattr(benchmark_replica, "SqlStore", lambda _: None)
    monkeypatch.setattr(benchmark_replica, "_rates", lambda *_: None)
    monkeypatch.setattr(benchmark_replica, "_logins", lambda *_: nullcontext({}))
    monkeypatch.setattr(benchmark_sql, "execute", cycle)
    result = benchmark_sql.measure(
        {
            "workload": "released-135000",
            "size": 50,
            "seed": SEED,
            "solver": "off",
            "max_moves": 0,
            "budget_seconds": None,
            "runtime_limit": 60,
            "policy": {p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)},
            "progress": str(tmp_path / "progress.json"),
        }
    )
    assert loaded == [50]
    assert result["release_window"] == expected_window(135_000)
    assert len(result["samples"]) == 3
    doc = {
        "fleet": "released-135000_50",
        "seed": SEED,
        "fleet_counts": {"aircraft": 50, "all_jobs": 135_000},
        "samples": result["samples"],
    }
    assert benchmark_pipeline._check_scopes(doc, 3)
    for replacement in ("dated-722", "released-120000", "staggered"):
        changed = deepcopy(doc)
        report = changed["samples"][1]["report"]
        report["scope"] = report["scope"].replace("released-135000", replacement)
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            benchmark_pipeline._check_scopes(changed, 3)


def test_incomplete_inventory_rejected_before_sql_seed(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark_replica, "_target", lambda: None)
    monkeypatch.setattr(benchmark_replica, "load", lambda *_a, **_kw: pytest.fail("Unexpected seed"))
    monkeypatch.setattr(fullscale_fixture.FleetSources, "inventory_summary", lambda _: {})
    with (
        pytest.raises(ValueError, match="RELEASE_CENSUS_MISMATCH"),
        benchmark_replica.replica(
            tmp_path, 50, SEED, release={}, dated=True, cs722=True, released_jobs=135_000
        ),
    ):
        pytest.fail("Unexpected setup")


def test_board_observation_is_explicit_and_pipeline_only(tmp_path):
    argv = ["--sizes", "50", "--out", str(tmp_path)]
    default = benchmark._args(["--suite", "pipeline", *argv])
    assert default.observe_board is False
    observed = benchmark._args(
        ["--suite", "pipeline", "--workload", "released-135000", "--observe-board", *argv]
    )
    assert observed.observe_board is True
    assert observed.max_moves is observed.max_repairs is observed.budget_seconds is None
    with pytest.raises(InvalidArguments):
        benchmark._args(["--suite", "production", "--observe-board", *argv])


def test_requested_board_must_be_present_for_each_sample(tmp_path, monkeypatch):
    from pathlib import Path

    from focus.codec import strict_loads

    args = benchmark._args(
        ["--suite", "pipeline", "--sizes", "50", "--out", str(tmp_path), "--observe-board"]
    )
    samples = strict_loads(Path("evidence/30/board_next/control/native.json").read_bytes())["samples"]
    del samples[1]["executable_board"]
    monkeypatch.setattr(benchmark_pipeline, "_measure", lambda *_: {"samples": samples})
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        benchmark_pipeline.run_pipeline(args, 50)
