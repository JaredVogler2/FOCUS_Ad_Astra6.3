"""Read only the selected scope, preserve redaction and reject changed evidence."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.cli import main
from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import workforce_cli
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def captured(tmp_path_factory):
    root = tmp_path_factory.mktemp("workforce")
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(root)})
    store = FixtureStore(root / cfg.scenario_id)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    req = AcquireRequest(
        "fixture", cfg.scope_key, FIXTURE_CLOCK.now() - timedelta(minutes=20), "gate-07"
    )
    return cfg, acquire_admit(req, deps)


@pytest.fixture
def call(captured, monkeypatch, capsys):
    cfg, result = captured

    def invoke(*args, exit_code=0, **overrides):
        monkeypatch.setattr(workforce_cli, "load_settings", lambda: replace(cfg, **overrides))
        assert main(["workforce", *args, "--json"]) == exit_code
        out = capsys.readouterr()
        assert not out.err
        assert "DEMO-A1-01" not in out.out
        return strict_loads(out.out.encode())

    return result, invoke


def test_person_reports_only_key_and_authorized_fields(call):
    result, invoke = call
    args = ("person", "--snapshot", result.snapshot_id, "--person")
    record = invoke(*args, "DEMO-A1-01")
    assert record["person"].startswith("PER-")
    assert record["conflicts"] == []
    assert record["pools_deferred"] and record["memberships"] is None
    assert invoke(*args, "missing", exit_code=2)["code"] == "PERSON_NOT_FOUND"
    assert (
        invoke(*args, "DEMO-A1-01", exit_code=3, role="web")["code"] == "FIXTURE_SOURCE_ROLE_REQUIRED"
    )
    assert (
        invoke(*args, "DEMO-A1-01", exit_code=3, scope_key="elsewhere")["code"]
        == "WORKFORCE_UNAVAILABLE"
    )


def test_unavailable_pool_is_not_empty(call):
    result, invoke = call
    args = ("pools", "--snapshot", result.snapshot_id, "--date")
    assert invoke(*args, "2026-10-26", exit_code=3)["code"] == "POOLS_DEFERRED"
    assert invoke(*args, "2026-10-32", exit_code=2)["code"] == "INVALID_ARGUMENTS"


def test_digest_checked_before_inference_report(call, monkeypatch):
    result, invoke = call
    args = ("inference", "--run", result.run_id)
    assert invoke(*args, scope_key="elsewhere", exit_code=3)["code"] == "WORKFORCE_UNAVAILABLE"
    proof = invoke(*args)
    assert proof["digest_verified"] and proof["rows"] == 2
    assert proof["result_sha"] == "755ed9df8a09f952a8eb2dc1aed19cdf0e1c439fc1e04a802bcabbd021547a8c"
    assert proof["by_basis"] == {"LABOR_PLURALITY": 2}
    monkeypatch.setattr(workforce_cli, "readback_sha", lambda rows: "a" * 64)
    assert invoke(*args, exit_code=2)["code"] == "DATASET_HASH_MISMATCH"
    assert invoke("inference", "--run", result.snapshot_id, exit_code=2)["code"] == "INVALID_ARGUMENTS"
