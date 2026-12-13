"""The same command, lease and step/outbox cases run against both durable stores."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.runtime_store import (
    PipelineRequest,
    Pipelines,
    RuntimeRepositories,
    StepDefinition,
    Workers,
)
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.runtime import Heads, IdempotencyConflict, RunNotCancellable, WorkerRun, build_services
from focus.web.api import enqueue, get_run
from focus.web.operations import REGISTRY
from focus.web.security import RequestContext, fixture_identity

NOW = datetime(2026, 10, 26, 9, 40, 0, 619247, tzinfo=UTC)
RECEIPT = canonical_bytes({"result": "résumé", "count": 2})
A = StepDefinition("acquire_admit", 1, "source")
B = StepDefinition("schedule_executable", 2, "app", (A.name,))
C = StepDefinition("stage_executable", 3, "stager", (B.name,))
D = StepDefinition("sign_accept_executable", 4, "signer", (C.name,))
E = StepDefinition("schedule_forecast", 5, "app", (A.name,), (D.name,))
STEPS = (A, B, C, D, E)


@pytest.fixture
def scope():
    return "SITE=DEMO;PROGRAM=" + uuid4().hex


@pytest.fixture
def command(scope):
    return WorkerRun(
        digest_id("WRK", ("schedule", scope, "key")),
        "schedule",
        scope,
        "key",
        "app",
        "Subject-β",
        canonical_bytes({"job": "démo"}),
        12,
        NOW,
    )


@pytest.fixture
def pipeline(scope):
    return PipelineRequest(
        scope,
        "shift-1",
        NOW.date(),
        1,
        NOW + timedelta(minutes=20),
        NOW,
        "AUTO",
        20,
        canonical_bytes({"source": "fixture"}),
        "contract-v1",
    )


def test_worker_scope_replay_cancellation_and_terminal_state(store, scope, command):
    repo = Workers(store)
    wid = command.run_id
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies = list(pool.map(repo.insert, [command] * 3))
    assert sum(not replay for _, replay in replies) == 1
    assert all(r == command for r, _ in replies)
    with pytest.raises(IdempotencyConflict):
        repo.insert(replace(command, request_payload=b"{}"))
    with pytest.raises(IdempotencyConflict):
        repo.insert(replace(command, requested_by="other"))
    for s, subject in (
        (scope.lower(), None),
        (scope + " ", None),
        (scope, command.requested_by.lower()),
        (scope, command.requested_by + " "),
    ):
        assert repo.get(wid, scope_key=s, requested_by=subject) is None
        assert repo.request_cancel(wid, NOW, scope_key=s, requested_by=subject) is None
    assert repo.get(wid, scope_key=scope, requested_by=command.requested_by) == command
    cancelled = repo.request_cancel(wid, NOW, scope_key=scope, requested_by=command.requested_by)
    assert cancelled.status == "queued" and cancelled.cancel_requested_at == NOW
    assert (
        Workers(store).request_cancel(
            wid, NOW + timedelta(seconds=1), scope_key=scope, requested_by=None
        )
        == cancelled
    )
    assert repo.insert(command) == (cancelled, True)
    lease = repo.claim(scope, wid, role="app", owner="runner", expected_version=1, lease_seconds=300)
    repo.finish(lease, "cancelled", RECEIPT)
    repo.finish(lease, "cancelled", RECEIPT)
    final = Workers(store).get(wid, scope_key=scope, requested_by=None)
    assert (final.status, final.attempts, final.result_receipt) == ("cancelled", 1, RECEIPT)
    with pytest.raises(RunNotCancellable):
        repo.request_cancel(wid, NOW, scope_key=scope, requested_by=None)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.finish(lease, "completed", b"{}")


def test_runtime_explicit_web_submission_and_empty_heads(store, scope):
    cfg = load_settings({})
    repos = RuntimeRepositories(store)
    assert repos.heads(scope) == Heads()
    services = build_services(cfg, repositories=repos)
    ctx = RequestContext(fixture_identity("lead-prod-a", cfg), cfg, services, "test")
    op = replace(REGISTRY["cancel_run"], name="test_enqueue")
    body = {"idempotency_key": uuid4().hex, "budget_seconds": 2}
    submission = enqueue(ctx, op, {}, body)
    assert not submission["data"]["replayed"]
    assert enqueue(ctx, op, {}, body)["data"]["replayed"]
    view = get_run(ctx, REGISTRY["get_run"], {"run_id": submission["data"]["run_id"]}, None)
    assert view["data"] == submission["data"]
    assert body["idempotency_key"] not in str(view)


def _expire(store, lease):
    # Control the fixture clock. SQL's authority is SYSUTCDATETIME(), so age
    # just this test's disposable lease without depending on wall-clock sleeps.
    if isinstance(store, SqlStore):
        with store.transaction() as cur:
            if lease.step:
                table = store.resolve("focus.PipelineStep")
                cur.execute(
                    f"UPDATE {table} SET LeaseUntilUtc='20000101' WHERE PipelineId=%s AND Step=%s",
                    (lease.identifier, lease.step),
                )
            else:
                table = store.resolve("focus.WorkerRun")
                cur.execute(
                    f"UPDATE {table} SET LeaseUntilUtc='20000101' WHERE WorkerRunId=%s",
                    (lease.identifier,),
                )
    return FixedClock(lease.until + timedelta(microseconds=1))


def test_worker_lease_takeover_fences_expired_owner(store, scope, command):
    repo = Workers(store, clock=FixedClock(NOW))
    repo.insert(command)

    def claim(worker, version=1, role="app"):
        return repo.claim(
            scope, command.run_id, role=role, owner=worker, expected_version=version, lease_seconds=120
        )

    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        claim("wrong", role="signer")
    with pytest.raises(SqlError, match="CONTENDED"):
        claim("wrong", version=2)
    with pytest.raises(SqlError, match="CONTENDED"):
        repo.claim(
            scope + " ", command.run_id, role="app", owner="bad", expected_version=1, lease_seconds=120
        )
    first = claim("instance")
    with pytest.raises(SqlError, match="CONTENDED"):
        repo.finish(replace(first, scope=scope.lower()), "completed", RECEIPT)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        repo.finish(replace(first, role="signer"), "completed", RECEIPT)
    with pytest.raises(SqlError, match="LEASED"):
        claim("instance2")
    repo = Workers(store, clock=_expire(store, first))
    with pytest.raises(SqlError, match="LEASE_LOST"):
        repo.finish(first, "completed", RECEIPT)
    second = claim("instance2", first.version)
    assert (second.attempts, second.version) == (2, 3)
    with pytest.raises(SqlError, match="LEASE_LOST"):
        repo.finish(first, "completed", RECEIPT)
    with pytest.raises(SqlError, match="LEASE_LOST"):
        repo.finish(replace(second, owner=second.owner + " "), "completed", RECEIPT)
    repo.finish(second, "failed", RECEIPT, error_code="SOURCE_NOT_READY")
    final = repo.get(command.run_id, scope_key=scope, requested_by=None)
    assert final.status == "failed" and final.error_code == "SOURCE_NOT_READY"
    with pytest.raises(SqlError, match="ALREADY_COMPLETED"):
        claim("instance3", second.version)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.finish(second, "failed", b"{}", error_code="SOURCE_NOT_READY")


def _take(repo, p, step, version=1, owner="runner", role=None):
    return repo.claim(
        p.scope,
        p.pipeline_id,
        step,
        role=role or step.role,
        owner=owner,
        expected_version=version,
        lease_seconds=120,
        max_attempts=2,
    )


def test_pipeline_concurrent_claim_takeover_and_single_event(store, pipeline):
    p = pipeline
    repo = Pipelines(store, clock=FixedClock(NOW))
    assert not repo.ensure(p, STEPS)
    assert Pipelines(store).ensure(p, STEPS)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.ensure(replace(p, payload=b"{}"), STEPS)
    assert repo.steps(p.scope.lower(), p.pipeline_id) == ()
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        _take(repo, p, A, role="app")
    with pytest.raises(SqlError, match="BLOCKED"):
        _take(repo, p, B)

    def attempt(owner):
        try:
            return _take(repo, p, A, owner=owner)
        except SqlError as e:
            assert e.code == "LEASED"

    with ThreadPoolExecutor(max_workers=3) as pool:
        leases = list(filter(None, pool.map(attempt, ["runner1", "runner2", "runner3"])))
    (first,) = leases
    row = repo.steps(p.scope, p.pipeline_id)[0]
    assert row.input_sha == sha256(b"").hexdigest() and row.lease == first
    repo = Pipelines(store, clock=_expire(store, first))
    second = _take(repo, p, A, version=first.version, owner="recovery")
    assert second.attempts == 2
    with pytest.raises(SqlError, match="LEASE_LOST"):
        repo.complete(first, "a" * 64, RECEIPT, 3)
    assert repo.outbox(p.scope) == ()
    repo.complete(second, "a" * 64, RECEIPT, 3)
    repo.complete(second, "a" * 64, RECEIPT, 3)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.complete(second, "a" * 64, b"{}", 3)
    with pytest.raises(SqlError, match="ALREADY_COMPLETED"):
        _take(repo, p, A)
    (event,) = Pipelines(store).outbox(p.scope)
    assert event.key == f"pipeline:{p.pipeline_id}:{A.name}" and event.topic == "step.completed"
    assert strict_loads(event.payload) == {
        "pipeline_id": p.pipeline_id,
        "step": A.name,
        "output_sha": "a" * 64,
    }
    assert repo.outbox(p.scope.lower()) == ()
    assert not repo.mark_delivered(p.scope + " ", event.key, "dispatcher", NOW)
    assert not repo.mark_delivered(p.scope, event.key + " ", "dispatcher", NOW)
    assert repo.mark_delivered(p.scope, event.key, "dispatcher", NOW)
    assert not repo.mark_delivered(p.scope, event.key, "duplicate", NOW)
    assert repo.outbox(p.scope, pending_only=True) == ()
    assert repo.outbox(p.scope) == (replace(event, delivered_by="dispatcher", delivered_at=NOW),)


@pytest.mark.parametrize("retryable", [False, True])
def test_pipeline_retry_limit_hard_needs_and_after_only_ordering(store, pipeline, retryable):
    p = pipeline
    repo = Pipelines(store)
    repo.ensure(p, STEPS)
    repo.complete(_take(repo, p, A), "a" * 64, RECEIPT, 17)
    with pytest.raises(SqlError, match="BLOCKED"):
        _take(repo, p, E)
    lease = _take(repo, p, B)
    before = repo.steps(p.scope, p.pipeline_id)
    assert before[1].input_sha == sha256(b"a" * 64).hexdigest()
    assert before[0].receipt == RECEIPT
    if retryable:
        repo.fail(lease, "LOCK_TIMEOUT", retryable=True, max_attempts=2)
        rows = repo.steps(p.scope, p.pipeline_id)
        assert all(row.status == "pending" for row in rows[1:])
        assert rows[1].error_code == "LOCK_TIMEOUT" and rows[1].lease is None
        lease = _take(repo, p, B, rows[1].version)
    repo.fail(
        lease,
        "LOCK_TIMEOUT" if retryable else "EXECUTABLE_INVALID",
        retryable=retryable,
        max_attempts=2,
    )
    rows = repo.steps(p.scope, p.pipeline_id)
    assert [r.status for r in rows] == ["completed", "failed", "blocked", "blocked", "pending"]
    assert rows[1].error_code == ("EXHAUSTED" if retryable else "EXECUTABLE_INVALID")
    assert rows[2].error_code == rows[3].error_code == B.name
    assert all(r.lease is None for r in rows)
    assert _take(repo, p, E)
    assert len(repo.outbox(p.scope)) == 1


def test_step_input_sha_is_ordered_output_text(store, pipeline):
    p = pipeline
    repo = Pipelines(store)
    branch = StepDefinition("branch", 2, "app")
    join = StepDefinition("join_outputs", 3, "app", (branch.name, A.name))
    repo.ensure(p, (A, branch, join))
    repo.complete(_take(repo, p, A), "a" * 64, RECEIPT, 10)
    repo.complete(_take(repo, p, branch), "b" * 64, RECEIPT, 20)
    _take(repo, p, join)
    assert repo.steps(p.scope, p.pipeline_id)[2].input_sha == sha256(b"b" * 64 + b"a" * 64).hexdigest()


def test_abort_rolls_back_step_receipt_and_outbox_together(store, pipeline, monkeypatch):
    repo = Pipelines(store)
    repo.ensure(pipeline, STEPS)
    lease = _take(repo, pipeline, A)
    transaction = store.transaction

    @contextmanager
    def abort(*args):
        with transaction(*args) as unit:
            yield unit
            raise SqlError("SIMULATED_ABORT")

    with monkeypatch.context() as patch:
        patch.setattr(store, "transaction", abort)
        with pytest.raises(SqlError, match="SIMULATED_ABORT"):
            repo.complete(lease, "a" * 64, RECEIPT, 7)
    row = Pipelines(store).steps(pipeline.scope, pipeline.pipeline_id)[0]
    assert row.lease == lease and row.receipt is None and row.output_sha is None
    assert repo.outbox(pipeline.scope) == ()
    repo.complete(lease, "a" * 64, RECEIPT, 7)
    assert len(repo.outbox(pipeline.scope)) == 1
