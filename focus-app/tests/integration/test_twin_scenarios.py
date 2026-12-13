"""A65. Issue isolated scenarios against an actual synthetic dual publication."""

from dataclasses import replace
from fractions import Fraction
from shutil import copytree

import pytest

from focus import workers
from focus.analytics import scenarios
from focus.codec import canonical_bytes, strict_loads
from focus.data.scenario_store import prior_result, read_scenarios
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.economics.types import LineCost
from focus.runtime import build_services
from focus.web.api import enqueue
from focus.web.operations import REGISTRY
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_pipeline_flow import progress, setup

_PLUS_ONE = {"type": "virtual_staffing", "team": "PROD-A", "date": "2026-10-26", "shift": 1, "add": 1}


@pytest.fixture(scope="module")
def published(tmp_path_factory):
    ctx = setup(tmp_path_factory.mktemp("scenario-cut"))
    progress(ctx, "source", "app", "stager", "signer", "app", "stager", "signer", "app")
    return ctx[0]


@pytest.fixture
def app(published, tmp_path):
    copytree(published.settings.runtime_dir, tmp_path, dirs_exist_ok=True)
    return build_services(
        replace(published.settings, runtime_dir=tmp_path, role="app"), clock=published.clock
    )


def _issue(app, changes=None):
    ctx = RequestContext(DEMO_PERSONAS["manager"], app.settings, app, "scenario-test")
    response = enqueue(
        ctx,
        REGISTRY["create_scenario"],
        {},
        {
            "idempotency_key": "scenario-integration",
            "budget_seconds": 120,
            "source_run_id": app.repositories.sources.head(ctx.scope_key).run_id,
            "changes": changes or [_PLUS_ONE],
        },
    )
    return response["data"]["run_id"]


def _protected(app):
    """Fixture receipts share a slot with accepted plans. Exclude only the validator receipts."""
    store = app.repositories.plans.store
    scope = app.settings.scope_key
    publication = store.get("publication:" + scope)
    publication.pop("receipts")
    assert publication["goals"] and set(publication["heads"]) == {"EXECUTABLE", "FORECAST"}
    return canonical_bytes(publication), tuple(
        store.revision_id(slot)
        for slot in (
            "policies",
            "source-head:" + scope,
            "source:" + app.repositories.sources.head(scope).run_id,
            "observations:" + scope,
            "history:" + scope,
            "recognition:" + scope,
        )
    )


def _finish(app, identifier):
    return workers.run_requested(app, "app", identifier, kind="scenario")


def test_scenario_isolation(app, monkeypatch):
    before = _protected(app)
    plans = app.repositories.plans
    store, scope = plans.store, app.settings.scope_key
    identifier = _issue(app)
    run = _finish(app, identifier)
    assert run.status == "completed", run.error_code
    receipt = strict_loads(run.result_receipt)
    assert receipt.keys() == {"status", "scenario_id", "outcome"}
    assert receipt["outcome"] == "COMPLETED"
    row = prior_result(store, run)
    assert row["changes"] == [_PLUS_ONE] and row["scenario_id"] == receipt["scenario_id"]
    result = row["result"]
    assert result["capability"] == "SCENARIO_ONLY"
    assert result["commitments"]["baseline"]["KEPT"] > 0
    assert result["commitments"]["baseline"] == result["commitments"]["scenario"]
    assert len(result["completion"]) == 6
    assert any(
        item["scenario_cost_exact"] is None
        and item["scenario_cost_reasons"]
        and item["delta_cost_exact"] is None
        for item in result["completion"]
    )
    assert any(item["scenario_cost_exact"] == {"num": 0, "den": 1} for item in result["completion"])
    assert row["baseline_candidate_id"] != row["scenario_candidate_id"]
    copies = []
    for arm in ("baseline", "scenario"):
        candidate = row[arm + "_candidate_id"]
        snap_id, policy, purpose = plans.candidate_binding(scope, candidate)
        assert purpose == "SCENARIO" and policy == app.policies.planning.semantic_sha
        doc = strict_loads(plans.read_snapshot(scope, snap_id))
        assert doc["namespace"] == "SCENARIO" and doc["base_snapshot_id"] == row["base_snapshot_id"]
        assert doc["policy_id"] == app.policies.planning.policy_id
        assert doc["changes"] == ([] if arm == "baseline" else [_PLUS_ONE])
        fields = store.get("artifact:" + candidate)["fields"]
        assert 0 < fields["BudgetSeconds"] <= (60 if arm == "baseline" else 120)
        assert fields["Mode"] == "FULL_SOLVE"
        copies.append(snap_id)
        check = plans.validation(scope, result["checks"][arm]["validation_id"])
        assert (
            check.kind == "FINAL"
            and check.candidate_id == candidate
            and check.snapshot_sha == snap_id[4:]
        )
        assert check.valid and check.required_skips == 0 and not check.violations
        assert check.check_counts["E_COMMITMENT"] > 0
        for spoof in ("SCENARIO", "FORECAST", "EXECUTABLE"):
            with pytest.raises(SqlError, match="PURPOSE_NOT_PUBLISHABLE"):
                plans.stage(scope, candidate, spoof, policy, "bad-stage", b"", app.clock.now())
    assert len(set(copies + [row["base_snapshot_id"]])) == 3
    assert row["scenario_snapshot_id"] == copies[1]
    assert _protected(app) == before
    assert read_scenarios(store, scope, "demo:other", row["scenario_id"], allow_all=False) == []
    assert read_scenarios(store, scope + " ", "demo:manager", None, allow_all=True) == []
    [summary] = read_scenarios(store, scope, run.requested_by, None, allow_all=False)
    assert "result" not in summary and "changes" not in summary
    assert summary["baseline_valid"] and summary["scenario_valid"]
    assert summary["changes_summary"] == "virtual_staffing"

    def unexpected(*args, **kwargs):
        pytest.fail("A retry must not reload source data or repeat the solve")

    monkeypatch.setattr(Snapshots, "replay_run", unexpected)
    assert scenarios.execute(app, run) == receipt
    assert _finish(app, identifier).result_receipt == run.result_receipt
    assert prior_result(store, run) == row
    request = strict_loads(run.request_payload)
    request["body"]["changes"][0]["add"] = 2
    with pytest.raises(workers.WorkerError, match="IDEMPOTENCY_CONFLICT"):
        scenarios.execute(app, replace(run, request_payload=canonical_bytes(request)))


def test_scenario_retry_and_cancel(app, monkeypatch):
    before = _protected(app)
    key = _issue(app)
    original = scenarios.run_plan
    entered = []

    def cancel(*args, **kwargs):
        entered.append(kwargs["purpose"])
        assert workers.request_cancel(app, key, requested_by="demo:manager")
        kwargs["cancelled"]()
        return original(*args, **kwargs)

    monkeypatch.setattr(scenarios, "run_plan", cancel)
    run = _finish(app, key)
    assert entered == ["SCENARIO"]
    assert run.status == "cancelled" and run.result_receipt is None
    assert prior_result(app.repositories.plans.store, run) is None
    assert _protected(app) == before


def test_scenario_timeout_preserves_heads_and_never_runs_changed(app, monkeypatch):
    before = _protected(app)
    calls = []
    clock = 1_000_000_000

    def timeout(*args, **kwargs):
        nonlocal clock
        calls.append(kwargs["budget"])
        clock += 61_000_000_000
        assert kwargs["cancelled"]()
        raise scenarios.SchedulingError("CANCELLED")

    monkeypatch.setattr(scenarios, "monotonic_ns", lambda: clock)
    monkeypatch.setattr(scenarios, "run_plan", timeout)
    run = _finish(app, _issue(app))
    assert run.status == "completed" and calls == [60]
    assert strict_loads(run.result_receipt)["outcome"] == "TIMED_OUT"
    row = prior_result(app.repositories.plans.store, run)
    assert row["result"]["status"] == "TIMED_OUT" and row["result"]["completion"] == []
    assert row["baseline_candidate_id"] is None and row["scenario_candidate_id"] is None
    assert scenarios.execute(app, run) == strict_loads(run.result_receipt)
    assert _protected(app) == before


def test_scenario_rederives_authority_before_read_or_replay(app):
    key = _issue(app)
    worker = app.repositories.worker_runs.inspect(app.settings.scope_key, "app", key)[0]
    request = strict_loads(worker.request_payload)
    request["_server"]["requested_by"] = "demo:quality"
    forged = replace(worker, requested_by="demo:quality", request_payload=canonical_bytes(request))
    with pytest.raises(workers.WorkerError, match="FORBIDDEN"):
        scenarios.run_scenario(app, forged)
    request = strict_loads(worker.request_payload)
    request["body"]["changes"][0]["approved"] = True
    with pytest.raises(workers.WorkerError, match="UNSUPPORTED_CHANGE"):
        scenarios.run_scenario(app, replace(worker, request_payload=canonical_bytes(request)))


def test_exact_deltas_are_taken_before_display_rounding():
    def arm(cost):
        terms = LineCost(1, "KNOWN", 1, cost, Fraction(0), cost, None, Fraction(1440) * cost, 100)
        return {"lines": {1: (101, terms)}, "travel": 1, "overtime": 0, "head": None}

    [line] = scenarios._compare(arm(Fraction(1, 3)), arm(Fraction(2, 3)))["completion"]
    assert (line["baseline_cost"], line["scenario_cost"]) == (0, 1)
    assert line["delta_cost_exact"] == Fraction(1, 3)


def test_cancel_during_worker_ack_does_not_expose_a_result(app, monkeypatch):
    key = _issue(app)
    store = app.repositories.plans.store
    save = scenarios.save_result

    def late_cancel(store, run, row, at):
        saved = save(store, run, row, at)
        # A worker can recover a crash after save, but a caller cannot see
        # partial commits until the durable command reports completion.
        assert prior_result(store, run) == saved
        assert not read_scenarios(store, run.scope_key, run.requested_by, None, allow_all=True)
        assert workers.request_cancel(app, key, requested_by=run.requested_by)
        return saved

    monkeypatch.setattr(scenarios, "_solve", lambda *args: None)
    monkeypatch.setattr(scenarios, "save_result", late_cancel)
    run = _finish(app, key)
    assert run.status == "cancelled" and run.result_receipt is None
    assert prior_result(store, run) is None
    assert not read_scenarios(store, run.scope_key, run.requested_by, None, allow_all=True)
    with pytest.raises(workers.RunCancelled):
        scenarios.execute(app, run)


def test_incomparable_plan_heads_or_census_must_not_report_deltas():
    baseline = {"head": "first", "lines": {1: None}, "travel": 0, "overtime": 0}
    for key, value, expected in (
        ("head", "new", "INCUMBENT_CHANGED"),
        ("lines", {}, "CENSUS_MISMATCH"),
    ):
        with pytest.raises(workers.WorkerError, match=expected):
            scenarios._compare(baseline, {**baseline, key: value})
