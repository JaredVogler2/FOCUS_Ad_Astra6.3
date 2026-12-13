"""Check bounded worker execution and independent validator lineage before storage."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import SettingsError, load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine import schedule_cli as cli
from focus.engine.max.optimizer.orchestrator import SchedulingError, solve
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    root = tmp_path_factory.mktemp("schedule-budget")
    cfg = load_settings(
        {"FOCUS_RUNTIME_DIR": str(root), "FOCUS_ROLE": "app", "FOCUS_WORKER_BUDGET_SECONDS": "61"}
    )
    store = FixtureStore(root / cfg.scenario_id)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "schedule-budget")
    result = acquire_admit(request, deps)
    assert result.outcome == "PROMOTED"
    snapshot = rebuild_from_run(
        result.run_id,
        deps.repo,
        deps.policy,
        request.code_ref,
        settings=cfg,
        policy_set=deps.policy_set,
    )
    return cli._fixture_services(cfg, store, result.run_id), snapshot


@pytest.mark.parametrize(("override", "expected"), [(None, 61), ("1800", 1800)])
def test_worker_lease_covers_budget_and_lifecycle_uses_store_time(
    admitted, monkeypatch, override, expected
):
    services, snap = admitted
    repos = services.repositories
    workers = repos.worker_runs
    clock = FixedClock(FIXTURE_CLOCK.now() + timedelta(days=100))
    monkeypatch.setattr(workers, "clock", clock)
    claim = Mock(wraps=workers.claim)
    monkeypatch.setattr(workers, "claim", claim)
    options = {
        "source_run": snap.source_run_id,
        "purpose": "EXECUTABLE",
        "max_moves": 0,
        "planning": "full",
        "solver_enabled": False,
        "budget_seconds": override,
    }
    result = cli._launch(services, options)
    assert result["status"] == "ok", result
    assert result["budget_seconds"] == expected
    assert result["created_at"] == services.clock.now()
    worker = workers.get(result["worker_run_id"], scope_key=snap.scope, requested_by=None)
    assert worker.created_at == worker.started_at == worker.finished_at == clock.now()
    assert worker.budget_seconds == expected
    assert claim.call_args.kwargs["lease_seconds"] > expected
    identity = result["candidate_id"]
    payload = strict_loads(repos.plans.read_candidate(snap.scope, identity))
    full = canonical_bytes({**payload, "id": identity, "sha": identity.removeprefix("CND-")})
    assert result["validation"].kind == "FINAL"
    assert result["validation"].content_sha == sha256(full).hexdigest()


def test_reject_command_budget_before_worker_creation(admitted, monkeypatch):
    services, _ = admitted
    monkeypatch.setattr(
        services.repositories.worker_runs, "insert", lambda _: pytest.fail("queued invalid budget")
    )
    for budget, code in (
        ("1800.01", "BUDGET_TOO_LARGE"),
        ("0", "INVALID_BUDGET"),
        ("nan", "INVALID_BUDGET"),
    ):
        with pytest.raises(SchedulingError, match=code):
            cli._launch(services, {"purpose": "EXECUTABLE", "budget_seconds": budget})
    cfg = replace(services.settings, worker_budget_seconds=1801)
    with pytest.raises(SettingsError, match="OUT_OF_RANGE"):
        cli._launch(replace(services, settings=cfg), {"purpose": "EXECUTABLE"})


def test_worker_reservation_preserves_fractional_budget(admitted):
    services, _ = admitted
    options = {"purpose": "FORECAST", "budget_seconds": "0.01"}
    assert cli._command_budget(services, options, 1) == Decimal("0.01")
    with pytest.raises(SchedulingError, match="WORKER_BUDGET_MISMATCH"):
        cli._command_budget(services, options, 2)


@pytest.fixture(scope="module")
def solved(admitted):
    _, snap = admitted
    worker = SimpleNamespace(
        run_id=digest_id("WRK", ("budget",)), scope_key=snap.scope, budget_seconds=30
    )
    ctx = EngineContext.build(snap, snap.policy, "EXECUTABLE")
    run, plan, check = solve(
        ctx,
        budget_seconds=30,
        max_moves=0,
        max_repairs=0,
        solver_enabled=False,
        worker_run_id=worker.run_id,
    )
    assert run.retained and check.valid
    return snap, worker, run, plan, check


@pytest.mark.parametrize("field", ["id", "snapshot_sha", "policy_sha", "plan_sha", "candidate_id"])
def test_reject_foreign_validation_before_saving_any_path(solved, field):
    snap, worker, run, plan, check = solved
    value = {"id": digest_id("VAL", ("wrong",)), "candidate_id": digest_id("CND", ("wrong",))}.get(
        field, "0" * 64
    )
    wrong = replace(check, **{field: value})
    plans = Mock(limit=512 << 20)
    with pytest.raises(SchedulingError, match="VALIDATION_LINEAGE_MISMATCH"):
        cli.persist(plans, worker, run, plan, wrong, snap.cutoff, snapshot=snap, purpose=plan.purpose)
    plans.put_candidate.assert_not_called()


def test_reject_false_content_hash_even_with_matching_validation_id(solved):
    snap, worker, run, plan, check = solved
    candidate, path = run.retained[0]
    bad = replace(
        path,
        content_sha="0" * 64,
        id=digest_id("VAL", (candidate.id, "PATH", "0" * 64, path.validator_version)),
    )
    poisoned = replace(run, retained=[(candidate, bad), *run.retained[1:]])
    plans = Mock(limit=512 << 20)
    with pytest.raises(SchedulingError, match="CANDIDATE_HASH_MISMATCH"):
        cli.persist(
            plans, worker, poisoned, plan, check, snap.cutoff, snapshot=snap, purpose=plan.purpose
        )
    plans.put_candidate.assert_not_called()


def test_projection_includes_previous_attempt_elapsed_time(solved):
    _, worker, run, plan, _ = solved
    status = {**run.algorithm_status, "planning": {"prior_attempt_ms": 123}}
    assert cli._projection(plan, worker, status)["ElapsedMs"] == 123 + run.first_pass_ms + run.search_ms
