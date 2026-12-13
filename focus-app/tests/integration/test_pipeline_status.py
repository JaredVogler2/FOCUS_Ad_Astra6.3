"""Synthetic evidence for D-26/D-28, SR-01 and the operator-only status views."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import uuid4

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.pipeline_headers import source_headers
from focus.data.runtime_store import (
    OutboxEvent,
    PipelineRequest,
    Pipelines,
    PipelineStep,
    RuntimeRepositories,
    StepDefinition,
)
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.pipeline_status import report, step_budgets, window
from focus.runtime import build_services
from focus.web.app import create_app

CUT = datetime(2026, 10, 26, 5, 40, tzinfo=UTC)
SHIFT = CUT + timedelta(minutes=20)
RUN = "RUN-" + "1" * 64
PLAN = "PLN-" + "2" * 64
DIGEST = "a" * 64
ACQUIRE = {
    "source_run_id": RUN,
    "cutoff": CUT,
    "first_pull_utc": CUT - timedelta(seconds=10),
    "readiness_gaps": {"CS_WINDOW_GAP": 8, "REMAINING_UNKNOWN": 27},
    "stage_sources_seconds": "180.001",
}
SCHEDULE = {
    "mode_ran": "FULL_SOLVE",
    "mode_reason": "NEW_SCOPE",
    "objective": {"cost_steering": "none", "message": "The plan was not chosen on cost."},
    "criticality": {"unknown": 50, "lines": ["restricted"]},
    "search": {"flags": ["FIRST_PASS_OVER_BUDGET"], "first_pass_ms": 501000, "search_ms": 0},
}


@pytest.fixture
def instance(tmp_path):
    settings = load_settings(
        {
            "FOCUS_RUNTIME_DIR": str(tmp_path.resolve()),
            "FOCUS_ROLE": "web",
            "FOCUS_MCP_ENABLED": "true",
        }
    )
    services = build_services(settings)
    request = PipelineRequest(
        settings.scope_key, "status-test", SHIFT.date(), 1, SHIFT, CUT, "AUTO", 20, b"{}", "test"
    )
    return services, request


def _completed(name, data, duration=200):
    raw = canonical_bytes(data)
    start = CUT + timedelta(seconds=3)
    return PipelineStep(
        name,
        "source",
        "completed",
        3,
        1,
        None,
        None,
        sha256(raw).hexdigest(),
        raw,
        None,
        start,
        start + timedelta(milliseconds=duration),
        duration,
    )


def _signed(at):
    return _completed(
        "sign_accept_executable",
        {
            "plan_id": PLAN,
            "manifest_sha": DIGEST,
            "accepted_at_utc": max(CUT, at - timedelta(seconds=14)),
            "finalized_at_utc": at,
        },
    )


@pytest.mark.parametrize(
    ("elapsed_ms", "minutes", "persisted", "warning", "late"),
    [
        (0, "0.0", "0.00", False, False),
        (300, "0.0", "0.01", False, False),
        (3000, "0.1", "0.05", False, False),
        (900000, "15.0", "15.00", False, False),
        (901000, "15.0", "15.02", True, False),
        (900001, "15.0", "15.00", True, False),
        (1092000, "18.2", "18.20", True, False),
        (1200000, "20.0", "20.00", True, False),
        (1200001, "20.0", "20.00", True, True),
        (1201000, "20.0", "20.02", True, True),
        (1420000, "23.7", "23.67", True, True),
    ],
)
def test_unrounded_elapsed_and_finalize_not_acceptance(
    instance, elapsed_ms, minutes, persisted, warning, late
):
    services, request = instance
    end = CUT + timedelta(milliseconds=elapsed_ms)
    steps = (
        _completed("acquire_admit", ACQUIRE, 240000),
        _completed("schedule_executable", SCHEDULE, 420001),
        _signed(end),
        _completed("sign_accept_forecast", {"finalized_at_utc": SHIFT + timedelta(days=1)}),
    )
    metrics = window(services, request, steps)
    assert metrics["minutes"] == minutes
    assert metrics["minutes_used"] == persisted
    assert metrics["within_budget"] is (not late)
    assert metrics["late"] is late and metrics["page"] is late
    assert metrics["warn"] is warning
    assert metrics["over_step_budget"] == ["stage_sources", "schedule_executable"]
    assert metrics["step_seconds"]["schedule_executable"] == "420.001"
    if elapsed_ms < 3000:
        assert metrics["flags"] == ["OVER_STEP_BUDGET", "ACQUISITION_CLOCK_MISMATCH"]
        assert metrics["pipeline_overhead_seconds"] is None
    else:
        assert metrics["flags"] == ["OVER_STEP_BUDGET"]
        assert metrics["pipeline_overhead_seconds"] == 3
    assert metrics["step_seconds"]["validate_executable"] is None
    assert metrics["plan_and_dashboard_ready_utc"] == end.isoformat().replace("+00:00", "Z")
    assert set(metrics["step_seconds"]) == set(step_budgets(services.policies.planning))


def test_deadline_and_shift_are_independent(instance):
    services, request = instance
    for deadline, ready, within, late in [
        (CUT, CUT, True, False),
        (CUT, SHIFT, True, True),
        (SHIFT + timedelta(seconds=1), SHIFT + timedelta(seconds=1), False, False),
    ]:
        metrics = window(
            services,
            replace(request, shift_start=deadline),
            (_completed("acquire_admit", ACQUIRE), _signed(ready)),
        )
        assert metrics["within_budget"] is within and metrics["late"] is late
        assert metrics["page"] is (late or not within)
        assert ("earlier covering plan" in metrics["note"]) is late


def test_engineering_clock_needs_verified_display_and_first_pull(instance):
    services, request = instance
    sign = _signed(CUT + timedelta(seconds=880))

    def grade(display, *, digest=DIGEST, acquire=ACQUIRE):
        project = _completed(
            "project_executable",
            {
                "verified": True,
                "plan_id": PLAN,
                "manifest_sha": DIGEST,
                "rehashed_sha": digest,
                "authorized_display_utc": display,
            },
        )
        steps = (_completed("acquire_admit", acquire), sign, project)
        return report(services, request, steps, ())["engineering"]

    assert grade(None)["reason"] == "AUTHORIZED_DISPLAY_UNOBSERVED"
    assert grade(SHIFT, digest="f" * 64)["within_target"] is None
    assert grade(SHIFT, digest="f" * 64)["reason"] == "DISPLAY_NOT_VERIFIED"
    assert grade(SHIFT, acquire={**ACQUIRE, "first_pull_utc": None})["reason"] == "FIRST_PULL_UNKNOWN"
    display = CUT + timedelta(seconds=890)
    assert grade(display)["elapsed_seconds"] == 900 and grade(display)["within_target"]
    result = grade(display + timedelta(microseconds=1))
    assert result["within_target"] is False and result["display_by_shift_start"]
    assert result["elapsed_seconds"] == "900.000001"
    # A pull after the cut still charges from the cut. A pull after finalization
    # proves that the clocks cannot be compared.
    plausible = CUT + timedelta(seconds=5)
    assert grade(display, acquire={**ACQUIRE, "first_pull_utc": plausible})["elapsed_seconds"] == 890
    skew = grade(display, acquire={**ACQUIRE, "first_pull_utc": display})
    assert skew["reason"] == "ACQUISITION_CLOCK_MISMATCH" and skew["within_target"] is None
    with pytest.raises(SqlError, match="DISPLAY_TIME_INVALID"):
        grade(CUT)


@pytest.mark.parametrize(
    ("state", "error"), [("pending", "READ_MODEL_MISMATCH"), ("failed", "EXHAUSTED")]
)
def test_unverified_projection_stays_visible_after_retries(instance, state, error):
    services, request = instance
    failure = PipelineStep("project_executable", "app", state, 7, 3, None, None, None, None, error)
    data = report(
        services, request, (_completed("acquire_admit", ACQUIRE), _signed(SHIFT), failure), ()
    )
    assert data["projection_status"] == {"EXECUTABLE": "DISPLAY_NOT_VERIFIED", "FORECAST": None}
    assert data["engineering"]["within_target"] is None
    assert data["engineering"]["reason"] == "DISPLAY_NOT_VERIFIED"
    assert data["window"]["within_budget"] and not data["window"]["late"]


def test_partial_outcomes_keep_observed_details(instance):
    services, request = instance
    row = _completed("schedule_forecast", SCHEDULE)
    steps = (_completed("acquire_admit", ACQUIRE), row)
    event = OutboxEvent(
        "key",
        "step.completed",
        canonical_bytes(
            {"pipeline_id": request.pipeline_id, "step": row.name, "output_sha": row.output_sha}
        ),
        None,
        None,
    )
    failed = PipelineStep(
        "validate_forecast", "app", "failed", 3, 1, None, None, None, None, "VALIDATION"
    )
    data = report(services, request, steps + (failed,), (event,))
    assert data["state"] == "failed"
    assert data["window"]["within_budget"] is None and data["window"]["late"] is None
    assert data["objective"] == {"EXECUTABLE": None, "FORECAST": SCHEDULE["objective"]}
    assert data["criticality"]["FORECAST"] == SCHEDULE["criticality"]
    assert data["search"]["FORECAST"]["flags"] == ["FIRST_PASS_OVER_BUDGET"]
    assert data["search"]["FORECAST"]["mode_reason"] == "NEW_SCOPE"
    assert data["outbox"][0]["output_sha"] == row.output_sha
    assert (
        data["readiness_gap_order"]
        == list(data["readiness_gaps"])
        == ["REMAINING_UNKNOWN", "CS_WINDOW_GAP"]
    )
    with pytest.raises(SqlError, match="CONTENDED"):
        report(services, request, (replace(row, status="pending"),), (event,))
    for change, state in [
        ({"name": "retention"}, "completed"),
        ({"status": "blocked"}, "blocked"),
        ({"status": "pending"}, "in_progress"),
    ]:
        assert report(services, request, steps + (replace(failed, **change),), ())["state"] == state


def test_evaluate_status_preserves_unknown_and_never_claims_a_plan(instance):
    services, request = instance
    detail = {"evaluated": 0, "unknown": 5, "status": "UNKNOWN", "reasons": {"NOT_PROBED": 5}}
    data = report(services, request, (_completed("evaluate", detail),), ())
    assert data["evaluation"] == detail
    assert data["executable_plan_id"] is None
    assert data["window"]["within_budget"] is None


def test_refuses_inconsistent_trace(instance):
    services, request = instance
    row = _completed("acquire_admit", ACQUIRE)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        report(services, replace(request, scope="elsewhere"), (row,), ())
    with pytest.raises(SqlError, match="CUTOFF_MISMATCH"):
        report(services, replace(request, cutoff=SHIFT), (row,), ())
    with pytest.raises(SqlError, match="STEP_RECEIPT_MISMATCH"):
        report(services, request, (replace(row, receipt=b"{}"),), ())
    with pytest.raises(SqlError, match="DUPLICATE_STEP"):
        report(services, request, (row, row), ())
    with pytest.raises(SqlError, match="OUTBOX_RECEIPT_MISMATCH"):
        event = OutboxEvent(
            "key",
            "step.completed",
            canonical_bytes(
                {"pipeline_id": request.pipeline_id, "step": row.name, "output_sha": DIGEST}
            ),
            None,
            None,
        )
        report(services, request, (row,), (event,))
    with pytest.raises(SqlError, match="FINALIZE_TIME_INVALID"):
        report(services, request, (row, _signed(CUT - timedelta(seconds=1))), ())


def _client(services, persona="manager"):
    client = create_app(services=services).test_client()
    assert client.post("/auth/demo-login", json={"persona": persona}).status_code == 303
    return client


def _persist(services, request, rows):
    store = services.repositories.plans.store
    pipelines = Pipelines(store, clock=FixedClock(CUT))
    scope, pid = request.scope, request.pipeline_id
    specs = tuple(StepDefinition(row.name, i, row.role) for i, row in enumerate(rows, start=1))
    assert not pipelines.ensure(request, specs)
    for spec, row in zip(specs, rows, strict=True):
        lease = pipelines.claim(
            scope,
            pid,
            spec,
            role=spec.role,
            owner="owner",
            expected_version=1,
            lease_seconds=900,
            max_attempts=3,
        )
        pipelines.complete(lease, row.output_sha, row.receipt, row.duration_ms)
    trace = report(services, request, pipelines.steps(scope, pid), pipelines.outbox_for(scope, pid))
    pipelines.save_status(scope, pid, trace)
    assert pipelines.status(scope, pid) == trace
    assert pipelines.status(scope + " ", pid) is None
    assert len(trace["outbox"]) == len(specs)
    return trace


@pytest.mark.parametrize(
    ("elapsed_ms", "minutes", "within", "warning"),
    [
        (900000, "15.00", True, False),
        (901000, "15.02", True, True),
        (1200000, "20.00", True, True),
        (1200001, "20.00", False, True),
        (1201000, "20.02", False, True),
    ],
)
def test_sr01_stored_flags_agree(instance, store, elapsed_ms, minutes, within, warning):
    # Timing-only receipts exercise the storage boundary without creating a publication.
    base, req = instance
    request = replace(req, scope=f"SITE=DEMO;PROGRAM={uuid4().hex}")
    services = replace(
        base,
        settings=replace(base.settings, scope_key=request.scope),
        repositories=RuntimeRepositories(store),
    )
    end = CUT + timedelta(milliseconds=elapsed_ms)
    rows = (
        _completed("acquire_admit", {"cutoff": CUT}),
        replace(_completed("sign_accept_executable", {"finalized_at_utc": end}), role="signer"),
    )
    trace = _persist(services, request, rows)
    metrics = trace["window"]
    assert metrics["minutes_used"] == minutes and metrics["warn"] is warning
    assert metrics["page"] is (not within)
    assert metrics["within_budget"] is within and metrics["late"] is (not within)
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            cur.execute(
                "SELECT WindowMinutesUsed,WithinBudget,AcceptedAfterShiftStart "
                f"FROM {store.resolve('focus.PipelineRun')} WHERE PipelineId=%s AND ScopeKey=%s",
                (request.pipeline_id, request.scope),
            )
            assert cur.fetchone() == (Decimal(minutes), within, not within)
    else:
        row = store.get("pipelines:" + request.scope)["runs"][request.pipeline_id]
        assert row["window_minutes_used"] == minutes
        assert row["within_budget"] is within and row["late"] is (not within)


def test_saved_summary_rest_and_mcp(instance, monkeypatch):
    services, request = instance
    store = services.repositories.plans.store
    pid = request.pipeline_id
    trace = _persist(
        services,
        request,
        (
            _completed("acquire_admit", ACQUIRE),
            _completed("schedule_executable", SCHEDULE),
            _signed(SHIFT + timedelta(microseconds=1)),
        ),
    )
    trace["projection_status"]["private"] = "restricted"
    trace["engineering"]["raw"] = "restricted"
    trace["window"]["step_seconds"]["debug"] = "restricted"
    Pipelines(store).save_status(request.scope, pid, trace)
    saved = store.get("pipelines:" + request.scope)["runs"][pid]
    assert saved["within_budget"] is False and saved["late"] is True
    assert saved["window_minutes_used"] == "20.00" and saved["steering_executable"] == "none"

    def no_trace_replay(*args, **kwargs):
        pytest.fail("A status GET tried to load steps or outbox events.")

    monkeypatch.setattr(Pipelines, "steps", no_trace_replay)
    monkeypatch.setattr(Pipelines, "outbox_for", no_trace_replay)
    client = _client(services)
    path = "/api/v1/pipeline-runs/" + pid
    from tests.integration.test_publication_web import _FORBIDDEN, _monitor

    with _monitor({saved["report_sha"]: "stored_report"}) as calls:
        response = client.get(path)
    assert calls["stored_report"] == 1 and not calls["decode_payload_other"]
    assert all(calls[fn.__qualname__] == 0 for fn in _FORBIDDEN)
    assert response.status_code == 200
    assert b"restricted" not in response.data and DIGEST.encode() not in response.data
    body = response.get_json()
    data = body["data"]
    assert data["status_report_summary"] == {
        "state": "completed",
        "version": trace["version"],
        "readiness_gaps": ACQUIRE["readiness_gaps"],
        "cost_steering": {"EXECUTABLE": "none", "FORECAST": None},
        "projection_status": {"EXECUTABLE": "DISPLAY_NOT_VERIFIED", "FORECAST": None},
        "engineering": {
            "target_seconds": 900,
            "elapsed_seconds": None,
            "within_target": None,
            "display_by_shift_start": None,
            "reason": "DISPLAY_NOT_VERIFIED",
        },
    }
    assert (
        data["window"]["plan_and_dashboard_ready_utc"]
        == trace["window"]["plan_and_dashboard_ready_utc"]
    )
    assert data["window"]["minutes"] == "20.0" and data["window"]["late"]
    assert {"owner", "output_sha", "lease_until"}.isdisjoint(data["steps"][0])
    token = client.get("/api/v1/context").get_json()["data"]["csrf_token"]
    mcp = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_pipeline_run", "arguments": {"pipeline_id": pid}},
        },
        headers={"X-CSRF-Token": token},
    )
    assert mcp.get_json()["result"]["structuredContent"] == body
    assert _client(services, "ie").get(path).status_code == 200
    assert _client(services, "supply").get(path).status_code == 403
    assert client.get(path + "?scope=elsewhere").status_code == 400
    assert client.get(path + "?limit=1&limit=2").status_code == 400
    assert client.get(path[:-1]).status_code == 400
    assert client.post(path, json={}).status_code == 405
    assert client.get("/api/v1/pipeline-runs/PIP-" + DIGEST).status_code == 404

    with store.transaction("pipelines:" + request.scope) as tx:
        tx["runs"][pid]["report_sha"] = "b" * 64
    assert client.get(path).status_code == 503


def test_source_headers_require_exact_scope_and_dataset(instance):
    services, request = instance
    store = services.repositories.plans.store
    path = "/api/v1/source-runs/" + RUN
    client = _client(services, "quality")
    assert client.get(path).status_code == 404
    with store.transaction("source:" + RUN) as tx:
        tx.update(run={"id": RUN, "scope": request.scope + " "}, datasets={}, gaps=[])
    assert client.get(path).status_code == 404
    with store.transaction("source:" + RUN) as tx:
        tx["run"]["scope"] = request.scope
        tx["gaps"] = [{"code": "CALENDAR_NO_DAYS_LEFT", "detail": "private"}] * 2
    body = client.get(path)
    assert body.get_json()["data"] == {"datasets": [], "gap_counts": {"CALENDAR_NO_DAYS_LEFT": 2}}
    assert b"private" not in body.data
    with store.transaction("source:" + RUN) as tx:
        tx["datasets"] = {"cs_windows": {"dataset": {"name": "cs_windows", "run_id": "RUN-" + DIGEST}}}
    assert client.get(path).status_code == 503
    assert _client(services, "mechanic-a05").get(path).status_code == 403


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_sql_source_run_status(_disposable):
    from focus.data.acquisition import acquire_admit
    from tests.integration.test_publication_sql import _roles
    from tests.integration.test_source_run_sql import setup

    req, deps = setup(_disposable)
    result = acquire_admit(req, deps)
    assert result.status == "COMPLETE"
    with _roles(_disposable, deps.settings) as roles:
        reader = roles["reader"]
        store = reader.repositories.plans.store
        assert source_headers(store, req.scope + " ", result.run_id) is None
        response = _client(reader, "quality").get("/api/v1/source-runs/" + result.run_id)
        assert response.status_code == 200
        data = response.get_json()["data"]
        assert len(data["datasets"]) == 46
        assert {d["name"]: d["rows"] for d in data["datasets"]}["clock_observations"] == 5
        assert all(
            set(d)
            == {
                "name",
                "source_object",
                "mandatory",
                "receipt_status",
                "rows",
                "freshness_hours",
                "source_timezone",
            }
            for d in data["datasets"]
        )
        assert "gap_counts" in data


def test_window_measured_from_stage_receipt_as_of(tmp_path):
    """A81, A141. Simulated plant clock for the real synthetic source-to-project path."""
    from focus.codec import strict_loads
    from focus.pipeline_source import create_request
    from tests.integration.test_pipeline_flow import worker
    from tests.integration.test_pipeline_source import CUT as shift_cut
    from tests.integration.test_pipeline_source import staged

    class ShiftClock:
        at = shift_cut + timedelta(seconds=60)

        def now(self):
            return self.at

    clock = ShiftClock()
    settings = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "source"})
    services = build_services(settings, clock=clock)
    request = create_request(
        services,
        "gate-window",
        stage_receipt=staged(tmp_path / "stage.json"),
        max_moves=0,
        solver_enabled=False,
    )
    assert request.cutoff == shift_cut
    ctx = services, request
    for seconds, role in [(60, "source"), (420, "app"), (960, "stager")]:
        clock.at = shift_cut + timedelta(seconds=seconds)
        result = worker(ctx, role).run_role()
        assert result["status"] == "ok", result

    def elapsed_before_finalize(checkpoint):
        if checkpoint == "manifest":
            clock.at = shift_cut + timedelta(seconds=1092)

    clock.at = shift_cut + timedelta(seconds=1078)
    signer = worker(ctx, "signer", checkpoint=elapsed_before_finalize)
    result = signer.run_role(step="sign_accept_executable")
    assert result["status"] == "ok", result
    row = next(s for s in signer.steps() if s.name == "sign_accept_executable")
    receipt = strict_loads(row.receipt)
    assert datetime.fromisoformat(receipt["accepted_at_utc"]) == shift_cut + timedelta(seconds=1078)
    assert datetime.fromisoformat(receipt["finalized_at_utc"]) == shift_cut + timedelta(seconds=1092)
    metrics = signer.status()["window"]
    assert metrics["minutes"] == "18.2" and metrics["within_budget"] and not metrics["late"]
    assert metrics["warn"] and not metrics["page"]
    assert metrics["pipeline_overhead_seconds"] == 60
    assert metrics["step_seconds"]["stage_sources"] == "41.2"

    clock.at = shift_cut + timedelta(minutes=21)
    app = worker(ctx, "app")
    result = app.run_role(step="project_executable")
    assert result["status"] == "ok", result
    trace = app.status()
    assert trace["window"] == metrics
    assert trace["projection_status"]["EXECUTABLE"] == "READ_MODEL_VERIFIED"
    assert trace["engineering"]["reason"] == "AUTHORIZED_DISPLAY_UNOBSERVED"
    assert trace["engineering"]["within_target"] is None
    assert datetime.fromisoformat(
        trace["engineering"]["earlier_pull_or_cut_utc"]
    ) == shift_cut - timedelta(seconds=7)
    saved = app.store.status(request.scope, request.pipeline_id)
    assert saved == trace


@pytest.mark.parametrize(("known", "steering"), [(0, "none"), (25, "partial"), (50, "full")])
def test_status_report_cost_steering_sentence(instance, known, steering):
    """A76. Persist a real forecast objective, including line lists and rates held unknown."""
    from types import SimpleNamespace

    from focus.economics.evaluator import JobDisposition, JobRelease, aircraft_completions, line_costs
    from focus.economics.registry import EconomicsRegistry
    from tests.unit.test_economics_evaluator import DUE, _job, _missing, _status, _term

    services, request = instance
    terms = {
        line: _term(line, "100") if line <= known else _missing(line, "NO_EFFECTIVE_TERM")
        for line in range(50, 0, -1)
    }
    jobs = [_job(line, "A") for line in terms]
    releases = {job.job_id: JobRelease(DUE + 1) for job in jobs}
    completions = aircraft_completions(jobs, {}, releases, terms)
    registry = EconomicsRegistry(terms, services.policies.planning)
    plan = SimpleNamespace(
        purpose="FORECAST",
        costs=line_costs(registry, completions, DUE - 1),
        completions=completions,
        dispositions={job.job_id: JobDisposition("SCHEDULED") for job in jobs},
    )
    objective = _status(plan, terms, jobs, DUE - 1)
    result = _persist(
        services,
        request,
        (
            _completed("acquire_admit", ACQUIRE),
            _completed("schedule_forecast", {**SCHEDULE, "objective": objective}),
        ),
    )
    row = result["objective"]["FORECAST"]
    assert row == objective and row["cost_steering"] == steering
    assert row["cost_known"] == row["rate_known"] == known
    assert row["aircraft_without_rate"] == list(range(known + 1, 51))
    assert row["cost_unknown_by_reason"] == ({"NO_EFFECTIVE_TERM": 50 - known} if known < 50 else {})
    assert ("plan was not chosen on cost" in row["message"]) is (known == 0)
    saved = services.repositories.plans.store.get("pipelines:" + request.scope)["runs"][
        request.pipeline_id
    ]
    assert saved["steering_forecast"] == steering


def test_source_headers_use_only_one_bounded_summary(instance, monkeypatch):
    from pathlib import Path

    from focus.codec import strict_loads

    services, request = instance
    store = services.repositories.plans.store
    run_slot = "source:" + RUN
    name = "cs_windows"
    private = "not-a-public-field"
    header = {
        "name": name,
        "run_id": RUN,
        "source_object": "WEB_APP.CS_WINDOWS",
        "mandatory": True,
        "receipt_status": "ROWS",
        "rows_captured": 375000,
        "freshness_hours": None,
        "source_timezone": "UTC",
        "content_sha": DIGEST,
    }
    with store.transaction("capture:synthetic:" + DIGEST) as tx:
        tx["gzip"] = private * 1024
    with store.transaction(run_slot) as tx:
        tx.update(
            run={"id": RUN, "scope": request.scope},
            manifest={"private": private * 75000},
            datasets={name: {"dataset": header, "receipt": {"private": private}, "gzip_sha": DIGEST}},
            gaps=[{"code": "UNKNOWN", "detail": private}] * 1000,
        )
    client = _client(services, "quality")
    folder = store._folder(run_slot)
    head = folder / "HEAD"
    pointer = strict_loads(head.read_bytes())
    projection = folder / (pointer["headers"]["sha"] + ".headers")
    assert 0 < projection.stat().st_size < 1024
    assert (folder / (pointer["sha"] + ".json")).stat().st_size > 1_000_000
    assert private.encode() not in projection.read_bytes()
    reads = []
    original = Path.open

    def guard(path, *args, **kw):
        if path.is_relative_to(store.path):
            assert path in {head, projection}
            reads.append(path)
        return original(path, *args, **kw)

    with monkeypatch.context() as check:
        check.setattr(Path, "open", guard)
        check.setattr(
            "focus.data.fixture_store._load", lambda *_: pytest.fail("loaded the full revision")
        )
        response = client.get("/api/v1/source-runs/" + RUN)
        assert reads == [head, projection]
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["datasets"][0]["rows"] == 375000 and data["gap_counts"] == {"UNKNOWN": 1000}
    assert private.encode() not in response.data and DIGEST.encode() not in response.data
    projection.write_bytes(projection.read_bytes().replace(b"375000", b"123456"))
    assert client.get("/api/v1/source-runs/" + RUN).status_code == 503


@pytest.mark.parametrize("legacy_size", [256, 1_048_580])
def test_source_headers_legacy_revision_is_bounded_read_only(instance, legacy_size):
    from focus.codec import strict_loads
    from focus.data.fixture_store import _pointer

    services, request = instance
    store = services.repositories.plans.store
    slot = "source:" + RUN
    with store.transaction(slot) as tx:
        tx.update(
            run={"id": RUN, "scope": request.scope},
            manifest={"private": "x" * legacy_size},
            datasets={},
            gaps=[],
        )
    path = store._folder(slot) / "HEAD"
    pointer = strict_loads(path.read_bytes())
    legacy = _pointer(slot, pointer["version"], pointer["sha"])
    path.write_bytes(legacy)
    assert store.get(slot)["run"]["id"] == RUN
    result = _client(services, "quality").get("/api/v1/source-runs/" + RUN)
    if legacy_size == 256:
        assert result.get_json()["data"] == {"datasets": [], "gap_counts": {}}
    else:
        assert result.status_code == 503
    assert path.read_bytes() == legacy


def test_newer_steps_mark_report_stale_until_next_save(instance, store, monkeypatch):
    """A worker may crash after a claim or completion but before saving its summary."""
    from focus.commands import _runtime_status
    from focus.pipeline_cli import command

    base, req = instance
    if not isinstance(store, SqlStore):
        store = base.repositories.plans.store
    request = replace(req, scope=f"SITE=DEMO;PROGRAM={uuid4().hex}", payload=b'{"part":"plan"}')
    services = replace(
        base,
        settings=replace(base.settings, scope_key=request.scope),
        repositories=RuntimeRepositories(store),
    )
    repo = Pipelines(store, clock=FixedClock(CUT))
    spec = StepDefinition("acquire_admit", 1, "source")
    scope, pid = request.scope, request.pipeline_id
    assert not repo.ensure(request, (spec,))
    prior = report(services, request, repo.steps(scope, pid), ())
    repo.save_status(scope, pid, prior)
    assert repo.status(scope, pid) == prior
    lease = repo.claim(
        scope,
        pid,
        spec,
        role="source",
        owner="source-worker",
        expected_version=1,
        lease_seconds=300,
        max_attempts=3,
    )
    assert repo.status(scope, pid) == {**prior, "stale": True}
    receipt = canonical_bytes({"cutoff": CUT})
    repo.complete(lease, sha256(receipt).hexdigest(), receipt, 150)
    assert repo.status(scope, pid) == {**prior, "stale": True}
    assert repo.status(scope + " ", pid) is None
    client = _client(services)
    path = "/api/v1/pipeline-runs/" + pid
    body = client.get(path).get_json()
    assert body["status"] == "stale" and body["reasons"][0]["code"] == "PIPELINE_STATUS_STALE"
    assert body["data"]["status_report_summary"]["version"] == prior["version"]
    if not isinstance(store, SqlStore):
        # The SQL harness exports a loopback connection even while running
        # its fixture variant. Keep the CLI on this variant's own store.
        monkeypatch.setattr("focus.pipeline_cli.load_settings", lambda: services.settings)
        assert command(["--key", request.key, "--status"])["stale"]
        assert _runtime_status(services.settings)["latest_pipeline"]["stale"]
    with pytest.raises(SqlError, match="CONTENDED"):
        repo.save_status(scope, pid, prior)
    latest = report(services, request, repo.steps(scope, pid), repo.outbox_for(scope, pid))
    repo.save_status(scope, pid, latest)
    assert repo.status(scope, pid) == latest
    fresh = client.get(path).get_json()
    assert fresh["status"] == "ready" and fresh["reasons"] == []
    assert fresh["data"]["status_report_summary"]["state"] == "completed"
