"""End-to-end test using the loaded synthetic SQL replica and separate principals."""

import os
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.runtime_store import Pipelines, RuntimeRepositories, StepDefinition
from focus.economics.rate_table_store import RateTableStore
from focus.orchestration import Pipeline
from focus.pipeline_source import create_request
from focus.runtime import build_services
from tests.integration.test_economics_admission import _replica_empty_receipt
from tests.integration.test_rate_table_sql import _load
from tests.sql.test_pipeline_grants import principals  # noqa: F401

_CUT_STEPS = (
    StepDefinition("acquire_admit", 1, "source"),
    StepDefinition("sign_accept_executable", 2, "signer", ("acquire_admit",)),
)


def _failed_cut(stores, request):
    """A terminal source refusal leaves no executable plan for this key."""
    repo = Pipelines(stores["source"])
    assert not repo.ensure(request, _CUT_STEPS)
    lease = repo.claim(
        request.scope,
        request.pipeline_id,
        _CUT_STEPS[0],
        role="source",
        owner="cut",
        expected_version=1,
        lease_seconds=60,
        max_attempts=3,
    )
    repo.fail(lease, "ACQUISITION_REJECTED", retryable=False, max_attempts=3)
    assert repo.active(request.scope) is None


def _replica_roles(_disposable, principals, tmp_path):  # noqa: F811
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)})
    scope = cfg.scope_key + ":" + uuid4().hex
    settings = replace(cfg, scope_key=scope)
    rates = RateTableStore(_disposable)
    table = _load(rates, scope)
    rates.activate(scope, table.rate_table_id, 0, "D-31")
    path = _replica_empty_receipt(_disposable, settings, tmp_path / "stage.json")
    # Source reads stream through an independent SNAPSHOT connection.
    # Scope that connection to exactly the same principal as its writes.
    source = principals["source"]
    factory = source.factory

    def scoped_reader():
        connection = factory.connect_reader()
        try:
            with connection.cursor() as cur:
                cur.execute(f"EXECUTE AS USER = '{source.user}'")
                cur.execute("SELECT IS_ROLEMEMBER('focus_source_worker'),USER_NAME()")
                assert cur.fetchone() == (1, source.user)
        except BaseException:
            connection.close()
            raise
        return connection

    source.factory = SimpleNamespace(
        settings=factory.settings, connect=factory.connect, connect_reader=scoped_reader
    )
    roles = {
        name: build_services(replace(settings, role=name), repositories=RuntimeRepositories(store))
        for name, store in principals.items()
        if name in {"source", "app", "stager", "signer", "retention", "evaluator", "gridiron"}
    }
    return scope, roles, path


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_sql_pipeline_with_each_role(_disposable, principals, tmp_path):  # noqa: F811
    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "sql-shift", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    pid = request.pipeline_id
    failed = create_request(roles["source"], "first-cut-failed", stage_receipt=path)
    _failed_cut(principals, failed)
    for name in ("source", "app", "stager", "signer", "app", "stager", "signer", "app", "retention"):
        if name != "source":
            request = Pipelines(principals[name]).request(scope, pid)
        flow = Pipeline(roles[name], request)
        result = flow.run_role()
        assert result["status"] == "ok", (
            name,
            result,
            [(s.name, s.status, s.error_code) for s in flow.steps()],
        )
    report = Pipelines(principals["reader"]).status(scope, pid)
    assert report["state"] == "completed" and len(report["outbox"]) == 12
    assert report["executable_plan_id"] and report["forecast_plan_id"]
    assert len([e for e in flow.events() if e.topic == "plan.accepted"]) == 2
    receipts = {s.name: strict_loads(s.receipt) for s in flow.steps()}
    for purpose in ("executable", "forecast"):
        assert receipts["project_" + purpose]["verified"]
        assert receipts["validate_" + purpose]["required_skips"] == 0
        assert receipts["validate_" + purpose]["violations"] == 0
    assert receipts["acquire_admit"]["census"]["lines"] == 6
    assert receipts["sign_accept_forecast"]["delivery_observations"] == 6
    from focus.data.sql import SqlError

    duplicate = create_request(roles["source"], "other-trigger", stage_receipt=path)
    assert Pipelines(principals["source"]).ensure(failed, _CUT_STEPS)
    with pytest.raises(SqlError, match="SHIFT_ALREADY_PLANNED"):
        Pipeline(roles["source"], duplicate).ensure_pipeline()
    assert Pipelines(principals["source"]).request(scope, duplicate.pipeline_id) is None
    evaluation = create_request(roles["evaluator"], "sql-evaluate", part="evaluate")
    for name in ("evaluator", "gridiron"):
        result = Pipeline(roles[name], evaluation).run_role()
        assert result["status"] == "ok", (name, result)
    assert result["state"] == "completed"
    # Even a dispatcher still polling the first, failed key sees the
    # replacement plan for that exact shift through committed history.
    alerts = Pipelines(principals["app"])
    assert not alerts.late_risk(scope, failed.pipeline_id)
    assert not alerts.outbox_for(scope, failed.pipeline_id)
    # A failed cut for a different date must still warn once.
    tomorrow = timedelta(days=1)
    following = create_request(roles["source"], "following-shift", cutoff=failed.cutoff + tomorrow)
    _failed_cut(principals, following)
    start = following.shift_start
    assert alerts.alert_target(scope, start - timedelta(minutes=5), start) == following
    assert (
        alerts.alert_target(scope, start + timedelta(microseconds=1), start + timedelta(minutes=5))
        is None
    )
    assert alerts.late_risk(scope, following.pipeline_id)
    assert not alerts.late_risk(scope, following.pipeline_id)
    assert [e.topic for e in alerts.outbox_for(scope, following.pipeline_id)] == ["pipeline.late_risk"]


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_terminal_signer_reconciles_committed_head(_disposable, principals, tmp_path, monkeypatch):  # noqa: F811
    """No fourth signing after the last owner's crash between finalize and complete."""

    class Crash(BaseException):
        pass

    scope, roles, path = _replica_roles(_disposable, principals, tmp_path)
    request = create_request(
        roles["source"], "sql-last-owner", stage_receipt=path, max_moves=0, solver_enabled=False
    )
    pid = request.pipeline_id
    for name in ("source", "app", "stager"):
        result = Pipeline(roles[name], request).run_role()
        assert result["status"] == "ok", result

    def crash(point):
        if point == "finalize":
            raise Crash

    flow = Pipeline(roles["signer"], request, checkpoint=crash)
    signer = flow.specs[4]
    assert signer.name == "sign_accept_executable"

    def expire():
        with _disposable.transaction() as cur:
            cur.execute(
                "UPDATE focus.PipelineStep SET LeaseUntilUtc='20000101' WHERE PipelineId=%s AND Step=%s AND Status='running'; SELECT @@ROWCOUNT",
                (pid, signer.name),
            )
            assert cur.fetchone() == (1,)

    for attempt in (1, 2):
        assert flow.claim_step(signer, flow.steps()[4]).attempts == attempt
        expire()
    with pytest.raises(Crash):
        flow.run_role(step=signer.name)
    plans = roles["signer"].repositories.plans
    head = plans.head(scope, "EXECUTABLE")
    assert head and head.version == 1
    assert flow.steps()[4].attempts == 3 and not flow.steps()[4].receipt
    assert not any(e.topic == "plan.accepted" for e in flow.events())
    expire()

    def forbidden(*a, **kw):
        pytest.fail("recovery tried to finalize, solve or access a snapshot")

    monkeypatch.setattr(plans, "finalize", forbidden)
    monkeypatch.setattr("focus.data.snapshot_store.Snapshots.get", forbidden)
    monkeypatch.setattr("focus.pipeline_schedule.schedule_step", forbidden)
    new = Pipeline(roles["signer"], Pipelines(principals["signer"]).request(scope, pid))
    assert new.run_role(step=signer.name)["status"] == "ok"
    steps = new.steps()
    events = new.events()
    signed = strict_loads(steps[4].receipt)
    assert signed["recovered_from"] == "COMPLETION"
    assert signed["plan_id"] == head.plan_id == new.status()["executable_plan_id"]
    assert signed["head_version"] == 1 and steps[4].attempts == 3
    assert [row.status for row in steps[:5]] == ["completed"] * 5
    assert len([e for e in events if e.topic == "plan.accepted"]) == 1
    assert len([e for e in events if e.topic == "step.completed"]) == 5
    assert new.run_role(step=signer.name)["replayed"]
    assert new.steps() == steps and new.events() == events
    assert plans.head(scope, "EXECUTABLE") == head
