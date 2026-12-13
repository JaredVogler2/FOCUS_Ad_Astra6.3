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
from focus.ids import PersonKey
from focus.policy import load_policy_set


def _capture(tmp_path_factory, cutoff):
    root = tmp_path_factory.mktemp("workforce")
    cfg = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(root)})
    store = FixtureStore(root / cfg.scenario_id)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    req = AcquireRequest("fixture", cfg.scope_key, cutoff, "workforce-calendar")
    result = acquire_admit(req, deps)
    assert result.status == "COMPLETE" and result.snapshot_id
    return cfg, result


@pytest.fixture(scope="module")
def captured(tmp_path_factory):
    return _capture(tmp_path_factory, FIXTURE_CLOCK.now() - timedelta(minutes=20))


@pytest.fixture(scope="module")
def at_start(tmp_path_factory):
    return _capture(tmp_path_factory, FIXTURE_CLOCK.now())


def _call(acquired, monkeypatch, capsys):
    cfg, result = acquired

    def invoke(*args, exit_code=0, **overrides):
        monkeypatch.setattr(workforce_cli, "load_settings", lambda: replace(cfg, **overrides))
        assert main(["workforce", *args, "--json"]) == exit_code
        out = capsys.readouterr()
        assert not out.err
        for raw in ("DEMO-A", "DEMO-B", "DEMO-Q", "VIRTUAL-", "demo-leave", '"P1"', '"P2"'):
            assert raw not in out.out
        return strict_loads(out.out.encode())

    return result, invoke


@pytest.fixture
def call(captured, monkeypatch, capsys):
    return _call(captured, monkeypatch, capsys)


def test_person_reports_only_key_and_authorized_fields(call):
    result, invoke = call
    args = ("person", "--snapshot", result.snapshot_id, "--person")
    record = invoke(*args, "DEMO-A1-01")
    assert record["person"].startswith("PER-")
    assert record["conflicts"] == []
    assert not record["pools_deferred"] and record["exclusions"] == []
    assert record["team_authority"]["effective_basis"] == "EFFECTIVE_ASSIGNMENT"
    assert len(record["memberships"]) == 21
    first = record["memberships"][0]
    assert first["shift_id"] == "DEMO:2026-10-26:S1" and first["team"] == "PROD-A"
    assert first["how"] == "ASSIGNED" and first["basis"] == "SCHEDULED_ROSTER"
    assert not first["admitted_presence"]
    assert first["executable"] and first["forecast"] and first["scenario"]
    assert (first["regular_cap"], first["ot_cap"]) == (430, 0)
    assert record["memberships"][-1]["date"] == "2026-11-15"
    assert invoke(*args, "missing", exit_code=2)["code"] == "PERSON_NOT_FOUND"
    assert (
        invoke(*args, "DEMO-A1-01", exit_code=3, role="web")["code"] == "FIXTURE_SOURCE_ROLE_REQUIRED"
    )
    assert (
        invoke(*args, "DEMO-A1-01", exit_code=3, scope_key="elsewhere")["code"]
        == "WORKFORCE_UNAVAILABLE"
    )


def test_historical_snapshot_without_pools_remains_deferred():
    person = PersonKey("DEMO-A1-01", "fixture-demo")
    sections = {
        "workforce": {
            "by_native": [(person.namespace, person.native_id, person.id)],
            "base_conflicts": {},
        }
    }
    record = workforce_cli._person("historical", sections, person.native_id)
    assert record["pools_deferred"] and record["memberships"] is None
    assert record["team_authority"] is None and record["exclusions"] is None
    assert workforce_cli._pools("historical", sections, None, None)["code"] == "POOLS_DEFERRED"


def test_pre_shift_roster_caps_and_previous_night_are_visible(call):
    result, invoke = call
    args = ("pools", "--snapshot", result.snapshot_id, "--team", "PROD-A", "--date")
    first, second, third = invoke(*args, "2026-10-26")["pools"]
    assert [r["shift"] for r in (first, second, third)] == [1, 2, 3]
    assert first["basis"] == "ROSTER" and first["excluded"] == []
    assert first["n"] == second["n"] == {"EXECUTABLE": 8, "FORECAST": 8, "SCENARIO": 8}
    assert set(first["cap"].values()) == {6} and not first["unknown_availability"]
    assert set(third["n"].values()) == {3} and set(third["cap"].values()) == {2}
    (night,) = invoke(*args, "2026-10-25")["pools"]
    assert night["shift_id"] == "DEMO:2026-10-25:S3"
    assert invoke(*args, "2026-11-16")["pools"] == []
    for invalid in ("2026-10-32", "20261026", ""):
        assert invoke(*args, invalid, exit_code=2)["code"] == "INVALID_ARGUMENTS"


def test_assignment_and_inference_do_not_create_false_presence(call):
    result, invoke = call
    args = ("person", "--snapshot", result.snapshot_id, "--person")
    early = invoke(*args, "DEMO-A1-03")
    # The absent mark arrives only at shift start. The pre-shift run sees assignment.
    assert early["memberships"][0]["executable"] and not early["memberships"][0]["admitted_presence"]
    inference = invoke(*args, "P1")
    assert (
        inference["memberships"] == []
        and inference["team_authority"]["effective_basis"] == "INFERRED_NOMINAL"
    )
    virtual = invoke(*args, "VIRTUAL-MHE-S3-01")
    assert virtual["team_authority"] is None
    assert all(
        m["forecast"]
        and m["scenario"]
        and not m["executable"]
        and not m["admitted_presence"]
        and m["ot_cap"] == 0
        and m["regular_cap"] == 340
        for m in virtual["memberships"]
    )
    assert len(virtual["memberships"]) == 22


def test_shift_start_attendance_and_leave_are_explained_by_shift(at_start, monkeypatch, capsys):
    result, invoke = _call(at_start, monkeypatch, capsys)
    person = ("person", "--snapshot", result.snapshot_id, "--person")
    present = invoke(*person, "DEMO-A1-01")["memberships"][0]
    assert present["basis"] == "ATTENDANCE_CONFIRMED" and present["admitted_presence"]
    for day, native, reason in (
        ("2026-10-26", "DEMO-A1-03", "ABSENT"),
        ("2026-10-28", "DEMO-A1-06", "LEAVE"),
    ):
        report = invoke(*person, native)
        (excluded,) = report["exclusions"]
        assert excluded["reason"] == reason and excluded["date"] == day
        assert len(report["memberships"]) == 20
        assert all(m["shift_id"] != excluded["shift_id"] for m in report["memberships"])
        pools = invoke("pools", "--snapshot", result.snapshot_id, "--team", "PROD-A", "--date", day)
        first = pools["pools"][0]
        assert first["pool_id"] == excluded["pool_id"]
        assert first["excluded"] == [{"person": report["person"], "reason": reason}]
        assert first["n"]["EXECUTABLE"] == 7 and first["cap"]["EXECUTABLE"] == 5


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
