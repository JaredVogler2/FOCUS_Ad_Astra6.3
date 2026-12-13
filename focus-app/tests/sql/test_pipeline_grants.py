"""Stage 20. Exercise lease boundaries as database principals without dbo rights."""

import gzip
import os
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest

from focus.clock import FixedClock
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import PipelineRequest, Pipelines, StepDefinition, Workers
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.runtime import WorkerRun

_SQL = pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
_ROLES = {
    "source": "focus_source_worker",
    "app": "focus_pipeline_worker",
    "stager": "focus_stager",
    "signer": "focus_signer",
    "evaluator": "focus_evaluator",
    "gridiron": "focus_gridiron_worker",
    "retention": "focus_retention",
}
_NOW = datetime(2026, 10, 26, 5, 40, tzinfo=UTC)


class _Principal(SqlStore):
    def __init__(self, admin, user):
        super().__init__(admin.factory, admin.catalog)
        self.user = user

    @contextmanager
    def transaction(self):
        with super().transaction() as cur:
            cur.execute(f"EXECUTE AS USER = '{self.user}'")
            yield cur
            cur.execute("REVERT")


@pytest.fixture
def principals(_disposable):
    names = {
        **_ROLES,
        "reader": "focus_app_reader",
        "command": "focus_app_command",
        "dispatcher": "focus_outbox_dispatcher",
    }
    users = {role: "trial20_" + uuid4().hex for role in names}
    with _disposable.transaction() as cur:
        for role, user in users.items():
            cur.execute(
                f"CREATE USER [{user}] WITHOUT LOGIN; ALTER ROLE [{names[role]}] ADD MEMBER [{user}]"
            )
    try:
        yield {role: _Principal(_disposable, user) for role, user in users.items()}
    finally:
        with _disposable.transaction() as cur:
            for user in users.values():
                cur.execute(f"DROP USER [{user}]")


@pytest.fixture
def request_data():
    return PipelineRequest(
        "SITE=" + uuid4().hex,
        "test",
        _NOW.date(),
        1,
        _NOW + timedelta(minutes=20),
        _NOW,
        "AUTO",
        20,
        b"{}",
        "test",
    )


def _denied(principal, stmt):
    with pytest.raises(SqlError, match="SQL_PERMISSION_DENIED"), principal.transaction() as cur:
        cur.execute(stmt)


def _take(repo, p, step, version=1):
    return repo.claim(
        p.scope,
        p.pipeline_id,
        step,
        role=step.role,
        owner="trial",
        expected_version=version,
        lease_seconds=90,
        max_attempts=1,
    )


@pytest.mark.sqlserver
@_SQL
def test_roles_can_only_do_their_steps(principals, request_data, monkeypatch):
    from focus.preflight import _probe_pipeline_role

    p = request_data
    args = p.scope, p.pipeline_id
    steps = tuple(StepDefinition("trial_" + role, i, role) for i, role in enumerate(_ROLES, 1))
    assert not Pipelines(principals["source"]).ensure(p, steps)
    for i, step in enumerate(steps):
        principal = principals[step.role]
        monkeypatch.setattr(
            "focus.data.fixture_access.fixture_store", lambda cfg, selected=principal: selected
        )
        assert (
            _probe_pipeline_role(replace(principal.factory.settings, role=step.role), step.role) is True
        )
        repo = Pipelines(principal)
        assert repo.request(*args) == p
        other = Pipelines(principals[steps[i - 1].role])
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            _take(other, p, step)
        lease = _take(repo, p, step)
        result = (lease, sha256(b"{}").hexdigest(), b"{}", 2)
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            other.complete(*result)
        repo.complete(*result)
        rows = repo.steps(*args)
        assert rows[i].duration_ms == 2 and rows[i].started_at <= rows[i].finished_at
        report = {
            "pipeline_id": p.pipeline_id,
            "scope": p.scope,
            "version": sum(s.version for s in rows),
        }
        repo.save_status(*args, report)
        assert Pipelines(principals["reader"]).status(*args) == report
        assert len(repo.outbox_for(*args)) == i + 1
        rid = digest_id("WRK", (step.name, p.scope, "q"))
        command = WorkerRun(rid, step.name, p.scope, "q", step.role, "owner", b"{}", 10, _NOW)
        assert Workers(principals["command"]).insert(command) == (command, False)
        worker = Workers(principals[step.role])
        wrong = Workers(principals[steps[i - 1].role])
        settings = {"role": step.role, "owner": "worker", "expected_version": 1, "lease_seconds": 60}
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            wrong.claim(p.scope, rid, **settings)
        claim = worker.claim(p.scope, rid, **settings)
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            wrong.finish(claim, "completed", b"{}")
        worker.finish(claim, "completed", b"{}")
        assert worker.inspect(p.scope, step.role, rid)[0].status == "completed"
    for role in ("app", "command", "reader"):
        for proc in (
            "usp_AcceptPlan",
            "usp_FinalizePlanAcceptance",
            "usp_StagePlan",
            "usp_ReadPlanStage",
        ):
            _denied(principals[role], f"EXEC focus.{proc}")
    _denied(principals["app"], "INSERT focus.RetentionRun DEFAULT VALUES")
    _denied(principals["dispatcher"], "INSERT focus.Outbox DEFAULT VALUES")


@pytest.mark.sqlserver
@_SQL
def test_pipeline_role_cannot_insert_snapshot(principals):
    app = principals["app"]
    _denied(app, "INSERT focus.Snapshot DEFAULT VALUES")
    scenario = digest_id("SNP", (uuid4().hex,))
    with app.transaction() as cur:
        cur.execute(
            "SELECT TOP (1) SnapshotId,PolicyId,CensusAircraft,CensusJobs,AdmittedJobs,BlockedJobs,QuarantinedJobs,ExcludedJobs FROM focus.Snapshot WHERE Namespace='FIXTURE' ORDER BY SnapshotId"
        )
        base = cur.fetchone()
        assert base is not None

    def insert(payload):
        with app.transaction() as cur:
            cur.execute(
                "EXEC focus.usp_InsertScenarioSnapshot %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s",
                (scenario, *base, sha256(payload).hexdigest(), bytearray(gzip.compress(payload))),
            )

    insert(b"{}")
    insert(b"{}")
    with pytest.raises(SqlError, match="SCENARIO_SNAPSHOT_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        insert(b'{"changed":true}')
    with app.transaction() as cur:
        cur.execute(
            "SELECT Namespace,BaseSnapshotId FROM focus.Snapshot WHERE SnapshotId=%s", (scenario,)
        )
        assert cur.fetchone() == ("SCENARIO", base[0])


def test_expired_final_owner_blocks_only_hard_dependents(store, request_data, tmp_path):
    p = replace(request_data, stage_receipt_path=tmp_path / "local-only.json")
    args = p.scope, p.pipeline_id
    repo = Pipelines(store, clock=FixedClock(_NOW))
    first = StepDefinition("validate_executable", 1, "app")
    sign = StepDefinition("sign_accept_executable", 2, "signer", (first.name,))
    forecast = StepDefinition("schedule_forecast", 3, "app", (), (sign.name,))
    steps = (first, sign, forecast)
    assert repo.latest(p.scope) is None
    assert not repo.ensure(p, steps)
    assert repo.latest(p.scope) == repo.active(p.scope) == p
    assert repo.request(*args).stage_receipt_path is None
    assert repo.request(p.scope.lower(), p.pipeline_id) is None
    assert repo.outbox_for(p.scope.lower(), p.pipeline_id) == ()
    report = {"pipeline_id": p.pipeline_id, "scope": p.scope, "version": len(steps)}
    repo.save_status(*args, report)
    assert repo.status(*args) == report and repo.status(p.scope.lower(), p.pipeline_id) is None
    lease = _take(repo, p, first)
    with pytest.raises(SqlError, match="CONTENDED"):
        repo.save_status(*args, report)
    assert repo.late_risk(*args) and not repo.late_risk(*args)
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            cur.execute(
                "UPDATE focus.PipelineStep SET LeaseUntilUtc='20000101' WHERE PipelineId=%s AND Step=%s",
                (p.pipeline_id, first.name),
            )
    repo = Pipelines(store, clock=FixedClock(lease.until + timedelta(seconds=1)))
    with pytest.raises(SqlError, match="EXHAUSTED"):
        _take(repo, p, first, lease.version)
    with pytest.raises(SqlError, match="LEASE_LOST"):
        repo.complete(lease, sha256(b"{}").hexdigest(), b"{}", 1)
    failure, dependent, waiting = repo.steps(*args)
    assert failure.error_code == "EXHAUSTED" and failure.finished_at
    assert dependent.status == "blocked" and waiting.status == "pending"
    second = replace(p, key="next")
    with pytest.raises(SqlError, match="CONTENDED"):
        repo.ensure(second, steps)
    repo.complete(_take(repo, p, forecast), sha256(b"{}").hexdigest(), b"{}", 2)
    assert repo.active(p.scope) is None
    assert not repo.ensure(second, steps)
    assert repo.active(p.scope) == second
    events = repo.outbox_for(*args)
    assert [e.topic for e in events] == ["pipeline.late_risk", "step.completed"]
    if isinstance(store, FixtureStore):
        with store.transaction("pipelines:" + p.scope) as tx:
            del tx["outbox"][events[-1].key]
        assert repo.reconcile_outbox(*args) == 1
    assert repo.reconcile_outbox(*args) == 0
    assert repo.outbox_for(*args) == events


@pytest.mark.sqlserver
@_SQL
def test_worker_peek_without_table_grant_and_cancellation_at_finish(principals, request_data):
    scope = request_data.scope
    rid = digest_id("WRK", ("acquire", scope, "q"))
    command = WorkerRun(rid, "acquire", scope, "q", "source", "owner", b"{}", 10, _NOW)
    client = Workers(principals["command"])
    assert client.insert(command) == (command, False)
    source = Workers(principals["source"])
    _denied(principals["source"], "SELECT TOP (0) WorkerRunId FROM focus.WorkerRun")
    assert source.ready(scope, "source", ["acquire"], limit=1) == [(rid, 1)]
    assert source.inspect(scope, "source", rid) == (command, 1)
    assert source.inspect(scope.lower(), "source", rid) is None
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        Workers(principals["signer"]).inspect(scope, "source", rid)
    lease = source.claim(
        scope, rid, role="source", owner="worker", expected_version=1, lease_seconds=60
    )
    client.request_cancel(rid, _NOW, scope_key=scope, requested_by="owner")
    source.finish(lease, "completed", b"{}")
    result, version = source.inspect(scope, "source", rid)
    assert result.status == "cancelled" and result.result_receipt is None and version == 3
    assert source.ready(scope, "source", ["acquire"]) == []


def _stored_state(store, p):
    if isinstance(store, FixtureStore):
        return store.get("pipelines:" + p.scope)["runs"][p.pipeline_id]["status"]
    with store.transaction() as cur:
        cur.execute("SELECT Status FROM focus.PipelineRun WHERE PipelineId=%s", (p.pipeline_id,))
        return cur.fetchone()[0]


def test_allowed_failures_match_step_registry():
    from focus.data.runtime_store import PIPELINE_OPTIONAL_STEPS
    from focus.orchestration import EVALUATE_STEPS, PLAN_STEPS

    assert PIPELINE_OPTIONAL_STEPS == {s.name for s in PLAN_STEPS + EVALUATE_STEPS if s.allow_failure}


@pytest.mark.parametrize("name,role", [("retention", "retention"), ("gridiron_week", "gridiron")])
@pytest.mark.parametrize("failure_last", [True, False])
def test_optional_failure_preserves_aggregate_success(store, request_data, name, role, failure_last):
    p = request_data
    repo = Pipelines(store)
    required = StepDefinition("required", 1, "app")
    optional = StepDefinition(name, 2, role)
    repo.ensure(p, (required, optional))
    # Exercise both terminal paths. The run owns its scope until both steps finish.
    order = (required, optional) if failure_last else (optional, required)
    for index, step in enumerate(order):
        lease = _take(repo, p, step)
        if step is required:
            repo.complete(lease, sha256(b"{}").hexdigest(), b"{}", 1)
        else:
            repo.fail(lease, "OPTIONAL_UNAVAILABLE", retryable=False, max_attempts=1)
        if index == 0:
            assert _stored_state(store, p) == "running" and repo.active(p.scope) == p
    assert repo.active(p.scope) is None and _stored_state(store, p) == "completed"
    _, problem = repo.steps(p.scope, p.pipeline_id)
    assert (problem.status, problem.error_code) == ("failed", "OPTIONAL_UNAVAILABLE")


def test_optional_failure_never_masks_a_required_failure(store, request_data):
    p = request_data
    repo = Pipelines(store)
    required = StepDefinition("evaluate", 1, "evaluator")
    optional = StepDefinition("gridiron_week", 2, "gridiron", (required.name,))
    repo.ensure(p, (required, optional))
    repo.fail(_take(repo, p, required), "FAILED_EVALUATION", retryable=False, max_attempts=1)
    assert _stored_state(store, p) == "failed" and repo.active(p.scope) is None
    assert [s.status for s in repo.steps(p.scope, p.pipeline_id)] == ["failed", "blocked"]


def test_alert_suppressed_between_finalize_and_signer_completion(request_data, tmp_path):
    p = request_data
    store = FixtureStore(tmp_path / "store")
    repo = Pipelines(store)
    sign = StepDefinition("sign_accept_executable", 1, "signer")
    repo.ensure(p, (sign,))
    _take(repo, p, sign)
    stage = digest_id("STG", (p.scope, p.pipeline_id + ":EXECUTABLE"))
    plan = digest_id("PLN", (stage,))
    with store.transaction("publication:" + p.scope) as board:
        board["plans"] = {plan: {"stage_id": stage}}
        board["history"] = {"EXECUTABLE": [{"plan_id": plan}]}
    assert not repo.late_risk(p.scope, p.pipeline_id)
    assert not repo.outbox_for(p.scope, p.pipeline_id)


@pytest.mark.parametrize("cancel", [False, True])
def test_last_worker_crash_is_closed_without_fourth_execution(store, request_data, cancel):
    from focus.codec import canonical_bytes

    scope = request_data.scope
    rid = digest_id("WRK", ("scenario", scope, "expired"))
    command = WorkerRun(rid, "scenario", scope, "expired", "app", "owner", b"{}", 10, _NOW)
    repo = Workers(store, clock=FixedClock(_NOW))
    repo.insert(command)
    for version in range(1, 4):
        lease = repo.claim(
            scope, rid, role="app", owner="dead", expected_version=version, lease_seconds=5
        )
        assert lease.attempts == version
        if isinstance(store, SqlStore):
            with store.transaction() as cur:
                cur.execute(
                    "UPDATE focus.WorkerRun SET LeaseUntilUtc='20000101' WHERE WorkerRunId=%s", (rid,)
                )
        repo.clock = FixedClock(lease.until + timedelta(seconds=1))
    if cancel:
        repo.request_cancel(rid, repo.clock.now(), scope_key=scope, requested_by="owner")
    assert repo.ready(scope, "app", []) == [(rid, 4)]
    with pytest.raises(SqlError, match="EXHAUSTED"):
        repo.claim(scope, rid, role="app", owner="next", expected_version=4, lease_seconds=5)
    row, version = repo.inspect(scope, "app", rid)
    assert row.attempts == 3 and version == 5 and row.finished_at
    assert row.status == ("cancelled" if cancel else "failed")
    assert row.error_code == (None if cancel else "EXHAUSTED")
    assert row.result_receipt == (
        None if cancel else canonical_bytes({"status": "error", "code": "EXHAUSTED"})
    )
    assert not repo.ready(scope, "app", ["scenario"])
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.finish(lease, "completed", b"{}")
