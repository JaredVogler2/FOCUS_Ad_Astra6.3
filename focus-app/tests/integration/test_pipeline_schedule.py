"""Real scheduling workers, durable retries and purpose-specific time guards."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from itertools import count

import pytest

from focus import pipeline_schedule as steps
from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.data import snapshot_builder
from focus.data.sql import SqlError
from focus.engine import schedule_cli
from focus.engine.max.optimizer import orchestrator
from focus.pipeline_source import create_request, next_cut_utc
from focus.pipeline_status import report
from focus.policy import Policy
from focus.validation.plan import REQUIRED_CHECKS
from tests.integration.test_pipeline_status import _completed
from tests.integration.validator_cases import change, prepare


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    return prepare(tmp_path_factory.mktemp("schedule-pipeline"))


def _inputs(app, snap, key, **options):
    request = create_request(
        app, key, cutoff=snap.cutoff, **{"max_moves": 0, "solver_enabled": False, **options}
    )
    return request, {
        "source_run_id": snap.source_run_id,
        "snapshot_id": snap.id,
        "snapshot_sha": snap.content_sha,
        "cutoff": snap.cutoff.isoformat().replace("+00:00", "Z"),
    }


def _clean(result, snap):
    assert result["status"] == "ok"
    assert result["jobs"] == len(snap.census.jobs) == sum(result["dispositions"].values())
    assert result["source_run_id"] == snap.source_run_id and result["snapshot_id"] == snap.id
    assert result["global_optimality_proven"] is False
    assert result["criticality"]["aircraft"] == result["objective"]["aircraft"] > 0
    final = result["validation"]
    assert final["valid"] and final["required_skips"] == final["violations"] == 0
    for name in REQUIRED_CHECKS:
        proof = final["coverage"][name]
        assert proof["required"] and proof["status"] in {"CHECKED", "VACUOUS"}


def test_per_purpose_budgets_and_completed_worker_replay(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "budgets", max_moves=2)
    policy_map = Policy.map

    def budget(policy, key):
        if key == "optimizer.budget_seconds_by_purpose":
            return {"EXECUTABLE": 7}  # Forecast must use the policy fallback.
        return policy_map(policy, key)

    monkeypatch.setattr(Policy, "map", budget)
    results = {}
    for purpose, seconds in (
        ("EXECUTABLE", 7),
        ("FORECAST", snap.policy.int("optimizer.budget_seconds")),
    ):
        result = steps.schedule_step(app, request, purpose, admission)
        _clean(result, snap)
        results[purpose] = result
        search = result["search"]
        assert search["budget_seconds"] == search["requested_budget_seconds"] == seconds
        assert search["max_moves"] == search["moves"] == 2
        assert search["max_repairs"] == snap.policy.int("optimizer.max_repairs")
        assert search["stop_reason"] == "MOVE_LIMIT" and search["repeatable"]
        run = app.repositories.worker_runs.get(
            result["worker_run_id"], scope_key=request.scope, requested_by="pipeline"
        )
        assert run.status == "completed" and run.attempts == 1
        payload = strict_loads(run.result_receipt)
        assert payload["candidate_id"] == result["candidate_id"]
        assert "aircraft_outcomes" not in payload and "assignment_commitments" not in payload
        assert "commitment_results" not in payload and type(payload["assignments"]) is int
    assert results["EXECUTABLE"]["worker_run_id"] != results["FORECAST"]["worker_run_id"]
    assert results["EXECUTABLE"]["candidate_id"] != results["FORECAST"]["candidate_id"]
    # Crash after finish and before pipeline completion. Even after shift change,
    # reconcile the exact artifact rather than spending the budget a second time.
    monkeypatch.setattr(steps, "worker_schedule", lambda *_: pytest.fail("replayed solver"))
    late = replace(app, clock=FixedClock(snap.cutoff + timedelta(days=1)))
    for purpose, previous in results.items():
        assert steps.schedule_step(late, request, purpose, admission) == previous
    changed, _ = _inputs(app, snap, "budgets", max_moves=3)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        steps.schedule_step(app, changed, "EXECUTABLE", admission)


def test_search_split_reported(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "short-budget", budget_seconds=1, max_moves=3)
    run_plan = schedule_cli.run_plan

    def timed(*args, **kwargs):
        # Advance only the optimizer's elapsed-time source to exercise the boundary
        # deterministically. The scheduler and all independent validation still run.
        return run_plan(*args, **kwargs, clock=count(step=250_000_000).__next__)

    monkeypatch.setattr(schedule_cli, "run_plan", timed)
    result = steps.schedule_step(app, request, "EXECUTABLE", admission)
    _clean(result, snap)
    search = result["search"]
    assert search["first_pass_ms"] > Decimal(search["first_pass_budget_share"]) * 1000
    assert search["search_share"] == format(
        Decimal(search["search_ms"]) / (search["first_pass_ms"] + search["search_ms"]), ".6f"
    )
    assert search["moves"] == search["accepted_moves"] == 0
    assert search["stop_reason"] == "DEADLINE" and not search["repeatable"]
    assert "FIRST_PASS_OVER_BUDGET" in search["flags"]
    status = report(app, request, (_completed("schedule_executable", result),), ())
    assert status["search"]["EXECUTABLE"]["flags"] == search["flags"]


def test_repair_fallback_to_full_solve(admitted, tmp_path, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "no-incumbent", planning="repair")
    absent = steps.schedule_step(app, request, "EXECUTABLE", admission)
    _clean(absent, snap)
    assert absent["mode_ran"] == "FULL_SOLVE" and absent["mode_reason"] == "REPAIR_NO_INCUMBENT"

    app, _, snap = import_module("evidence.17.previous_shift").prepare(tmp_path, "EXECUTABLE")
    request, admission = _inputs(app, snap, "automatic")
    repaired = steps.schedule_step(app, request, "EXECUTABLE", admission)
    _clean(repaired, snap)
    assert repaired["mode_ran"] == "REPAIR" and repaired["mode_reason"] == "AUTO_REPAIR"
    assert repaired["search"]["stop_reason"] == "REPAIR" and repaired["planning"]["kept"] > 0
    build = orchestrator.build_candidate

    def incomplete_crew(*args, **kwargs):
        candidate = build(*args, **kwargs)
        if candidate.mode != "REPAIR":
            return candidate
        target = next(a for a in candidate.assignments if len(a.crew) > 1)
        return change(
            candidate,
            assignments=tuple(
                replace(a, crew=a.crew[:1]) if a == target else a for a in candidate.assignments
            ),
        )

    monkeypatch.setattr(orchestrator, "build_candidate", incomplete_crew)
    request, admission = _inputs(app, snap, "invalid-repair")
    fallback = steps.schedule_step(app, request, "EXECUTABLE", admission)
    _clean(fallback, snap)
    assert fallback["mode_ran"] == "FULL_SOLVE" and fallback["mode_reason"] == "REPAIR_INVALID"
    assert fallback["planning"]["repair_rejection"]["code"] == "FINAL_VALIDATION_FAILED"
    assert b"DEMO-A1-" not in canonical_bytes(fallback)


@pytest.mark.parametrize(
    ("shift", "age", "reason"), [(1, None, "FULL_SOLVE_SHIFT"), (2, 13, "INCUMBENT_TOO_OLD")]
)
def test_daily_or_stale_full_solve_retains_drift(tmp_path, shift, age, reason):
    app, _, snap = import_module("evidence.17.previous_shift").prepare(
        tmp_path, "FORECAST", shift=shift, age_hours=age
    )
    request, admission = _inputs(app, snap, "daily")
    result = steps.schedule_step(app, request, "FORECAST", admission)
    _clean(result, snap)
    assert result["mode_ran"] == "FULL_SOLVE" and result["mode_reason"] == reason
    assert result["search"]["drift"] == result["planning"]["drift"]


def test_forecast_reserves_ten_minutes_after_loading(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "limited-forecast")
    deadline = next_cut_utc(request, snap.policy) - timedelta(minutes=10)

    class Clock:
        now_utc = deadline - timedelta(seconds=9)

        def now(self):
            return self.now_utc

    clock = Clock()
    late = replace(app, clock=clock)
    rebuild = snapshot_builder.rebuild_from_run

    def loaded(*args, **kwargs):
        snapshot = rebuild(*args, **kwargs)
        clock.now_utc += timedelta(seconds=5)
        return snapshot

    monkeypatch.setattr(snapshot_builder, "rebuild_from_run", loaded)
    result = steps.schedule_step(late, request, "FORECAST", admission)
    _clean(result, snap)
    search = result["search"]
    assert search["requested_budget_seconds"] == 30 and search["budget_seconds"] == 4
    assert search["forecast_deadline_utc"] == deadline.isoformat().replace("+00:00", "Z")
    request, admission = _inputs(app, snap, "expired-forecast")
    with pytest.raises(SqlError, match="FORECAST_WINDOW_EXPIRED"):
        steps.schedule_step(late, request, "FORECAST", admission)
    monkeypatch.setattr(snapshot_builder, "rebuild_from_run", lambda *_: pytest.fail("expired"))
    request, admission = _inputs(app, snap, "expired-at-entry")
    with pytest.raises(SqlError, match="FORECAST_WINDOW_EXPIRED"):
        steps.schedule_step(late, request, "FORECAST", admission)


def test_bound_to_scope_admission_and_maximums(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "refusals")
    monkeypatch.setattr(app.repositories.worker_runs, "insert", lambda *_: pytest.fail("enqueued"))
    for role in ("web", "signer"):
        other = replace(app, settings=replace(app.settings, role=role))
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            steps.schedule_step(other, request, "EXECUTABLE", admission)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        steps.schedule_step(app, replace(request, scope="other"), "FORECAST", admission)
    with pytest.raises(SqlError, match="SNAPSHOT_NOT_ADMITTED"):
        steps.schedule_step(app, request, "EXECUTABLE", {**admission, "snapshot_sha": "0" * 64})
    with pytest.raises(SqlError, match="CUTOFF_MISMATCH"):
        steps.schedule_step(app, request, "EXECUTABLE", {**admission, "cutoff": "different"})
    for key, number, code in (
        ("budget_seconds", 99999, "BUDGET_TOO_LARGE"),
        ("max_moves", snap.policy.int("optimizer.max_neighborhood_moves") + 1, "INVALID_SEARCH_BOUND"),
    ):
        data = {**strict_loads(request.payload), key: number}
        with pytest.raises(SqlError, match=code):
            steps.schedule_step(
                app, replace(request, payload=canonical_bytes(data)), "FORECAST", admission
            )


def test_transient_failure_creates_only_one_retry_worker(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "transient")
    launch = steps.worker_schedule
    calls = []

    def one_failure(svc, run):
        calls.append(run.run_id)
        if len(calls) == 1:
            raise SqlError("LOCK_TIMEOUT")
        return launch(svc, run)

    monkeypatch.setattr(steps, "worker_schedule", one_failure)
    with pytest.raises(SqlError, match="LOCK_TIMEOUT"):
        steps.schedule_step(app, request, "EXECUTABLE", admission)
    result = steps.schedule_step(app, request, "EXECUTABLE", admission)
    _clean(result, snap)
    assert steps.schedule_step(app, request, "EXECUTABLE", admission) == result
    assert len(set(calls)) == len(calls) == 2 and result["worker_run_id"] == calls[1]
    stored = app.repositories.worker_runs.get(
        calls[0], scope_key=request.scope, requested_by="pipeline"
    )
    assert stored.status == "failed" and stored.error_code == "LOCK_TIMEOUT"


def test_cancelled_worker_never_completes_schedule_step(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "cancel")
    calls = []
    workers = app.repositories.worker_runs

    def cancel(svc, run):
        calls.append(run.run_id)
        workers.request_cancel(
            run.run_id, workers.clock.now(), scope_key=run.scope_key, requested_by=run.requested_by
        )
        return orchestrator.worker_schedule(svc, run)

    monkeypatch.setattr(steps, "worker_schedule", cancel)
    for _ in range(2):
        with pytest.raises(SqlError, match="CANCELLED"):
            steps.schedule_step(app, request, "EXECUTABLE", admission)
    assert len(calls) == 1
    row = workers.get(calls[0], scope_key=request.scope, requested_by="pipeline")
    assert row.status == "cancelled" and row.result_receipt is None


def test_expiry_during_forecast_stops_before_persistence(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "during-forecast")
    deadline = next_cut_utc(request, snap.policy) - timedelta(minutes=10)

    class Clock:
        now_utc = deadline - timedelta(seconds=10)

        def now(self):
            return self.now_utc

    clock = Clock()
    first_pass = orchestrator.MaxOptimizer._first_pass

    def expired(*args, **kwargs):
        result = first_pass(*args, **kwargs)
        clock.now_utc = deadline
        return result

    monkeypatch.setattr(orchestrator.MaxOptimizer, "_first_pass", expired)
    monkeypatch.setattr(schedule_cli, "persist", lambda *a, **kw: pytest.fail("expired plan"))
    with pytest.raises(SqlError, match="FORECAST_WINDOW_EXPIRED"):
        steps.schedule_step(replace(app, clock=clock), request, "FORECAST", admission)


def test_replay_rechecks_the_exact_final_receipt(admitted, monkeypatch):
    app, snap = admitted
    request, admission = _inputs(app, snap, "receipt-binding")
    row = steps.schedule_step(app, request, "EXECUTABLE", admission)
    plans = app.repositories.plans
    valid = plans.validation(request.scope, row["validation"]["id"])
    monkeypatch.setattr(plans, "validation", lambda *_: replace(valid, snapshot_sha="0" * 64))
    monkeypatch.setattr(steps, "worker_schedule", lambda *_: pytest.fail("second solve"))
    with pytest.raises(SqlError, match="SCHEDULE_RECEIPT_MISMATCH"):
        steps.schedule_step(app, request, "EXECUTABLE", admission)
