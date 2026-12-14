"""Exercise the cycle proof and worker boundary without a privileged database."""

from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import Secret, load_settings
from focus.runtime import build_services
from focus.simulation.benchmark_pipeline import _check_steps
from tools import benchmark_cycle as cycle


def _stores(cfg):
    return {
        role: SimpleNamespace(
            factory=SimpleNamespace(
                settings=replace(
                    cfg,
                    sql_host="127.0.0.1",
                    sql_port=16393,
                    sql_database="FOCUS_VERIFY",
                    role="web" if role == "reader" else role,
                    sql_user="trial30_" + str(index) * 32,
                    sql_password=Secret(role + "-test-password"),
                )
            )
        )
        for index, role in enumerate(cycle._ROLE_NAMES)
    }


def test_isolated_role_receives_only_its_credentials(tmp_path, monkeypatch):
    cfg = load_settings({})
    signer = _stores(cfg)["signer"]
    run = Mock(return_value=(0, b'{"ok":true}'))
    monkeypatch.setattr(cycle, "_child", run)
    monkeypatch.setenv("FOCUS_VERIFY_PASSWORD", "admin-test")
    monkeypatch.setenv("FOCUS_SQL_PASSWORD", "unrelated-test-password")
    assert cycle._call(signer, "signer", {"step": cycle._SIGN}, 60, tmp_path, Mock())["ok"]
    args, kwargs = run.call_args
    assert set(kwargs["env"]) == {"HOME", "PATH", "LANG", "FOCUS_ROLE"}
    assert kwargs["env"]["FOCUS_ROLE"] == "signer"
    assert "admin-test" not in str(kwargs) and "unrelated-test-password" not in str(kwargs)
    assert "signer-test-password" not in str((args[1:], kwargs))
    assert args[0]["password"] == "signer-test-password"
    for bad in (
        replace(signer.factory.settings, sql_user="sa"),
        replace(signer.factory.settings, role="app"),
        replace(signer.factory.settings, sql_host="other"),
    ):
        signer.factory.settings = bad
        with pytest.raises(ValueError, match="DISPOSABLE_REPLICA_REQUIRED"):
            cycle._call(signer, "signer", {}, 60, tmp_path, Mock())
    run.assert_called_once()


def test_sql_acquisition_bounds_use_only_the_cut_clock():
    cut = FIXTURE_CLOCK.now()
    server = cut + timedelta(days=48)
    flow = SimpleNamespace(
        request=SimpleNamespace(cutoff=cut),
        store=SimpleNamespace(store=Mock(spec=cycle.SqlStore)),
        before_claim=cut + timedelta(microseconds=120_001),
        after_claim=cut + timedelta(microseconds=132_001),
    )
    step = SimpleNamespace(started_at=server, attempts=1)
    basis = cycle._clock_basis(flow, step)
    assert basis["step_timestamps"] == "SQL_SERVER_UTC"
    assert basis["recorded_start_utc"] == server
    assert basis["cut_to_claim_lower_us"] == 120_001
    assert basis["cut_to_claim_upper_us"] == 132_001
    assert step.started_at == server
    flow.after_claim = cut
    with pytest.raises(ValueError, match="INVALID_ACQUISITION_CLOCK"):
        cycle._clock_basis(flow, step)


def test_cycle_recovery_proof_and_observed_time(tmp_path, monkeypatch):
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    cfg = replace(cfg, scope_key=cfg.scope_key + ":1")
    svc = build_services(cfg)
    # Exercise the actual synthetic pipeline in-process. SQL grants and browser
    # verification are exercised separately, not inferred by this unit test.
    monkeypatch.setattr(cycle, "_stage", lambda *args: None)

    def emulate(store, role, payload, timeout, home, observe):
        assert timeout > 0 and home.is_dir()
        settings = replace(cfg, role=role if role != "reader" else "web")
        clock = cycle._Clock(payload["cutoff"], payload["start"])
        if role == "reader":
            return {
                "peak_rss_mb": 1,
                "inserts": [],
                "data": {"observed_utc": clock.now().isoformat()},
            }
        data = cycle._work(replace(svc, settings=settings, clock=clock), payload)
        return strict_loads(
            canonical_bytes({"peak_rss_mb": cycle.peak_rss_mb(), "inserts": [], "data": data})
        )

    monkeypatch.setattr(cycle, "_call", emulate)
    result = cycle.execute(
        cfg,
        svc.policies,
        _stores(cfg),
        FIXTURE_CLOCK.now(),
        (),
        runtime_limit=120,
        progress=Mock(),
        options={
            "sample": 1,
            "size": 6,
            "max_moves": 0,
            "solver": "off",
            "budget_seconds": None,
        },
    )
    assert result["recovered"] and result["same_key_replay"]["unchanged"]
    assert result["interruption"]["plan_id"] == result["report"]["executable_plan_id"]
    assert len(result["frozen"]["goals_sha"]) == 64
    assert {"store_snapshot", "capture", "verify"} <= result["acquisition_stages_ms"].keys()
    assert result["frozen"]["units"] >= result["frozen"]["goals"] > 0
    assert result["window"] == result["report"]["window"]
    basis = result["clock_basis"]
    before, stamp, after = (
        datetime.fromisoformat(basis[k])
        for k in ("before_claim_utc", "recorded_start_utc", "after_claim_utc")
    )
    assert before <= stamp <= after
    assert basis["recorded_start_utc"] == result["report"]["steps"][0]["started_utc"]
    assert result["engineering"]["within_target"]
    assert result["report"]["engineering"]["within_target"] is None
    assert datetime.fromisoformat(result["plan_and_dashboard_ready_utc"]) <= datetime.fromisoformat(
        result["display"]["observed_utc"]
    )
    assert result["fleet_counts"]["aircraft"] == 6
    assert result["fleet_counts"]["all_jobs"] == 19
    _check_steps(result)
    for stage, field, replacement in (
        ("schedule_forecast", "process", "schedule_executable"),
        ("validate_forecast", "peak_rss_mb", 1),
        ("validate_executable", "cumulative_ms", 0),
        ("validate_executable", "wall_ms", True),
    ):
        timing = result["timings"][stage]
        original = timing[field]
        timing[field] = replacement
        with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
            _check_steps(result)
        timing[field] = original
    signed = result["receipts"][cycle._SIGN]
    altered = {**result["receipts"], cycle._SIGN: {**signed, "units": signed["units"] + 1}}
    flow = SimpleNamespace(services=svc, policy=svc.policies.planning, scope=cfg.scope_key)
    with pytest.raises(ValueError, match="FROZEN_GOALS_MISMATCH"):
        cycle._frozen(flow, altered)
    for purpose in cycle.PURPOSES:
        assert result["paired_input_reuse"] is True
        name = "schedule_" + purpose.lower()
        schedule = result["timings"][name]
        validation = result["timings"]["validate_" + purpose.lower()]
        assert schedule["process"] == validation["process"] == name
        assert abs(validation["cumulative_ms"] - schedule["cumulative_ms"] - validation["wall_ms"]) <= 2
        checks = result["validation"][purpose]
        assert set(checks) == {"candidate", "serialized", "detached", "readback"}
        assert checks["readback"]["checks"]["E_ARTIFACT"] == 1
        assert all(not p["violations"] and not p["required_skips"] for p in checks.values())
    for stage in ("solver", "delay_repair", "neighborhoods"):
        assert result["stages_ms"][stage] >= 0 and result["forecast_stages_ms"][stage] >= 0


def test_source_timer_has_exact_prefix_and_private_atomic_replacement(tmp_path):
    measured = {}
    save = cycle._source_timer(tmp_path, measured)
    assert cycle._interrupted_source(tmp_path, 500) == {}
    for stage in cycle.ACQUISITION_STAGES:
        save(stage, 50)
        # An interrupted write cannot replace the last complete observation.
        (tmp_path / "acquisition.writing").write_bytes(b'{"capture":')
        assert cycle._interrupted_source(tmp_path, 500) == {
            "last_completed_acquisition_stage": stage,
            "acquisition_stages_ms": measured,
        }
    assert not cycle._interrupted_source(tmp_path, sum(measured.values()) - 1)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"admission":1}',
        b'{"capture":1,"admission":1}',
        b'{"capture":true}',
        b'{"capture":-1}',
        b'{"capture":2,"capture":3}',
        b'{"capture":2,"unrelated":"test"}',
        b'{"capture":' + b" " * 1024 + b"2}",
        b'{"capture":',
        b"[]",
    ],
)
def test_source_timer_never_exports_invalid_worker_fields(tmp_path, raw):
    (tmp_path / "acquisition.json").write_bytes(raw)
    assert cycle._interrupted_source(tmp_path, 100) == {}


@pytest.mark.parametrize("timeout", [True, False])
def test_interrupted_source_keeps_completed_intervals_without_claiming_a_plan(
    tmp_path, monkeypatch, timeout
):
    from focus.simulation.benchmark_failures import Progress

    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path / "root")})
    cfg = replace(cfg, scope_key=cfg.scope_key + ":0")
    progress = Progress(tmp_path / "progress.json")

    def interrupted(store, role, payload, seconds, home, observe):
        assert role == "source"
        cycle._source_timer(home, {})("capture", 0)
        observe(64)
        if timeout:
            raise ValueError("BENCHMARK_TIMEOUT")
        return {"error": "ACQUISITION_REJECTED", "peak_rss_mb": 64}

    monkeypatch.setattr(cycle, "_call", interrupted)
    with pytest.raises(ValueError, match="BENCHMARK_TIMEOUT" if timeout else "ACQUISITION_REJECTED"):
        cycle.execute(
            cfg,
            build_services(cfg).policies,
            _stores(cfg),
            FIXTURE_CLOCK.now(),
            (),
            runtime_limit=60,
            progress=progress,
            options={"sample": 0, "size": 50, "max_moves": 0, "solver": "off", "budget_seconds": None},
        )
    state = progress.read()
    assert state["stage"] == "acquire_admit"
    assert state["peak_rss_mb"]["source"] == 64
    assert state["last_completed_acquisition_stage"] == "capture"
    assert state["acquisition_stages_ms"] == {"capture": 0}
    assert "decision_digest" not in state and "fleet_counts" not in state
    if timeout:
        assert "stages_ms" not in state


@pytest.mark.parametrize("role", ["app", "source", "stager", "signer", "reader"])
def test_collection_trial_is_explicit_and_bound_to_worker(monkeypatch, tmp_path, role):
    cfg = load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    settings = _stores(cfg)[role].factory.settings
    monkeypatch.setenv("FOCUS_ROLE", "web" if role == "reader" else role)
    collector = Mock()
    collector.isenabled.return_value = True
    collector.get_threshold.return_value = (700, 10, 10)
    monkeypatch.setattr(cycle, "gc", collector)
    base = {
        "login": settings.sql_user,
        "password": "trial-test-password",
        "role": role,
        "runtime_dir": str(tmp_path),
        "scope": cfg.scope_key + ":test:0",
        "policy_sha": cycle.load_policy_set(cfg).planning.semantic_sha,
        "cutoff": FIXTURE_CLOCK.now().isoformat(),
        "start": 12,
    }
    cycle._services(base.copy())
    for wrong in (True, 70000.0, "70000", None, 70001):
        with pytest.raises(ValueError, match="INVALID_COLLECTION_TRIAL"):
            cycle._services(dict(base, options={"trial_gc": wrong}))
    for enabled, threshold in ((False, 700), (True, 500)):
        collector.isenabled.return_value = enabled
        collector.get_threshold.return_value = (threshold, 10, 10)
        with pytest.raises(ValueError, match="INVALID_COLLECTION_TRIAL"):
            cycle._services(dict(base, options={"trial_gc": 70000}))
    collector.get_threshold.return_value = (700, 10, 10)
    collector.set_threshold.assert_not_called()
    cycle._services(dict(base, options={"trial_gc": 70000}))
    if role == "reader":
        collector.set_threshold.assert_not_called()
    else:
        collector.set_threshold.assert_called_once_with(70000, 10, 10)
