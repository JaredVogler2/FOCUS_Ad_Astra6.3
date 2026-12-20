"""A failed cycle must never look like a checked display or affect the next trial."""

from dataclasses import replace
from importlib import import_module
from types import SimpleNamespace

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.scale_fixture import SEED
from focus.policy import load_policy_set
from focus.simulation.benchmark_failures import config
from focus.simulation.benchmark_receipts import experiment
from tools import benchmark_replica

study = import_module("evidence.30.released_fleet.extended")
observer = import_module("evidence.30.released_fleet.observe_source")


def test_unchanged_effort_and_single_cold_scope():
    cfg = load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    policy = load_policy_set(cfg).planning
    terms = config(SimpleNamespace(**study.OPTIONS), policy)
    assert experiment(policy, terms)["mode"] == "POLICY_DEFAULTS"
    assert terms["max_moves"] == 400 and terms["max_repairs"] == 20
    assert terms["budget_seconds"] == {"EXECUTABLE": 30, "FORECAST": 30}
    assert study.LIMIT > 1200
    with study.fixed_scope():
        current = benchmark_replica.replace(
            cfg, scope_key=f"{cfg.scope_key}:released-135000-50-{SEED}:{'a' * 32}:0"
        )
        assert current.scope_key.endswith("b4621f0ca9bb4518a4cf03d17b18d722:0")
    assert benchmark_replica.replace is replace
    for tag in ("released-120000-50", "released-135000-5", "released-135000-51"):
        with pytest.raises(ValueError, match="UNSUPPORTED_FIXTURE_SCOPE"), study.fixed_scope():
            benchmark_replica.replace(cfg, scope_key=f"{cfg.scope_key}:{tag}-{SEED}:{'a' * 32}:0")


def test_routes_leave_operational_processes_isolated_and_do_not_log_requests(tmp_path, monkeypatch):
    cycle = study.cycle

    def launch(*args, module, env):
        return module

    def call(store, role, payload):
        if payload.get("failure"):
            return {"error": "TIMEOUT"}
        return {"data": {"observed_pull": {"feeds": {}}} if role == "source" else {"observed_utc": "t"}}

    monkeypatch.setattr(cycle, "_child", launch)
    monkeypatch.setattr(cycle, "_call", call)
    with study.observe(tmp_path):
        for role, step, expected in (
            ("reader", "display", "evidence.30.board_time.compare"),
            ("reader", "board_display", "evidence.30.board_time.compare"),
            ("source", "acquire_admit", "evidence.30.released_fleet.observe_source"),
            ("app", "schedule_forecast", "tools.benchmark_cycle"),
            ("signer", "sign_accept_executable", "tools.benchmark_cycle"),
            ("stager", "stage_readback_forecast", "tools.benchmark_cycle"),
        ):
            payload = {"role": role, "step": step, "password": "do-not-copy"}
            assert (
                cycle._child(payload, tmp_path, None, None, module="tools.benchmark_cycle", env={})
                == expected
            )
            assert "error" in cycle._call(None, role, dict(payload, failure=True))
            result = cycle._call(None, role, payload)
            assert "observed_pull" not in result["data"]
        with pytest.raises(FileExistsError):
            cycle._call(None, "reader", {"step": "display"})
    assert cycle._child is launch and cycle._call is call
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "board_display.json",
        "display.json",
        "pull.json",
    ]
    for file in tmp_path.iterdir():
        assert b"do-not-copy" not in file.read_bytes()
        assert not strict_loads(file.read_bytes()).get("verified_cycle")


@pytest.mark.parametrize("count,expected", [(45, 135000), (46, 134999), (46, 135000)])
def test_pull_counts_are_observed_only_after_the_authorized_write(monkeypatch, count, expected):
    recorded = []

    def put(repo, ds, data, **kwargs):
        recorded.append(ds.name)
        return ds.name

    def sample():
        for n in range(count):
            ds = SimpleNamespace(
                name=("master_task_list" if not n else str(n)),
                rows_captured=expected,
                receipt_status="ROWS",
                query_sha="a" * 64,
                schema_sha="b" * 64,
                content_sha="c" * 64,
            )
            assert observer.Sources.put_dataset(None, ds, b"secret-row", receipt=b"secret") == ds.name
        services = SimpleNamespace(settings=SimpleNamespace(mode="fixture", role="source"))
        measured = study.cycle._source(services, {"first_pull_utc": "t"}, 50)["observed_pull"]
        assert (
            len(measured["feeds"]) == 46
            and measured["first_pull_utc"] == "t"
            and "secret" not in str(measured)
        )

    monkeypatch.setattr(study.cycle, "_main", sample)
    monkeypatch.setattr(study.cycle, "_source", lambda *a: {})
    monkeypatch.setattr(observer.Sources, "put_dataset", put)
    if count == 46 and expected == 135000:
        observer.worker()
    else:
        with pytest.raises(ValueError):
            observer.worker()
    assert len(recorded) == count and observer.Sources.put_dataset is put
