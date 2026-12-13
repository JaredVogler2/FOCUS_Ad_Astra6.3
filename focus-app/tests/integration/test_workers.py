"""Stage 20 command lifecycle, authority, isolation and recovery."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from threading import Event
from uuid import uuid4

import pytest

from focus import workers
from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.runtime import RunNotCancellable, build_services
from focus.web.operations import WORKER_KINDS


@pytest.fixture
def svc(tmp_path):
    return build_services(load_settings({"FOCUS_ROLE": "app", "FOCUS_RUNTIME_DIR": str(tmp_path)}))


def submit(services, *, kind="scenario", key="demo", actor="planner", body=None):
    return workers.enqueue(
        kind,
        services.settings.scope_key,
        key,
        body if body is not None else {"budget_seconds": 1},
        actor,
        services=services,
    )


def test_idempotent_enqueue_and_conflict(svc):
    first, replayed = submit(svc, body={"budget_seconds": 12, "changes": {}})
    assert not replayed and first.status == "queued"
    restarted = build_services(svc.settings)
    assert submit(restarted, body={"changes": {}, "budget_seconds": 12}) == (first, True)
    for actor, seconds in (("planner", 13), ("other", 12)):
        with pytest.raises(workers.WorkerError, match="IDEMPOTENCY_CONFLICT") as error:
            submit(restarted, actor=actor, body={"changes": {}, "budget_seconds": seconds})
        assert error.value.http_status == 409


@pytest.mark.parametrize("seconds", [99999, False, -1, 0, "3"])
def test_budget_above_max_refused(svc, seconds):
    with pytest.raises(
        workers.WorkerError, match="BUDGET_TOO_LARGE" if seconds == 99999 else "INVALID_BUDGET"
    ) as error:
        submit(svc, body={"budget_seconds": seconds})
    assert error.value.http_status == 422
    assert not svc.repositories.worker_runs.ready(svc.settings.scope_key, "app", ["scenario"])


def test_cancel_is_cooperative(svc):
    # A controlled scenario handler uses real
    # worker checkpoints, concurrent requests and a durable repository.
    observed, release = Event(), Event()
    job, _ = submit(svc)
    heads = svc.repositories.heads(job.scope_key)

    def scenario(services, run):
        assert run.status == "running"
        observed.set()
        assert release.wait(timeout=10)
        workers.checkpoint(services, run)
        pytest.fail("cancelled worker went beyond its checkpoint")

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(workers.run_once, svc, "app", handlers={"scenario": scenario})
        try:
            assert observed.wait(timeout=10)
            other = build_services(svc.settings)
            assert workers.request_cancel(other, job.run_id, requested_by="wrong") is None
            row = workers.request_cancel(other, job.run_id, requested_by="planner")
            assert row.status == "running" and row.cancel_requested_at is not None
            assert workers.request_cancel(other, job.run_id, requested_by="planner") == row
        finally:
            release.set()
        final = task.result(timeout=10)
    assert final.status == "cancelled" and final.result_receipt is None and final.error_code is None
    assert svc.repositories.heads(job.scope_key) == heads
    with pytest.raises(RunNotCancellable):
        workers.request_cancel(svc, job.run_id, requested_by="planner")


def test_scoped_worker_selection_and_null_cancellation(store):
    # Also runs against the disposable SQL harness when opted in.
    cfg = replace(load_settings({"FOCUS_ROLE": "app"}), scope_key="worker-β-" + uuid4().hex)
    services = build_services(cfg, repositories=RuntimeRepositories(store))
    run, _ = submit(services)
    repo = services.repositories.worker_runs
    assert repo.ready(run.scope_key, "app", ["scenario"]) == [(run.run_id, 1)]
    assert repo.ready(run.scope_key, "app", ["schedule"]) == []
    assert repo.ready(run.scope_key + " ", "app", ["scenario"]) == []
    assert repo.ready(run.scope_key, "evaluator", ["scenario"]) == []
    assert repo.inspect(run.scope_key, "app", run.run_id) == (run, 1)
    pending, _ = submit(services, key="deferred", kind="twin_build", body={})
    workers.request_cancel(services, pending.run_id, requested_by=pending.requested_by)
    assert repo.ready(run.scope_key, "evaluator", []) == [(pending.run_id, 1)]
    evaluator = replace(services, settings=replace(services.settings, role="evaluator"))
    assert workers.run_once(evaluator, "evaluator").status == "cancelled"
    lease = workers.claim_run(services, "app", run.run_id, owner="agent")
    workers.request_cancel(services, run.run_id, requested_by=run.requested_by)
    # Last possible race: cancel after the handler's final poll, before finish.
    repo.finish(lease, "completed", canonical_bytes({"status": "ok"}))
    final, version = repo.inspect(run.scope_key, "app", run.run_id)
    assert final.status == "cancelled" and final.result_receipt is None and version == 3
    repo.finish(lease, "cancelled", None)
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.finish(lease, "completed", b"{}")


def test_uninstalled_handlers_and_other_roles_do_not_execute(svc, monkeypatch):
    assert all(workers.KINDS[k].handler for k in ("twin_build", "scenario", "explanation"))
    monkeypatch.setattr(
        workers, "KINDS", dict(workers.KINDS, twin_build=workers.WorkerKind("evaluator"))
    )
    for op, (kind, role) in WORKER_KINDS.items():
        if op != "test_enqueue":
            assert workers.KINDS[kind].role == role
    row, _ = submit(svc, kind="twin_build", body={"plan_id": digest_id("PLN", "test")})
    assert workers.run_once(svc, "app") is None
    assert (
        workers.run_once(replace(svc, settings=replace(svc.settings, role="evaluator")), "evaluator")
        is None
    )
    assert svc.repositories.worker_runs.inspect(row.scope_key, "evaluator", row.run_id) == (row, 1)
    with pytest.raises(workers.WorkerError, match="ROLE_MISMATCH"):
        workers.run_once(svc, "evaluator")
    for role in ("web", "source", "signer", "stager", "gridiron", "retention"):
        other = replace(svc, settings=replace(svc.settings, role=role))
        with pytest.raises(workers.WorkerError, match="ROLE_MISMATCH"):
            submit(other)
        with pytest.raises(workers.WorkerError, match="ROLE_MISMATCH"):
            workers.run_once(other, "app")


def test_concurrent_consumers_and_expired_lease(svc):
    row, _ = submit(svc)
    repo = svc.repositories.worker_runs
    repo.clock = FIXTURE_CLOCK
    old = workers.claim_run(svc, "app", row.run_id, owner="previous")
    assert not repo.ready(row.scope_key, "app", ["scenario"])
    repo.clock = FixedClock(old.until + timedelta(microseconds=1))
    calls = []

    def once(_):
        def handle(_, run):
            calls.append(run.run_id)
            return {"status": "ok", "observations": 12}

        return workers.run_once(svc, "app", handlers={"scenario": handle})

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = [row for row in pool.map(once, range(5)) if row is not None]
    assert len(results) == 1 and results[0].attempts == 2
    assert calls == [row.run_id]
    assert strict_loads(results[0].result_receipt) == {"status": "ok", "observations": 12}
    with pytest.raises(SqlError, match="IDEMPOTENCY_CONFLICT"):
        repo.finish(old, "completed", b"{}")


def test_exact_pipeline_replay_and_recovery(svc):
    key = "pipeline:" + digest_id("PIP", "pipeline") + ":EXECUTABLE"
    opts = {"source_run": digest_id("RUN", "cut"), "purpose": "EXECUTABLE", "budget_seconds": 5}
    job, _ = submit(svc, key=key, kind="schedule", actor="pipeline", body=opts)
    assert workers.run_once(svc, "app") is None
    old = workers.claim_run(svc, "app", job.run_id, owner="old")
    runs = []

    def schedule(_, run):
        runs.append(run.run_id)
        return {"status": "ok", "candidate_id": digest_id("CND", "test"), "worker_run_id": run.run_id}

    assert workers.schedule_for_pipeline(svc, key, opts, handler=schedule) == {
        "status": "blocked",
        "code": "LEASED",
    }
    svc.repositories.worker_runs.clock = FixedClock(old.until + timedelta(seconds=1))
    first = workers.schedule_for_pipeline(svc, key, opts, handler=schedule)
    assert first["status"] == "ok"
    assert (
        workers.schedule_for_pipeline(build_services(svc.settings), key, opts, handler=schedule)
        == first
    )
    assert runs == [job.run_id]
    with pytest.raises(workers.WorkerError, match="IDEMPOTENCY_CONFLICT"):
        workers.schedule_for_pipeline(svc, key, {**opts, "budget_seconds": 6}, handler=schedule)


def test_cli_role_cancellation_and_idle(svc, monkeypatch):
    monkeypatch.setenv("FOCUS_ROLE", "app")
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(svc.settings.runtime_dir))
    job, _ = submit(svc, kind="schedule", body={"source_run": "private-input"})
    workers.request_cancel(svc, job.run_id, requested_by="planner")
    assert workers.cli_worker(["--role", "signer", "--once"])["code"] == "ROLE_MISMATCH"
    report = workers.cli_worker(["--role", "app", "--once"])
    assert report["status"] == "ok" and report["counts"]["cancelled"] == 1
    assert "private-input" not in str(report)
    assert (
        workers.cli_worker(["--role", "app", "--loop", "--max-runs", "2", "--interval-seconds", "0"])[
            "status"
        ]
        == "blocked"
    )
    assert workers.cli_worker(["--role", "app", "--once", "--loop"])["status"] == "invalid"


def test_invalid_handler_and_private_inputs_never_become_receipts(svc):
    submit(svc)

    def broken(_, run):
        raise RuntimeError("private-input")

    result = workers.run_once(svc, "app", handlers={"scenario": broken})
    assert result.status == "failed" and result.error_code == "WORKER_FAILED"
    assert b"private-input" not in result.result_receipt


def test_ready_does_not_load_payloads(svc, monkeypatch):
    repo = svc.repositories.worker_runs
    for i in range(5):
        submit(svc, key=f"request-{i}")
    with repo.store.transaction("publication:unused") as tx:
        tx["large"] = "*".join(["data"] * 5000)
    monkeypatch.setattr("focus.data.fixture_store._load", lambda *_: pytest.fail("read a payload"))
    assert len(repo.ready(svc.settings.scope_key, "app", ["scenario"], limit=3)) == 3


def test_durable_web_schedule_has_no_publication_authority(svc):
    """Use the web command adapter with an injected operation ahead of stage 26."""
    from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
    from focus.data.snapshot_store import Snapshots
    from focus.data.source_store import Sources
    from focus.web import api
    from focus.web.operations import REGISTRY
    from focus.web.security import RequestContext, fixture_identity

    store = svc.repositories.sources.store
    cfg = replace(svc.settings, role="source")
    deps = Dependencies(cfg, svc.policies, Sources(store, clock=FIXTURE_CLOCK), Snapshots(store))
    source = acquire_admit(
        AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "worker"), deps
    )
    assert source.outcome == "PROMOTED"
    cfg = replace(cfg, role="web")
    op = replace(REGISTRY["cancel_run"], name="create_schedule_run")
    body = {
        "idempotency_key": "web-key",
        "source_run_id": source.run_id,
        "budget_seconds": 1,
        "policy_id": svc.policies.planning.policy_id,
        "purpose": "EXECUTABLE",
    }
    web = build_services(cfg)
    request = RequestContext(fixture_identity("manager", cfg), cfg, web, "request")
    queued = api.enqueue(request, op, {}, body)["data"]
    assert queued["status"] == "queued"
    with pytest.raises(workers.WorkerError, match="ROLE_MISMATCH"):
        workers.run_once(web, "app")
    final = workers.run_once(svc, "app")
    assert final.run_id == queued["run_id"]
    assert final.status == "completed", final.error_code
    saved = strict_loads(final.request_payload)
    assert saved["body"] == body
    assert saved["_server"]["requested_by"] == request.subject
    receipt = strict_loads(final.result_receipt)
    assert receipt["candidate_id"].startswith("CND-") and receipt["status"] == "ok"
    assert "objective" not in receipt and "aircraft_outcomes" not in receipt
    assert svc.repositories.plans.read_candidate(cfg.scope_key, receipt["candidate_id"])
    assert svc.repositories.heads(cfg.scope_key).executable is None
    assert api.enqueue(request, op, {}, body)["data"]["replayed"] is True
    assert workers.run_once(svc, "app") is None


def test_forged_web_schedule_rejected_before_load(svc):
    request = {
        "op": "create_schedule_run",
        "_server": {"requested_by": "other", "grants": ["manager"]},
        "body": {"budget_seconds": 10, "idempotency_key": "demo"},
    }
    submit(svc, kind="schedule", body=request)
    job = workers.run_once(svc, "app")
    assert job.status == "failed" and job.error_code == "INVALID_SCHEDULE_REQUEST"


def test_cancel_before_installation_does_not_wait_for_handler(svc, monkeypatch):
    monkeypatch.setattr(workers, "KINDS", dict(workers.KINDS, scenario=workers.WorkerKind("app")))
    run, _ = submit(svc)
    assert workers.run_once(svc, "app") is None
    workers.request_cancel(svc, run.run_id, requested_by=run.requested_by)
    cancelled = workers.run_once(svc, "app")
    assert cancelled.status == "cancelled" and cancelled.result_receipt is None
