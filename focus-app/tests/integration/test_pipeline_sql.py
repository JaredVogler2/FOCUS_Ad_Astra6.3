"""End-to-end test using the loaded synthetic SQL replica and separate principals."""

import os
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from focus.codec import content_sha256, strict_loads
from focus.config import load_settings
from focus.data.plan_reads import PlanReads
from focus.data.read_models import FixtureReadModels, SqlReadModels
from focus.data.runtime_store import Pipelines, RuntimeRepositories, StepDefinition
from focus.economics.rate_table_store import RateTableStore
from focus.orchestration import Pipeline
from focus.performance.registry import load_registry
from focus.pipeline_source import create_request
from focus.runtime import build_services
from tests.integration.test_economics_admission import _replica_empty_receipt
from tests.integration.test_rate_table_sql import _load
from tests.sql.test_pipeline_grants import principals  # noqa: F401
from tools.scoring_lab.fleet_choice import Comparison, Withheld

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


def _audit_frozen_pair(evaluator, reader, report):
    """Offline A-87 eligibility probe. A published forecast is only one outcome."""
    as_of = evaluator.clock.now() + timedelta(hours=10)
    registry = load_registry(evaluator, as_of)
    (plan,) = registry.finalized_executable
    assert reader.scope == evaluator.settings.scope_key
    executable = reader.plan_binding(report["executable_plan_id"])
    forecast = reader.plan_binding(report["forecast_plan_id"])
    assert executable.verified and executable.project_verified and executable.purpose == "EXECUTABLE"
    assert forecast.verified and forecast.project_verified and forecast.purpose == "FORECAST"
    assert executable.plan_id == plan.plan_id
    assert executable.snapshot_id == plan.snapshot_id
    assert executable.source_run_id == plan.source_run_id
    assert executable.cutoff_utc == plan.source_cutoff
    goal = next(g for g in plan.goals if g.units and registry.is_of_record(g))
    assert registry.goal_of_record(goal.team, goal.shift_id) == goal
    minutes = {unit.id: unit.standard_person_minutes for unit in goal.units}
    assert goal.membership_sha == content_sha256(tuple(minutes))
    assert sum(minutes.values()) == goal.b0 > 0

    # Keep unknowns. Never turn criticality or rounded display dollars into option prices.
    fields = "LineNumber CustomerCode MinorModel DueUtc FinishState CostState"
    with PlanReads(reader.store, reader.scope, executable, None) as read:
        census = read.rows("SnapshotAircraft", "LineNumber")
        expected = read.rows("PlanAircraftOutcome", fields)
    with PlanReads(reader.store, reader.scope, forecast, None) as read:
        observed = read.rows("PlanAircraftOutcome", fields)
    lines = {row["LineNumber"] for row in census}
    assert len(lines) == len(census) == len(expected) == 6
    assert {row["LineNumber"] for row in expected} == lines
    assert {unit.job.line for unit in goal.units} <= lines

    def identities(rows):
        return {(r["LineNumber"], r["CustomerCode"], r["MinorModel"], r["DueUtc"]) for r in rows}

    def probe(binding, rows):
        for key in ("snapshot_id", "source_run_id", "cutoff_utc", "policy_id"):
            if getattr(binding, key) != getattr(executable, key):
                raise Withheld("FORECAST_CUT_MISMATCH")
        if len(rows) != len(expected) or identities(rows) != identities(expected):
            raise Withheld("DELIVERY_COVERAGE_MISMATCH")
        # Even assuming all reviews cleared, neither plan nor idle has a
        # certified exact counterfactual menu. Probe the lab's minimum gate.
        choice = frozenset(minutes)
        Comparison(
            plan=choice,
            minutes=minutes,
            feasible={choice, frozenset()},
            costs={},
            certified=False,
            cleared=True,
        )

    with pytest.raises(Withheld, match="^MISSING_COMPARISON$"):
        probe(forecast, observed)
    for changed in (
        replace(forecast, source_run_id="different-run"),
        replace(forecast, snapshot_id="different-snapshot"),
        replace(forecast, cutoff_utc=forecast.cutoff_utc + timedelta(minutes=1)),
    ):
        with pytest.raises(Withheld, match="^FORECAST_CUT_MISMATCH$"):
            probe(changed, observed)
    for altered in (observed[:-1], [*observed[:-1], observed[0]]):
        with pytest.raises(Withheld, match="^DELIVERY_COVERAGE_MISMATCH$"):
            probe(forecast, altered)
    after = load_registry(evaluator, as_of)
    assert after.goal_of_record(goal.team, goal.shift_id) == goal
    return goal


def test_frozen_pair_fixture(tmp_path):
    from tests.integration.test_pipeline_flow import progress, setup, worker

    ctx = setup(tmp_path, "frozen-pair")
    progress(ctx, "source", "app", "stager", "signer", "app", "stager", "signer", "app", "retention")
    app = worker(ctx, "app")
    _audit_frozen_pair(worker(ctx, "evaluator").services, FixtureReadModels(app.services), app.status())


def _evaluation_heads(store, scope):
    with store.transaction() as cur:
        cur.execute(
            f"""SELECT h.SeriesKey,h.Version,h.EvaluationId,e.ContentSha
                FROM {store.resolve("focus.EvaluationHead")} h
                JOIN {store.resolve("focus.Evaluation")} e
                  ON h.ScopeKey=e.ScopeKey AND h.EvaluationId=e.EvaluationId
                WHERE h.ScopeKey=%s ORDER BY h.SeriesKey""",
            (scope,),
        )
        return tuple(cur.fetchall())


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
    evaluator = principals["evaluator"]
    before = _evaluation_heads(evaluator, scope)
    reader = replace(roles["app"], repositories=RuntimeRepositories(principals["reader"]))
    goal = _audit_frozen_pair(roles["evaluator"], SqlReadModels(reader), report)
    assert _evaluation_heads(evaluator, scope) == before
    with evaluator.transaction() as cur:
        cur.execute(
            f"""SELECT UnitId,JobId,PhaseId,SegmentOrdinal,LineNumber
                FROM {evaluator.resolve("focus.GoalUnit")} WHERE GoalId=%s ORDER BY UnitSeq""",
            (goal.id,),
        )
        assert tuple(cur.fetchall()) == tuple(
            (u.id, u.job.id, u.phase.id, u.segment, u.job.line) for u in goal.units
        )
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
