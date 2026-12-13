"""Stage 03 runtime assembly, public readiness and command storage boundaries."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from focus.clock import FixedClock, SystemClock
from focus.codec import NaiveDatetimeError
from focus.config import load_settings
from focus.data.runtime_store import RuntimeRepositories
from focus.policy import PolicyError
from focus.runtime import (
    FixtureRepositories,
    Heads,
    PlanHead,
    SourceHead,
    UnavailableRepositories,
    WorkerRun,
    build_services,
)
from focus.web.api import cancel_run, enqueue, get_run, readiness
from focus.web.envelope import ApiError
from focus.web.operations import REGISTRY
from focus.web.security import RequestContext, fixture_identity

_NOW = datetime(2026, 10, 26, 10, tzinfo=UTC)


def test_fixture_build_never_opens_store(tmp_path):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path / "unused")})
    services = build_services(cfg)
    assert isinstance(services.repositories, RuntimeRepositories)
    assert services.clock.now() == _NOW
    assert services.policies.planning.policy_key == cfg.policy_id
    with pytest.raises(FrozenInstanceError):
        services.settings = cfg
    health = readiness(services)
    assert health["status"] == "not_ready"
    assert [item["code"] for item in health["reasons"]] == ["NO_SOURCE_RUN", "NO_ACCEPTED_PLAN"]
    assert not list(tmp_path.iterdir())


def test_clock_injection_and_utc():
    local = _NOW.astimezone(timezone(timedelta(hours=-4)))
    clock = FixedClock(local)
    assert clock.now().tzinfo is UTC
    assert clock.now() == _NOW
    assert SystemClock().now().tzinfo is UTC
    with pytest.raises(NaiveDatetimeError):
        FixedClock(_NOW.replace(tzinfo=None))
    services = build_services(load_settings({}), clock=clock)
    assert services.clock is clock


def test_runtime_cannot_use_fixture_bundles_live():
    with pytest.raises(PolicyError) as exc:
        build_services(load_settings({"FOCUS_MODE": "live"}))
    assert exc.value.code == "POLICY_MODE_MISMATCH"


def test_injected_unavailable_repository_has_no_fallback():
    repos = UnavailableRepositories()
    services = build_services(load_settings({}), repositories=repos)
    assert services.repositories is repos
    result = readiness(services)
    assert result["status"] == "not_ready"
    assert result["checks"]["repository"]["available"] is False
    assert result["reasons"][0]["code"] == "REPOSITORY_UNAVAILABLE"


def test_readiness_checks_head_binding_and_scope():
    settings = load_settings({})
    source = SourceHead("RUN-" + "1" * 64, 3, _NOW, _NOW)
    plan = PlanHead("PLN-" + "2" * 64, 7, _NOW, True)
    repos = FixtureRepositories({settings.scope_key: Heads(source=source, executable=plan)})
    services = build_services(settings, repositories=repos)
    assert readiness(services)["status"] == "ready"
    assert (
        readiness(replace(services, settings=replace(settings, scope_key="other")))["status"]
        == "not_ready"
    )
    bad = Heads(source=source, executable=replace(plan, manifest_ok=False))
    mismatch = replace(services, repositories=FixtureRepositories({settings.scope_key: bad}))
    assert readiness(mismatch)["reasons"][0]["code"] == "READ_MODEL_MISSING"


def test_concurrent_requests_insert_once_and_are_private():
    runs = FixtureRepositories().worker_runs
    row = WorkerRun(
        run_id="WRK-" + "e" * 64,
        scope_key="demo",
        requested_by="a",
        kind="test",
        role="app",
        idempotency_key="same-key",
        request_payload=b"{}",
        budget_seconds=8,
        created_at=_NOW,
    )
    with ThreadPoolExecutor(max_workers=4) as threads:
        receipts = list(threads.map(runs.insert, [row] * 16))
    assert sum(not replayed for _, replayed in receipts) == 1
    assert runs.get(row.run_id, scope_key="demo", requested_by="a") == row
    assert runs.get(row.run_id, scope_key="demo", requested_by="b") is None
    assert runs.get(row.run_id, scope_key="other", requested_by=None) is None
    assert runs.request_cancel(row.run_id, _NOW, scope_key="demo", requested_by="b") is None
    cancelled = runs.request_cancel(row.run_id, _NOW, scope_key="demo", requested_by="a")
    assert cancelled.status == "queued"
    assert cancelled.cancel_requested_at == _NOW
    assert runs.insert(row) == (cancelled, True)


def test_run_view_hides_request_and_operators_cannot_cancel_without_manager(tmp_path):
    settings = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)})
    services = build_services(settings)
    owner = RequestContext(fixture_identity("lead-prod-a", settings), settings, services, "req-test")
    command = replace(REGISTRY["cancel_run"], name="test_enqueue")
    body = {"idempotency_key": "example-01", "budget_seconds": 2}
    submitted = enqueue(owner, command, {}, body)
    assert submitted["reasons"][0]["code"] == "QUEUED"
    assert "example-01" not in str(submitted)
    assert owner.subject not in str(submitted)
    params = {"run_id": submitted["data"]["run_id"]}
    owner = replace(owner, services=build_services(settings))
    assert enqueue(owner, command, {}, body)["data"]["replayed"]
    with pytest.raises(ApiError, match="IDEMPOTENCY_CONFLICT"):
        enqueue(owner, command, {}, {**body, "budget_seconds": 3})
    for grant in ("source_worker", "signer"):
        identity = replace(owner.identity, subject="other", grants=frozenset({grant}))
        ctx = replace(owner, identity=identity)
        assert get_run(ctx, REGISTRY["get_run"], params, None)["data"] == submitted["data"]
        with pytest.raises(ApiError, match="NOT_FOUND"):
            cancel_run(ctx, REGISTRY["cancel_run"], params, {})
    manager = replace(owner, identity=fixture_identity("manager", settings))
    result = cancel_run(manager, REGISTRY["cancel_run"], params, {})["data"]
    assert result["cancel_requested"] is True
    assert result["status"] == "queued"


def test_finished_run_rejects_cancellation_and_missing_store_is_503():
    settings = load_settings({})
    services = build_services(settings, repositories=FixtureRepositories())
    ctx = RequestContext(fixture_identity("manager", settings), settings, services, "req-test")
    row = WorkerRun(
        run_id="WRK-" + "f" * 64,
        scope_key=settings.scope_key,
        requested_by="other",
        kind="test",
        role="app",
        idempotency_key="key-finished",
        request_payload=b"{}",
        budget_seconds=None,
        created_at=_NOW,
        finished_at=_NOW,
        status="completed",
    )
    services.repositories.worker_runs.insert(row)
    params = {"run_id": row.run_id}
    with pytest.raises(ApiError, match="RUN_NOT_CANCELLABLE") as err:
        cancel_run(ctx, REGISTRY["cancel_run"], params, {})
    assert err.value.http_status == 409
    missing = replace(ctx, services=replace(services, repositories=UnavailableRepositories()))
    with pytest.raises(ApiError, match="REPOSITORY_UNAVAILABLE") as err:
        get_run(missing, REGISTRY["get_run"], params, None)
    assert err.value.http_status == 503
