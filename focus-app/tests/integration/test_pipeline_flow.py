"""Cross-role orchestration and crash tests against real synthetic artifacts."""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.sql import SqlError
from focus.orchestration import Pipeline
from focus.pipeline_source import create_request
from focus.runtime import build_services


def setup(tmp_path, key="gate", clock=FIXTURE_CLOCK):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "source"})
    svc = build_services(cfg, clock=clock)
    request = create_request(svc, key, max_moves=0, solver_enabled=False)
    return svc, request


def worker(ctx, role, *, clock=None, **kwargs):
    svc, request = ctx
    return Pipeline(
        replace(svc, settings=replace(svc.settings, role=role), clock=clock or svc.clock),
        request,
        **kwargs,
    )


def progress(ctx, *roles):
    for role in roles:
        result = worker(ctx, role).run_role()
        assert result["status"] == "ok", result


def test_blocked_signer_exits_one(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source")
    result = worker(ctx, "signer").run_role()
    assert result["status"] == "blocked"
    assert result["waiting_for"] == ["stage_readback_executable"]
    assert all(s.attempts == 0 for s in worker(ctx, "app").steps() if s.role == "signer")


def test_upstream_failure_blocks_whole_roles_without_claiming(tmp_path, monkeypatch, capsys):
    from focus.cli import main

    ctx = setup(tmp_path)
    source = worker(ctx, "source")

    def reject(*args):
        raise SqlError("ACQUISITION_REJECTED")

    monkeypatch.setattr("focus.pipeline_source.acquire_step", reject)
    assert source.run_role()["code"] == "ACQUISITION_REJECTED"
    before = source.steps()
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    for role in ("app", "stager", "signer"):
        monkeypatch.setenv("FOCUS_ROLE", role)
        assert main(["pipeline", "--key", ctx[1].key, "--role", role]) == 1
        result = strict_loads(capsys.readouterr().out)
        assert result["status"] == "blocked" and result["code"] == "BLOCKED"
        assert result["waiting_for"] == ["acquire_admit"] and result["completed"] == []
    assert source.steps() == before and not source.events()


def test_forecast_runs_when_executable_invalid(tmp_path, monkeypatch):
    from focus.publication import service

    original = service.prepare_publication

    def invalid(svc, candidate, purpose, **kw):
        if purpose == "EXECUTABLE":
            raise SqlError("FINAL_VALIDATION_FAILED")
        return original(svc, candidate, purpose, **kw)

    monkeypatch.setattr(service, "prepare_publication", invalid)
    ctx = setup(tmp_path)
    progress(ctx, "source")
    app = worker(ctx, "app")
    result = app.run_role()
    assert result["code"] == "EXECUTABLE_INVALID"
    steps = {s.name: s for s in app.steps()}
    assert (
        steps["stage_readback_executable"].status == steps["sign_accept_executable"].status == "blocked"
    )
    assert steps["validate_forecast"].status == "completed"
    progress(ctx, "stager", "signer", "app")
    status = app.status()
    assert status["forecast_plan_id"] and not status["executable_plan_id"]
    assert status["state"] == "failed"


def test_crash_between_accept_and_finalize_recovers(tmp_path, monkeypatch):
    class PowerLoss(BaseException):
        pass

    def crash(point):
        if point == "accept":
            raise PowerLoss

    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager")

    def forbidden(*args, **kwargs):
        pytest.fail("signer loaded the snapshot or reran validation")

    monkeypatch.setattr("focus.data.snapshot_store.Snapshots.get", forbidden)
    monkeypatch.setattr("focus.publication.service.validate_stored", forbidden)
    signer = worker(ctx, "signer", checkpoint=crash, lease_seconds=5)
    with pytest.raises(PowerLoss):
        signer.run_role()
    assert signer.run_role()["code"] == "LEASED"
    assert not ctx[0].repositories.plans.head(ctx[1].scope, "EXECUTABLE")
    takeover = worker(ctx, "signer", clock=FixedClock(FIXTURE_CLOCK.now() + timedelta(seconds=6)))
    assert takeover.run_role()["status"] == "ok"
    sign = takeover.steps()[4]
    assert sign.status == "completed" and sign.attempts == 2
    receipt = strict_loads(sign.receipt)
    assert receipt["recovered_from"] == "READ_MODEL" and receipt["head_version"] == 1
    assert sha256(sign.receipt).hexdigest() == sign.output_sha
    assert takeover.run_role(step="sign_accept_executable")["status"] == "ok"
    assert len([e for e in takeover.events() if e.topic == "plan.accepted"]) == 1


def test_fixture_pipeline_all_roles_accepts_both_plans(tmp_path, monkeypatch):
    from focus.pipeline_cli import command

    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "web")
    args = ["--key", "gate", "--role", "all", "--solver", "off", "--max-moves", "0"]
    result = command(args)
    assert result["status"] == "ok" and result["state"] == "completed", result
    assert result["executable_plan_id"] and result["forecast_plan_id"]
    assert len(result["steps"]) == len(result["outbox"]) == 12
    assert result["engineering"]["within_target"] is None
    assert result["window"]["late"] is False
    assert result["projection_status"] == {
        "EXECUTABLE": "READ_MODEL_VERIFIED",
        "FORECAST": "READ_MODEL_VERIFIED",
    }
    assert result["readiness_gaps"]
    assert all(
        result[k][p] for k in ("objective", "criticality", "search") for p in ("EXECUTABLE", "FORECAST")
    )
    assert all(s["attempts"] == 1 for s in result["steps"])
    assert result["version"] == 36
    assert command(["--status", "--key", "gate"])["outbox"] == result["outbox"]
    assert command(["--key", "gate", "--role", "app"])["code"] == "ROLE_MISMATCH"
    monkeypatch.setenv("FOCUS_ROLE", "app")
    assert (
        command(["--key", "gate", "--role", "app", "--step", "sign_accept_executable"])["code"]
        == "ROLE_MISMATCH"
    )
    assert (
        command(["--key", "gate", "--role", "app", "--solver", "on"])["code"] == "IDEMPOTENCY_CONFLICT"
    )
    assert command(["--key", "gate", "--role", "app"])["replayed"]
    monkeypatch.setenv("FOCUS_ROLE", "source")
    assert command(["--key", "duplicate", "--role", "source"])["code"] == "SHIFT_ALREADY_PLANNED"
    assert command(["--key", "gate", "--role", "source"])["replayed"]


def test_competing_pipelines_serialize(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    flows = [worker(setup(tmp_path, k), "source") for k in ("one", "two")]

    def start(flow):
        try:
            return flow.ensure_pipeline()
        except SqlError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(start, flows))
    assert results.count(False) == results.count("CONTENDED") == 1
    active = flows[results.index(False)]
    assert active.store.active(active.scope) == active.request


def test_late_risk_event_at_t_minus_5_and_missing_outbox_reconcile(tmp_path):
    ctx = setup(tmp_path, clock=FixedClock(FIXTURE_CLOCK.now() - timedelta(minutes=20)))
    progress(ctx, "source")
    app = worker(ctx, "app")
    assert not app.late_risk_check()
    on_time = worker(ctx, "app", clock=FixedClock(ctx[1].shift_start - timedelta(minutes=5)))
    assert on_time.late_risk_check()
    assert not on_time.late_risk_check()
    assert len([e for e in app.events() if e.topic == "pipeline.late_risk"]) == 1
    previous = next(e for e in app.events() if e.topic == "step.completed")
    with app.store.store.transaction("pipelines:" + app.scope) as tx:
        del tx["outbox"][previous.key]
    assert app.reconcile_outbox() == 1
    assert app.reconcile_outbox() == 0
    assert previous in app.events()


def test_accepted_not_finalized_is_not_published(tmp_path, monkeypatch):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager")
    plans = ctx[0].repositories.plans

    def fail(*args, **kwargs):
        raise SqlError("READ_MODEL_MISMATCH", 51617)

    monkeypatch.setattr(plans, "finalize", fail)
    signer = worker(ctx, "signer")
    for attempt in range(1, 4):
        result = signer.run_role(step="sign_accept_executable")
        assert result["code"] == ("EXHAUSTED" if attempt == 3 else "READ_MODEL_MISMATCH")
        assert not plans.head(ctx[1].scope, "EXECUTABLE")
        assert not signer.status()["executable_plan_id"]
        assert signer.status()["window"]["late"] is None
        assert not any(e.topic == "plan.accepted" for e in signer.events())
    assert signer.steps()[4].status == "failed"
    assert signer.steps()[5].status == "blocked"
    assert signer.steps()[6].status == "pending"


def test_project_rehash_detects_tampered_row(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager", "signer")
    app = worker(ctx, "app")
    pid = app.status()["executable_plan_id"]
    with app.store.store.transaction("publication:" + app.scope) as state:
        state["models"][pid]["rows"]["PlanAssignment"][0]["CrewSize"] += 1
    assert app.run_role(step="project_executable")["code"] == "READ_MODEL_MISMATCH"
    assert app.status()["engineering"]["reason"] == "DISPLAY_NOT_VERIFIED"
    assert app.status()["projection_status"]["EXECUTABLE"] == "DISPLAY_NOT_VERIFIED"


def test_forecast_refusal_preserves_executable_and_goals(tmp_path, monkeypatch):
    from focus.publication import service

    ctx = setup(tmp_path)
    progress(ctx, "source", "app", "stager", "signer")
    app = worker(ctx, "app")
    prior = app.store.store.get("publication:" + app.scope)

    def invalid(*args, **kw):
        raise SqlError("FINAL_VALIDATION_FAILED")

    monkeypatch.setattr(service, "prepare_publication", invalid)
    assert app.run_role()["code"] == "FORECAST_INVALID"
    progress(ctx, "retention")
    status = app.status()
    assert status["state"] == "failed" and not status["forecast_plan_id"]
    assert status["projection_status"]["EXECUTABLE"] == "READ_MODEL_VERIFIED"
    after = app.store.store.get("publication:" + app.scope)
    assert status["executable_plan_id"] and prior["goals"]
    for key in ("heads", "history", "models", "goals", "goals_sha", "stages"):
        assert after[key] == prior[key]
    for key, receipt in prior["receipts"].items():
        assert after["receipts"][key] == receipt
