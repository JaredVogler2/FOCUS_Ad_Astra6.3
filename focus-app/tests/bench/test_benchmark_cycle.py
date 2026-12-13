"""Exercise the cycle proof and worker boundary without a privileged database."""

from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import Secret, load_settings
from focus.runtime import build_services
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
        return strict_loads(canonical_bytes({"peak_rss_mb": 1, "inserts": [], "data": data}))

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
    assert result["window"] == result["report"]["window"]
    assert result["engineering"]["within_target"]
    assert result["report"]["engineering"]["within_target"] is None
    assert datetime.fromisoformat(result["plan_and_dashboard_ready_utc"]) <= datetime.fromisoformat(
        result["display"]["observed_utc"]
    )
    assert result["fleet_counts"]["aircraft"] == 6
    assert result["fleet_counts"]["all_jobs"] == 19
    for purpose in cycle.PURPOSES:
        checks = result["validation"][purpose]
        assert set(checks) == {"candidate", "serialized", "detached", "readback"}
        assert checks["readback"]["checks"]["E_ARTIFACT"] == 1
        assert all(not p["violations"] and not p["required_skips"] for p in checks.values())
    for stage in ("solver", "delay_repair", "neighborhoods"):
        assert result["stages_ms"][stage] >= 0 and result["forecast_stages_ms"][stage] >= 0
