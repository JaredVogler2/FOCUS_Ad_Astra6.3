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

from focus.codec import content_sha256, strict_loads
from focus.config import load_settings
from focus.orchestration import PLAN_STEPS
from focus.pipeline_status import step_budgets
from focus.policy import load_policy_set
from focus.simulation import benchmark, benchmark_pipeline
from focus.simulation.benchmark_receipts import read_receipt, validate_receipt, write_receipt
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
    assert detail["requested_options"] == {
        "binary_source": False,
        "observe_board": False,
        "resident_app": False,
    }
    assert detail["stage"] == "prepare_replica" and detail["validity"] is None
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        validate_receipt(detail)


@pytest.mark.parametrize("cleanup_error", [False, True])
def test_setup_once_fresh_scope_each_sample_and_progress_on_failure(
    tmp_path, monkeypatch, cleanup_error
):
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
            if cleanup_error:
                raise ValueError("SQL_UNAVAILABLE")

    def cycle(current, rules, stores, cut, empty, *, runtime_limit, progress, options):
        assert rules is policies and runtime_limit == 60
        assert stores == {} and cut == "2026-10-26T09:40:00Z" and empty == ()
        assert progress.state["sample"] == options["sample"] == len(scopes)
        assert "peak_rss_mb" not in progress.state
        scopes.append(current.scope_key)
        progress(stage="schedule_executable", peak_rss_mb={"scheduler": len(scopes)})
        if len(scopes) == 3:
            raise ValueError("BENCHMARK_TIMEOUT")
        return {
            "total_ms": 1234,
            "peak_rss_mb": {"scheduler": 12},
            "window": {"within_budget": True},
            "engineering": {"within_target": True},
            "decision_digest": "a" * 64,
        }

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
    with pytest.raises(ValueError, match="SQL_UNAVAILABLE" if cleanup_error else "BENCHMARK_TIMEOUT"):
        benchmark_sql.measure(options)
    assert len(starts) == 1 and not starts[0].exists() and cleanup == [True]
    assert scopes == [f"SITE=DEMO;PROGRAM=787:trial:{i}" for i in range(3)]
    last = strict_loads(path.read_bytes())
    assert last["sample"] == 2 and last["stage"] == "schedule_executable"
    assert last["peak_rss_mb"]["scheduler"] == 3
    assert last["sample_failure"] == "BENCHMARK_TIMEOUT"
    assert [entry["sample"] for entry in last["completed_samples"]] == [0, 1]
    assert all(len(e["sample_sha"]) == 64 for e in last["completed_samples"])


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


def test_failure_separates_requested_options_from_confirmed_work(tmp_path):
    from time import perf_counter_ns

    from focus.simulation.benchmark_failures import Progress, write_failure

    args = SimpleNamespace(
        suite="pipeline",
        workload="dated-722",
        engine="python",
        solver="off",
        max_moves=0,
        max_repairs=None,
        budget_seconds=None,
        runtime_limit=900,
        seed=2601027,
        progress=Progress(tmp_path / "progress.json"),
        binary_source=True,
        observe_board=True,
    )
    args.progress(stage="acquire_admit", sample_failure="BENCHMARK_TIMEOUT")
    response = write_failure(
        args,
        50,
        ValueError("SQL_UNAVAILABLE"),
        tmp_path / "test.json",
        perf_counter_ns(),
        load_policy_set(load_settings({})),
    )
    path = Path(response["file"])
    info = strict_loads(path.read_bytes())
    assert info["requested_options"] == {
        "binary_source": True,
        "observe_board": True,
        "resident_app": False,
    }
    assert info["reason"] == "SQL_UNAVAILABLE" and info["validity"] is None
    assert "binary_source" not in info["progress"] and "executable_board" not in info["progress"]
    assert "BENCHMARK_TIMEOUT" in path.with_suffix(".md").read_text()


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
    target = tmp_path / "verified.json"
    write_receipt(doc, target)
    assert target.read_bytes() == Path(path).read_bytes()
    markdown = target.with_suffix(".md").read_text()
    for heading in ("End-to-end timing", "Peak process memory", "Pipeline steps", "Bulk paths"):
        assert heading in markdown
    assert str(doc["samples"][0]["engineering"]["elapsed_seconds"]) in markdown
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
        ("samples.2.timings.display.cumulative_ms", 0),
        ("samples.2.validation.EXECUTABLE.readback.checks.E_INVENTORY", 1),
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


@pytest.mark.parametrize("early", [False, True])
def test_window_can_pass_while_actual_display_misses_target(early):
    # For the same 15-minute gap from cut to display, an earlier producer pull
    # counts against the 900-second target. The finalized SQL window is separate.
    cut = "2026-10-26T09:40:00Z"
    first = "2026-10-26T09:39:59Z" if early else "2026-10-26T09:40:01Z"
    final = "2026-10-26T09:49:00Z"
    observed = "2026-10-26T09:55:00Z"
    window = {
        "data_cut_utc": cut,
        "budget_minutes": 20,
        "target_shift_start_utc": "2026-10-26T10:00:00Z",
        "plan_and_dashboard_ready_utc": final,
        "step_seconds": {"stage_sources": "0.123"},
        "minutes_used": "9.00",
        "within_budget": True,
        "late": False,
    }
    sample = {
        "receipts": {
            "acquire_admit": {"first_pull_utc": first, "cutoff": cut, "stage_sources_seconds": "0.123"},
            "sign_accept_executable": {
                "finalized_at_utc": final,
                "manifest_sha": "a" * 64,
                "plan_id": "x",
            },
            "sign_accept_forecast": {"finalized_at_utc": "2026-10-26T09:52:01Z"},
        },
        "window": window,
        "report": {"window": window, "engineering": {"within_target": None}},
        "fleet_counts": {"aircraft": 50},
        "plan_and_dashboard_ready_utc": final,
        "display": {
            "observed_utc": observed,
            "synthetic": True,
            "plan_id": "x",
            "rows": 50,
            "manifest_sha": "a" * 64,
        },
        "engineering": {
            "first_pull_utc": first,
            "earlier_pull_or_cut_utc": min(first, cut),
            "target_seconds": 900,
            "elapsed_seconds": 901 if early else 900,
            "authorized_display_utc": observed,
            "within_target": not early,
            "display_by_shift_start": True,
            "reason": None,
        },
    }
    benchmark_pipeline._check_timing(sample)
    sample["engineering"]["within_target"] = early
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        benchmark_pipeline._check_timing(sample)


def test_archived_pipeline_and_revision_two_evidence_checks():
    archive = Path(__file__).resolve().parents[2] / "evidence/30/pipeline-1/1/python.json"
    doc = read_receipt(archive)
    assert doc.get("pipeline_revision", 1) == 1
    plan = doc["samples"][0]["receipts"]["schedule_executable"]
    assert plan["objective"]["aircraft_without_finish"] == [1201]
    for change in (
        {"rate_known": 0, "aircraft_without_rate": [1201]},
        {"cost_known": 1, "cost_unknown_by_reason": {}},
        {"unplanned_open_jobs_by_reason": {}},
    ):
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            benchmark_pipeline._check_objective(
                dict(plan, objective=plan["objective"] | change), doc["fleet_counts"], "EXECUTABLE"
            )
    # Extend the archived shape with test doubles for the new fields, in memory
    # only. The original run never observed these facts.
    doc["pipeline_revision"] = 2
    planning = load_policy_set(load_settings({})).planning
    doc["config"].update(optimizer_seed=1, step_budget_seconds=dict(step_budgets(planning)))
    for sample in doc["samples"]:
        signed = sample["receipts"]["sign_accept_executable"]
        sample["frozen"] = {
            "goals_sha": content_sha256("unit-test-frozen-goals"),
            "goals": signed["goals"],
            "units": signed["units"],
        }
        sample["clock_basis"] = {
            "timeline": "SYNTHETIC_CUT_PLUS_MONOTONIC_ELAPSED",
            "step_timestamps": "SQL_SERVER_UTC",
            "recorded_start_utc": sample["report"]["steps"][0]["started_utc"],
            "before_claim_utc": "2026-10-26T09:40:01Z",
            "after_claim_utc": "2026-10-26T09:40:02Z",
            "cut_to_claim_lower_us": 1_000_000,
            "cut_to_claim_upper_us": 2_000_000,
        }
        sample["acquisition_stages_ms"].update(complete=1, store_snapshot=1, verify=1)
        if sample["recovered"]:
            keys = ("report", "receipts", "acceptance", "validation", "outbox_sha", "frozen")
            sample["same_key_replay"]["evidence_sha"] = content_sha256({k: sample[k] for k in keys})
    validate_receipt(doc)
    markdown = "\n".join(benchmark_pipeline.pipeline_report(doc))
    assert "Work and pricing" in markdown and "Source acquisition" in markdown
    assert "1000000 | 2000000" in markdown
    sample = doc["samples"][1]
    for section, key, value in (
        (sample["frozen"], "goals_sha", "a" * 64),
        (sample["frozen"], "units", 0),
        (sample["clock_basis"], "cut_to_claim_upper_us", 1),
        (sample["clock_basis"], "recorded_start_utc", "2026-10-26T09:40:02Z"),
        (sample["acquisition_stages_ms"], "verify", None),
        (doc["config"]["step_budget_seconds"], "acquire_admit", 1),
    ):
        old, section[key] = section[key], value
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            validate_receipt(doc)
        section[key] = old


@pytest.mark.parametrize("board", [True, False])
def test_reused_input_requires_a_new_reconstruction_per_cut(board):
    initial = {"rebuilt": 1, "schedule": 0, "dispatch": 0}
    records = {
        "schedule_executable": initial,
        "schedule_forecast": dict(initial, dispatch=int(board), schedule=1),
    }
    data = {"app_reuse": records, "paired_input_reuse": True}
    if board:
        records["board_dispatch"] = dict(initial, dispatch=1)
        data["executable_board"] = {}
    data["timings"] = {k: {"role": "app"} for k in records}
    benchmark_pipeline._check_app_reuse(data)
    for field in ("schedule_executable", "schedule_forecast"):
        for key, value in (("rebuilt", True), ("schedule", 2), ("dispatch", -1)):
            altered = deepcopy(data)
            altered["app_reuse"][field][key] = value
            with pytest.raises(ValueError):
                benchmark_pipeline._check_app_reuse(altered)
        altered = deepcopy(data)
        altered["timings"][field]["role"] = "reader"
        with pytest.raises(ValueError):
            benchmark_pipeline._check_app_reuse(altered)
