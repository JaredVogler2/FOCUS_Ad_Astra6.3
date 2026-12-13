"""A failed cut still needs its alert even if evaluation already started."""

from dataclasses import replace
from datetime import timedelta

from focus.cli import main
from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.sql import SqlError
from focus.orchestration import Pipeline
from focus.pipeline_source import create_request
from focus.runtime import build_services


def failed_attempt(tmp_path, monkeypatch):
    svc = build_services(load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "source"}))
    req = create_request(svc, "missed")
    flow = Pipeline(svc, req)

    def reject(*args):
        raise SqlError("ACQUISITION_REJECTED")

    with monkeypatch.context() as m:
        m.setattr("focus.pipeline_source.acquire_step", reject)
        assert flow.run_role()["code"] == "ACQUISITION_REJECTED"
    assert Pipeline(as_role(svc, "retention"), req).run_role()["status"] == "ok"
    assert flow.store.active(flow.scope) is None
    return svc, req


def as_role(svc, role):
    return replace(svc, settings=replace(svc.settings, role=role))


def test_alert_during_intake_and_after_failed_intake(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("FOCUS_ROLE", "app")

    def poll(*extra):
        assert main(["pipeline", "--late-risk-check", *extra]) == 0
        return strict_loads(capsys.readouterr().out)

    assert poll("--key", "missed")["target_found"] is False
    svc, req = failed_attempt(tmp_path, monkeypatch)
    evaluator = as_role(svc, "evaluator")
    evaluation = create_request(evaluator, "observations", part="evaluate")
    current = Pipeline(evaluator, evaluation)
    current.ensure_pipeline()
    assert current.store.active(req.scope) == evaluation
    now = FIXTURE_CLOCK.now()
    assert current.store.alert_target(req.scope, now, now + timedelta(minutes=5)) == req
    assert (
        current.store.alert_target(req.scope, now + timedelta(seconds=1), now + timedelta(minutes=5))
        is None
    )
    assert current.store.alert_target("other", now, now) is None
    assert poll()["inserted"]
    assert not poll("--key", "missed")["inserted"]
    assert [e.topic for e in Pipeline(svc, req).events() if e.topic != "step.completed"] == [
        "pipeline.late_risk"
    ]
    assert not current.events()


def test_old_failure_does_not_alert_after_recovered_shift(tmp_path, monkeypatch):
    svc, req = failed_attempt(tmp_path, monkeypatch)
    recovery = create_request(svc, "new-cut", max_moves=0, solver_enabled=False)
    for role in ("source", "app", "stager", "signer"):
        assert Pipeline(as_role(svc, role), recovery).run_role()["status"] == "ok"
    assert Pipeline(svc, req).ensure_pipeline()
    assert not Pipeline(as_role(svc, "app"), req).late_risk_check()
