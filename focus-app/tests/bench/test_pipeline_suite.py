"""Receipt and isolation tests for three real SQL cycles of one synthetic fleet."""

from __future__ import annotations

import os
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from statistics import median
from types import SimpleNamespace

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.orchestration import PLAN_STEPS
from focus.policy import load_policy_set
from focus.simulation import benchmark, benchmark_pipeline
from focus.simulation.benchmark_receipts import read_receipt, validate_receipt
from tools import benchmark_sql


def _run(tmp_path):
    return benchmark.benchmark(
        ["--suite", "pipeline", "--sizes", "1", "--max-moves", "0", "--out", str(tmp_path)]
    )


def test_non_disposable_rejected_without_a_passing_receipt(tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_ROLE", "app")
    monkeypatch.setenv("FOCUS_MODE", "fixture")
    monkeypatch.delenv("FOCUS_CONTRACT_SQL", raising=False)
    monkeypatch.setenv("FOCUS_VERIFY_PASSWORD", "test-credential")
    response = _run(tmp_path)
    assert response["status"] == "invalid"
    assert response["reason"] == "DISPOSABLE_REPLICA_REQUIRED"
    assert not (tmp_path / "1/python.json").exists()
    failure = Path(response["reports"][0]["file"])
    assert failure.name == "python.failure.json"
    raw = failure.read_bytes()
    assert b"test-credential" not in raw
    detail = strict_loads(raw)
    assert detail["stage"] == "prepare_replica" and detail["validity"] is None
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(detail)


def test_setup_once_fresh_scope_each_sample_and_progress_on_failure(tmp_path, monkeypatch):
    cfg = load_settings({"FOCUS_SCOPE_KEY": "SITE=DEMO;PROGRAM=787:trial:0"})
    policies = load_policy_set(cfg)
    starts = []
    scopes = []
    cleanup = []

    @contextmanager
    def setup(root, size, seed):
        assert size == 1 and seed == 101
        starts.append(root)
        try:
            yield cfg, policies, {}, "2026-10-26T09:40:00Z", ()
        finally:
            cleanup.append(True)

    def cycle(current, rules, stores, cut, empty, *, runtime_limit, progress, options):
        assert rules is policies and runtime_limit == 60
        assert stores == {} and cut == "2026-10-26T09:40:00Z" and empty == ()
        assert progress.state["sample"] == options["sample"] == len(scopes)
        assert "peak_rss_mb" not in progress.state
        scopes.append(current.scope_key)
        progress(stage="schedule_executable", peak_rss_mb={"scheduler": len(scopes)})
        if len(scopes) == 3:
            raise ValueError("BENCHMARK_TIMEOUT")
        return {}

    monkeypatch.setattr(benchmark_sql, "replica", setup)
    monkeypatch.setattr(benchmark_sql, "execute", cycle)
    path = tmp_path / "progress.json"
    options = {
        "size": 1,
        "seed": 101,
        "solver": "off",
        "max_moves": 0,
        "budget_seconds": None,
        "runtime_limit": 60,
        "policy": {p.policy_key: p.semantic_sha for p in (policies.planning, policies.grading)},
        "progress": str(path),
    }
    with pytest.raises(ValueError, match="BENCHMARK_TIMEOUT"):
        benchmark_sql.measure(options)
    assert len(starts) == 1 and not starts[0].exists() and cleanup == [True]
    assert scopes == [f"SITE=DEMO;PROGRAM=787:trial:{i}" for i in range(3)]
    last = strict_loads(path.read_bytes())
    assert last["sample"] == 2 and last["stage"] == "schedule_executable"
    assert last["peak_rss_mb"]["scheduler"] == 3


def test_setup_uses_dedicated_installer_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FOCUS_SQL_PASSWORD", "unrelated")
    monkeypatch.setenv("FOCUS_VERIFY_PASSWORD", "installer")
    monkeypatch.setenv("FOCUS_SQL_HOST", "other")
    monkeypatch.setenv("FOCUS_ROLE", "app")
    monkeypatch.setenv("FOCUS_MODE", "fixture")

    def launch(argv, **kwargs):
        assert argv[-2:] == ["-m", "tools.benchmark_sql"]
        assert kwargs["env"]["FOCUS_VERIFY_PASSWORD"] == "installer"
        assert "FOCUS_SQL_PASSWORD" not in kwargs["env"] and "FOCUS_SQL_HOST" not in kwargs["env"]
        assert b"installer" not in kwargs["input"] and "installer" not in str(argv)
        return SimpleNamespace(returncode=-9, stdout=b"")

    # Only the installer invocation is under test. Leave git provenance, policy
    # detection and the surrounding benchmark failure recorder untouched.
    monkeypatch.setattr(benchmark_pipeline, "subprocess", SimpleNamespace(run=launch))
    response = _run(tmp_path)
    assert response["reason"] == "BENCHMARK_SIGNAL_9"
    raw = Path(response["reports"][0]["file"]).read_bytes()
    assert b"installer" not in raw and b"unrelated" not in raw


def test_rollup_distinguishes_server_time_and_wall_with_interrupted_signer():
    samples = []
    for i, ms in enumerate((25, 10, 40)):
        timings = {spec.name: {"wall_ms": ms + 1} for spec in PLAN_STEPS}
        if i == 1:
            timings["interrupted_signer"] = {"wall_ms": 100}
        samples.append(
            {
                "sample": i,
                "report": {"steps": [{"name": s.name, "duration_ms": ms} for s in PLAN_STEPS]},
                "timings": timings,
                "recovered": i == 1,
                "peak_rss_mb": {"scheduler": 10, "stager": 20, "signer": ms, "web": 12},
                "engineering": {"within_target": i != 2, "display_by_shift_start": True},
                "window": {"within_budget": True, "late": False, "over_step_budget": []},
                "receipts": {
                    "schedule_executable": {"search": {"flags": []}},
                    "schedule_forecast": {"search": {"flags": []}},
                },
                "table_inserts": {"acquire_admit": [{"elapsed_ns": 100_000_001}]},
            }
        )
    rollup = benchmark_pipeline._aggregate(samples)
    step = "sign_accept_executable"
    assert rollup["step_ms"][step] == {"median": 25, "max": 40}
    assert rollup["step_wall_ms"][step] == {"median": 41, "max": 111}
    assert rollup["step_wall_ms"]["acquire_admit"] == {"median": 26, "max": 41}
    assert rollup["peak_rss_mb"]["signer"] == 40
    assert [r["seconds"] for r in rollup["table_inserts"]] == ["0.100000001"] * 3
    assert rollup["performance_defects"] == [{"sample": 2, "flags": ["DISPLAY_OVER_TARGET"]}]
    assert not rollup["all_displays_on_time"]


@pytest.mark.sqlserver
@pytest.mark.skipif(
    not os.environ.get("FOCUS_SQL_BENCHMARK_RECEIPT") and os.environ.get("FOCUS_BENCHMARK_SQL") != "1",
    reason="set FOCUS_BENCHMARK_SQL=1 on a fresh replica or point FOCUS_SQL_BENCHMARK_RECEIPT at measured SQL output",
)
def test_window_measured_to_finalize(tmp_path):
    path = os.environ.get("FOCUS_SQL_BENCHMARK_RECEIPT")
    if not path:
        response = _run(tmp_path)
        assert response["status"] == "ok", response
        path = response["reports"][0]["file"]
    doc = read_receipt(Path(path))
    assert doc["suite"] == "pipeline" and doc["synthetic"]
    samples = doc["samples"]
    assert [s["recovered"] for s in samples] == [False, True, False]
    assert samples[1]["same_key_replay"]["unchanged"]
    assert len({s["report"]["scope"] for s in samples}) == 3
    for sample in samples:
        window, engineering = sample["window"], sample["engineering"]
        final = sample["receipts"]["sign_accept_executable"]["finalized_at_utc"]
        assert window["plan_and_dashboard_ready_utc"] == final
        assert datetime.fromisoformat(engineering["authorized_display_utc"]) >= datetime.fromisoformat(
            final
        )
        rows = [r for r in doc["table_inserts"] if r["sample"] == sample["sample"]]
        assert {"focus.SnapshotJob", "focus.PlanAssignment", "focus.PlanDuty"} <= {
            r["table"] for r in rows
        }
        for row in rows:
            assert Decimal(row["seconds"]) * 1_000_000_000 == row["elapsed_ns"]
            if row["rows"]:
                assert row["batches"] > 0 and Decimal(row["rows_per_second"]) > 0
    for spec in PLAN_STEPS:
        observed = [
            r["duration_ms"] for s in samples for r in s["report"]["steps"] if r["name"] == spec.name
        ]
        assert doc["step_ms"][spec.name] == {"median": median(observed), "max": max(observed)}
    for endpoint, value in (
        ("engineering.within_target", None),
        ("window.plan_and_dashboard_ready_utc", None),
        ("step_ms.schedule_forecast.max", -1),
        ("samples.1.same_key_replay.unchanged", False),
        ("samples.0.validation.FORECAST.detached.required_skips", 1),
        ("samples.0.receipts.schedule_executable.jobs", 1),
        ("samples.2.display.rows", 0),
        ("samples.2.table_inserts.sign_accept_executable", []),
    ):
        bad = deepcopy(doc)
        item = bad
        *keys, field = endpoint.split(".")
        for name in keys:
            item = item[int(name)] if isinstance(item, list) else item[name]
        item[field] = value
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(bad)
