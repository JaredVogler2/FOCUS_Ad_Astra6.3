"""Durable, role-specific command workers. Web commands can only enqueue work.

Pipeline scheduling reserves an exact run key. Ordinary workers never drain these
reservations or invoke any staging, signing or acceptance step.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from time import sleep
from types import MappingProxyType
from uuid import uuid4

from focus.codec import canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser, demo_clock
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.runtime_store import Lease, RuntimeRepositories
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id
from focus.runtime import (
    IdempotencyConflict,
    RepositoryUnavailable,
    Services,
    WorkerRun,
    build_services,
)
from focus.web.api import command_budget_allowed


class RunCancelled(Exception):
    """A cooperative checkpoint observed a durable request."""


class WorkerError(Exception):
    def __init__(self, code: str, http_status: int = 409):
        self.code = code
        self.http_status = http_status
        super().__init__(code)


type Handler = Callable[[Services, WorkerRun], dict]


@dataclass(frozen=True, slots=True)
class WorkerKind:
    role: str
    handler: Handler | None = None


def _schedule(services, run):
    from focus.engine.max.optimizer.orchestrator import worker_schedule

    options = strict_loads(run.request_payload)
    if "op" not in options:
        return worker_schedule(services, run)
    # Map the web command only after checking the saved authority. The raw
    # command remains in the repository, which disqualifies it for publication.
    try:
        authority = options["_server"]
        body = options["body"]
        if (
            set(options) != {"op", "body", "_server"}
            or options["op"] != "create_schedule_run"
            or authority["requested_by"] != run.requested_by
            or not isinstance(authority["grants"], list)
            or not set(authority["grants"]) & {"manager", "source_worker", "scenario_planner"}
            or set(body)
            - {"idempotency_key", "source_run_id", "policy_id", "budget_seconds", "purpose"}
            or body["idempotency_key"] != run.idempotency_key
            or body["budget_seconds"] != run.budget_seconds
            or body["policy_id"] != services.policies.planning.policy_id
        ):
            raise WorkerError("INVALID_SCHEDULE_REQUEST", 422)
        request = {
            "source_run": require_id(body["source_run_id"], "RUN"),
            "purpose": body.get("purpose", "EXECUTABLE"),
            "policy": body["policy_id"],
            "budget_seconds": body["budget_seconds"],
        }
    except (KeyError, ValueError, TypeError):
        raise WorkerError("INVALID_SCHEDULE_REQUEST", 422) from None
    result = worker_schedule(services, replace(run, request_payload=canonical_bytes(request)))
    # The run endpoint is also visible to non-economic readers.
    return {
        k: result[k]
        for k in ("status", "code", "candidate_id", "worker_run_id", "stop_reason")
        if k in result
    }


def _dispatch(services, run):
    from focus.publication.dispatch import worker_dispatch_check

    return worker_dispatch_check(services, run)


def _ie_review(services, run):
    from focus.ie_review import execute

    return execute(services, run)


def _observation(services, run):
    from focus.performance.commands import execute

    return execute(services, run)


def _rebuild(services, run):
    from focus.publication.projections import worker_rebuild

    return worker_rebuild(services, run)


def _scenario(services, run):
    from focus.analytics.scenarios import execute

    return execute(services, run)


def _explanation(services, run):
    from focus.explanations.pipeline import execute

    return execute(services, run)


def _twin(services, run):
    from focus.analytics.twin import execute

    return execute(services, run)


def _weekly(services, run):
    from focus.orchestration import queued_week

    return queued_week(services, run)


KINDS = MappingProxyType(
    {
        "schedule": WorkerKind("app", _schedule),
        "scenario": WorkerKind("app", _scenario),
        "twin_build": WorkerKind("evaluator", _twin),
        "dispatch_check": WorkerKind("app", _dispatch),
        "rebuild_projection": WorkerKind("signer", _rebuild),
        "ie_review": WorkerKind("app", _ie_review),
        "explanation": WorkerKind("app", _explanation),
        "amendment": WorkerKind("evaluator", _observation),
        "disruption_claim": WorkerKind("evaluator", _observation),
        "excusal_decision": WorkerKind("evaluator", _observation),
        "reported_observation": WorkerKind("evaluator", _observation),
        "gridiron_rebuild_week": WorkerKind("gridiron", _weekly),
    }
)
ROLES = tuple(sorted({entry.role for entry in KINDS.values()}))


def _role(services, role):
    if role not in ROLES or services.settings.role != role:
        raise WorkerError("ROLE_MISMATCH", 403)


def _check_budget(services, seconds):
    if not command_budget_allowed(seconds, services.policies.planning):
        code = "BUDGET_TOO_LARGE" if type(seconds) is int and seconds > 0 else "INVALID_BUDGET"
        raise WorkerError(code, 422)


def enqueue(
    kind: str, scope: str, idempotency_key: str, request: dict, requested_by: str, *, services: Services
) -> tuple[WorkerRun, bool]:
    """Trusted service entry. The web uses its separate server-authorized envelope."""
    if scope != services.settings.scope_key or not (
        services.settings.role == "app"
        or (services.settings.role == "evaluator" and kind == "twin_build")
    ):
        raise WorkerError("ROLE_MISMATCH", 403)
    if kind not in KINDS or type(request) is not dict:
        raise WorkerError("INVALID_WORKER_REQUEST", 422)
    if not requested_by or not idempotency_key:
        raise WorkerError("INVALID_WORKER_REQUEST", 422)
    seconds = request.get("budget_seconds")
    _check_budget(services, seconds)
    workers = services.repositories.worker_runs
    run = WorkerRun(
        digest_id("WRK", (kind, scope, idempotency_key)),
        kind,
        scope,
        idempotency_key,
        KINDS[kind].role,
        requested_by,
        canonical_bytes(request),
        seconds,
        workers.clock.now(),
    )
    try:
        return workers.insert(run)
    except IdempotencyConflict:
        raise WorkerError("IDEMPOTENCY_CONFLICT", 409) from None


def request_cancel(services: Services, run_id: str, *, requested_by: str) -> WorkerRun | None:
    """Requester's cancellation. The authenticated web endpoint handles manager overrides."""
    if not requested_by or services.settings.role not in {"web", "app"}:
        raise WorkerError("ROLE_MISMATCH", 403)
    workers = services.repositories.worker_runs
    return workers.request_cancel(
        require_id(run_id, "WRK"),
        workers.clock.now(),
        scope_key=services.settings.scope_key,
        requested_by=requested_by,
    )


def _current(services, role, run_id):
    _role(services, role)
    row = services.repositories.worker_runs.inspect(services.settings.scope_key, role, run_id)
    if row is None:
        raise WorkerError("RUN_NOT_FOUND", 404)
    run, version = row
    if (
        run.kind not in KINDS
        or KINDS[run.kind].role != role
        or run.run_id != digest_id("WRK", (run.kind, run.scope_key, run.idempotency_key))
    ):
        raise WorkerError("ROLE_MISMATCH", 403)
    return run, version


def checkpoint(services: Services, run: WorkerRun) -> None:
    """Long-running handlers poll this between bounded units of work."""
    current, _ = _current(services, run.role, run.run_id)
    if current.cancel_requested_at is not None:
        raise RunCancelled()
    if current.status != "running" or current.attempts != run.attempts:
        raise WorkerError("LEASE_LOST")


def claim_run(
    services: Services, role: str, run_id: str, *, owner: str, expected_version: int | None = None
) -> Lease:
    from focus.orchestration import lease_seconds

    run, version = _current(services, role, run_id)
    if expected_version is not None and expected_version != version:
        raise WorkerError("CONTENDED")
    _check_budget(services, run.budget_seconds)
    duration = lease_seconds(services.policies.planning)
    # Large command budgets exclude loading, validation and durable writes.
    # Reserve whole lease intervals covering the requested time plus overhead.
    if run.budget_seconds:
        duration *= 1 + run.budget_seconds // duration
    return services.repositories.worker_runs.claim(
        run.scope_key,
        run.run_id,
        role=role,
        owner=owner,
        expected_version=version,
        lease_seconds=duration,
    )


def _execute(services, lease, handler):
    workers = services.repositories.worker_runs
    run, version = _current(services, lease.role, lease.identifier)
    if run.status != "running" or version != lease.version:
        raise WorkerError("LEASE_LOST")
    try:
        checkpoint(services, run)
        result = handler(services, run)
        checkpoint(services, run)
        if result.get("code") == "CANCELLED":
            raise RunCancelled()
        if result.get("status") != "ok":
            raise WorkerError(result.get("code") or "WORKER_FAILED")
        status, error, receipt = "completed", None, canonical_bytes(result)
    except RunCancelled:
        status, error, receipt = "cancelled", None, None
    except Exception as exc:  # noqa: BLE001 - isolate every handler at the durable command boundary
        # Persist only a bounded stable reason, never exception text, SQL or inputs.
        error = getattr(exc, "code", None)
        if not isinstance(error, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", error):
            error = "WORKER_FAILED"
        status = "failed"
        receipt = canonical_bytes({"status": "error", "code": error})
    workers.finish(lease, status, receipt, error_code=error)
    completed, _ = _current(services, lease.role, lease.identifier)
    return completed


def schedule_for_pipeline(
    services: Services,
    idempotency_key: str,
    request: dict,
    *,
    requested_by: str = "pipeline",
    owner: str | None = None,
    handler: Handler | None = None,
) -> dict:
    """Reconcile by the immutable worker request before any further solve."""
    _role(services, "app")
    run, _ = enqueue(
        "schedule",
        services.settings.scope_key,
        idempotency_key,
        request,
        requested_by,
        services=services,
    )
    if run.status in {"queued", "running"}:
        try:
            lease = claim_run(services, "app", run.run_id, owner=owner or uuid4().hex)
        except SqlError as exc:
            if exc.code not in {"CONTENDED", "ALREADY_COMPLETED", "LEASED", "EXHAUSTED"}:
                raise
            run, _ = _current(services, "app", run.run_id)
            if run.status in {"queued", "running"}:
                return {"status": "blocked", "code": exc.code}
        else:
            run = _execute(services, lease, handler or _schedule)
    if run.status == "cancelled":
        return {"status": "blocked", "code": "CANCELLED"}
    if not run.result_receipt:
        raise WorkerError("WORKER_RECEIPT_MISMATCH")
    receipt = strict_loads(run.result_receipt)
    if run.status == "completed":
        if (
            receipt.get("worker_run_id") != run.run_id
            or receipt.get("status") != "ok"
            or run.error_code
            or not receipt.get("candidate_id")
        ):
            raise WorkerError("WORKER_RECEIPT_MISMATCH")
        require_id(receipt["candidate_id"], "CND")
    elif run.status != "failed" or not run.error_code or run.error_code != receipt.get("code"):
        raise WorkerError("WORKER_RECEIPT_MISMATCH")
    return receipt


def run_requested(services: Services, role: str, run_id: str, *, kind: str) -> WorkerRun:
    """Run just one durable analytics command. Never drain another caller's queue."""
    row, version = _current(services, role, require_id(run_id, "WRK"))
    if kind not in {"twin_build", "scenario", "explanation"} or row.kind != kind:
        raise WorkerError("ROLE_MISMATCH", 403)
    if row.status not in {"queued", "running"}:
        return row
    handler = KINDS[kind].handler
    if not handler:
        raise WorkerError("HANDLER_UNAVAILABLE")
    try:
        lease = claim_run(services, role, run_id, owner=uuid4().hex, expected_version=version)
    except (SqlError, WorkerError) as exc:
        if exc.code not in {"CONTENDED", "ALREADY_COMPLETED", "LEASED", "EXHAUSTED"}:
            raise
        row, _ = _current(services, role, run_id)
        return row
    return _execute(services, lease, handler)


def run_once(
    services: Services,
    role: str,
    *,
    owner: str | None = None,
    handlers: Mapping[str, Handler] | None = None,
) -> WorkerRun | None:
    _role(services, role)
    workers = services.repositories.worker_runs
    kinds = {
        k: (handlers or {}).get(k, entry.handler) for k, entry in KINDS.items() if entry.role == role
    }
    # The queue also returns cancelled requests for deferred kinds, so they
    # can be finalized without starting a handler.
    enabled = [k for k, handler in kinds.items() if handler is not None]
    for run_id, version in workers.ready(services.settings.scope_key, role, enabled):
        try:
            lease = claim_run(
                services, role, run_id, owner=owner or uuid4().hex, expected_version=version
            )
        except (WorkerError, SqlError) as exc:
            if exc.code == "EXHAUSTED":
                # The repository atomically closed a crashed last claimant.
                # Report it once, without invoking the command again.
                finished, _ = _current(services, role, run_id)
                if finished.status in {"failed", "cancelled"}:
                    return finished
                raise
            if exc.code in {"ALREADY_COMPLETED", "CONTENDED", "LEASED"}:
                continue
            raise
        run, _ = _current(services, role, run_id)
        return _execute(services, lease, kinds[run.kind])
    return None


def run_loop(
    services: Services,
    role: str,
    *,
    interval_seconds: int = 5,
    max_runs: int = 100,
    handlers: Mapping[str, Handler] | None = None,
) -> dict:
    """Bound polling and memory. Never retain request or result payloads in the loop."""
    _role(services, role)
    if max_runs < 1 or interval_seconds < 0:
        raise InvalidArguments()
    counts = {"completed": 0, "cancelled": 0, "failed": 0}
    owner = uuid4().hex
    last = None
    for attempt in range(max_runs):
        run = run_once(services, role, owner=owner, handlers=handlers)
        if run is None:
            if attempt + 1 < max_runs:
                sleep(interval_seconds)
            continue
        counts[run.status] += 1
        last = {"run_id": run.run_id, "kind": run.kind, "status": run.status, "code": run.error_code}
    processed = sum(counts.values())
    return {
        "status": "error" if counts["failed"] else "ok" if processed else "blocked",
        "role": role,
        "processed": processed,
        "counts": counts,
        "last_run": last,
    }


@_guard
def cli_worker(argv):
    parser = _Parser("worker")
    parser.add_argument("--role", required=True, choices=ROLES)
    parser.add_argument("--closed-demo", action="store_true")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--once", action="store_true")
    group.add_argument("--loop", action="store_true")
    parser.add_argument("--interval-seconds", type=int, default=5)
    parser.add_argument("--max-runs", type=int, default=100)
    args = parser.parse_args(argv)
    if args.max_runs < 1 or args.interval_seconds < 0:
        raise InvalidArguments()
    try:
        cfg = load_settings()
        if cfg.role != args.role:
            return {"status": "error", "code": "ROLE_MISMATCH"}
        store = fixture_store(cfg)
        if store is None:
            return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
        return run_loop(
            build_services(
                cfg, repositories=RuntimeRepositories(store), clock=demo_clock(cfg, args.closed_demo)
            ),
            args.role,
            interval_seconds=args.interval_seconds,
            max_runs=1 if args.once else args.max_runs,
        )
    except RepositoryUnavailable:
        return {"status": "unavailable", "code": "REPOSITORY_UNAVAILABLE"}
    except (SqlError, WorkerError) as exc:
        return {"status": "error", "code": exc.code}
