"""Application-role scheduling steps on the pipeline's single admitted cut."""

from __future__ import annotations

from datetime import datetime, timedelta

from focus.codec import canonical_bytes, strict_loads
from focus.data.runtime_store import PipelineRequest
from focus.data.sql import SqlError
from focus.engine.max.optimizer import neighborhoods, repair
from focus.engine.max.optimizer.orchestrator import SchedulingError, _budget, worker_schedule
from focus.ids import digest_id, require_id
from focus.orchestration import max_attempts
from focus.pipeline_source import next_cut_utc
from focus.runtime import Services, WorkerRun
from focus.validation.plan import REQUIRED_CHECKS, VALIDATOR_VERSION
from focus.workers import WorkerError, schedule_for_pipeline

_MODES = {"AUTO": "auto", "FULL_SOLVE": "full", "REPAIR": "repair"}
# Stage 20 §5.8 reserves the last ten minutes before the following cut.
_FORECAST_RESERVE = timedelta(minutes=10)
_RETRYABLE = {"SQL_TRANSIENT", "SQL_UNAVAILABLE", "LOCK_TIMEOUT", "WORKER_FAILED"}


def _options(services, request, purpose, admission):
    policy = services.policies.planning
    payload = strict_loads(request.payload)
    if payload["policy_id"] != policy.policy_id:
        raise SqlError("POLICY_MISMATCH")
    if (
        payload["part"] != "plan"
        or payload["scope"] != request.scope
        or payload["planning"] != _MODES.get(request.mode)
    ):
        raise SqlError("INVALID_PIPELINE_INPUT")
    cut = payload["cutoff"]
    if canonical_bytes(request.cutoff) != canonical_bytes(cut) or cut != admission.get("cutoff", cut):
        raise SqlError("CUTOFF_MISMATCH")
    source = require_id(admission["source_run_id"], "RUN")
    snapshot = require_id(admission["snapshot_id"], "SNP")
    if snapshot != "SNP-" + admission["snapshot_sha"]:
        raise SqlError("SNAPSHOT_NOT_ADMITTED")
    moves = payload["max_moves"]
    limit = neighborhoods.max_moves(policy)
    if moves is not None and (type(moves) is not int or not 0 <= moves <= limit):
        raise SqlError("INVALID_SEARCH_BOUND")
    seconds = payload["budget_seconds"]
    if seconds is not None and type(seconds) is not int:
        raise SqlError("INVALID_BUDGET")
    try:
        budget = int(_budget(policy, purpose, seconds))
    except SchedulingError as exc:
        raise SqlError(exc.code) from None
    options = {
        "source_run": source,
        "snapshot_id": snapshot,
        "cutoff": request.cutoff,
        "policy": policy.policy_id,
        "purpose": purpose,
        "planning": payload["planning"],
        "max_moves": limit if moves is None else moves,
        "solver_enabled": payload["solver_enabled"],
        "budget_seconds": budget,
    }
    if purpose == "FORECAST":
        # Never derive the immutable request from "now". A completed run remains
        # recoverable even if the following shift has since started.
        options["forecast_deadline_utc"] = next_cut_utc(request, policy) - _FORECAST_RESERVE
    return options


def _worker_key(services, request, purpose, options):
    """Reuse the worker except after a terminal retryable failure on matching inputs."""
    workers = services.repositories.worker_runs
    base = f"pipeline:{request.pipeline_id}:{purpose}"
    for attempt in range(1, max_attempts(services.policies.planning) + 1):
        key = base if attempt == 1 else f"{base}:{attempt}"
        worker_id = digest_id("WRK", ("schedule", request.scope, key))
        row = workers.get(worker_id, scope_key=request.scope, requested_by="pipeline")
        if row is None or row.status != "failed" or row.error_code not in _RETRYABLE:
            return key, worker_id
        if (
            row.kind != "schedule"
            or row.role != "app"
            or row.idempotency_key != key
            or row.budget_seconds != options["budget_seconds"]
            or row.request_payload != canonical_bytes(options)
            or not row.result_receipt
            or strict_loads(row.result_receipt).get("code") != row.error_code
        ):
            raise SqlError("IDEMPOTENCY_CONFLICT")
    raise SqlError("EXHAUSTED")


def _pipeline_worker(services: Services, run: WorkerRun) -> dict:
    """Persist only a bounded summary. The full job and crew evidence lives in the CND."""
    options = strict_loads(run.request_payload)
    deadline = options.get("forecast_deadline_utc")
    try:
        result = worker_schedule(services, run)
        if result.get("status") != "ok":
            raise SchedulingError(result.get("code", "SCHEDULE_FAILED"))
    except SchedulingError as exc:
        if (
            exc.code == "CANCELLED"
            and deadline
            and services.clock.now() >= datetime.fromisoformat(deadline)
        ):
            raise SqlError("FORECAST_WINDOW_EXPIRED") from None
        if exc.code == "CANCELLED":
            return {"status": "blocked", "code": "CANCELLED"}
        raise
    planning = dict(result["planning"])
    if "repair_rejection" in planning:
        # The validator samples and person identifiers stay with the audited candidate.
        rejected = planning["repair_rejection"]
        planning["repair_rejection"] = {k: rejected[k] for k in ("code", "elapsed_ms")}
    search = {
        k: result[k]
        for k in (
            "budget_seconds",
            "first_pass_budget_share",
            "first_pass_ms",
            "search_ms",
            "search_share",
            "max_moves",
            "moves",
            "stop_reason",
            "repeatable",
        )
    }
    search.update(
        requested_budget_seconds=run.budget_seconds,
        max_repairs=repair.max_repairs(services.policies.planning),
        accepted_moves=len(result["accepted_moves"]),
        flags=result["warnings"],
    )
    if deadline:
        search["forecast_deadline_utc"] = deadline
    if "drift" in planning:
        search["drift"] = planning["drift"]
    return {
        **{
            k: result[k]
            for k in (
                "status",
                "worker_run_id",
                "candidate_id",
                "source_run_id",
                "snapshot_id",
                "purpose",
                "objective",
                "criticality",
                "jobs",
                "phases",
                "assignments",
                "duties",
                "validation",
                "decision_digest",
                "global_optimality_proven",
            )
        },
        "timings_ms": {**result["timings_ms"], **{s.name: s.ms for s in result["stages"]}},
        "solver": result["solver"],
        "planning": planning,
        "mode_ran": planning["ran"],
        "mode_reason": planning["reason"],
        "search": search,
        "dispositions": result["disposition_counts"],
    }


def _receipt(services, request, options, worker_id, result):
    """Check the durable FINAL again on replay, without solving or reading a full plan."""
    if result.get("status") != "ok":
        code = result.get("code") or "SCHEDULE_FAILED"
        if code in {"FINAL_VALIDATION_FAILED", "VALIDATION_COVERAGE_MISMATCH"}:
            code = options["purpose"] + "_INVALID"
        raise SqlError(code)
    checked = services.repositories.plans.validation(request.scope, result["validation"]["id"])
    if (
        result["worker_run_id"] != worker_id
        or result["source_run_id"] != options["source_run"]
        or result["snapshot_id"] != options["snapshot_id"]
        or result["purpose"] != options["purpose"]
        or result["planning"]["requested"] != options["planning"]
        or canonical_bytes(result["planning"]["target_shift"])
        != canonical_bytes(
            {
                "date": request.shift_date,
                "number": request.shift_number,
                "start_utc": request.shift_start,
            }
        )
        or canonical_bytes(result["validation"]) != canonical_bytes(checked)
        or checked.candidate_id != result["candidate_id"]
        or "CND-" + checked.plan_sha != checked.candidate_id
        or "SNP-" + checked.snapshot_sha != options["snapshot_id"]
        or checked.policy_sha != services.policies.planning.semantic_sha
        or checked.kind != "FINAL"
        or checked.stage_id is not None
        or checked.validator_version != VALIDATOR_VERSION
        or checked.id
        != digest_id("VAL", (checked.candidate_id, "FINAL", checked.content_sha, VALIDATOR_VERSION))
    ):
        raise SqlError("SCHEDULE_RECEIPT_MISMATCH")
    if not checked.valid or any(
        group not in checked.coverage
        or not checked.coverage[group].required
        or checked.coverage[group].status not in ("CHECKED", "VACUOUS")
        for group in REQUIRED_CHECKS
    ):
        raise SqlError(options["purpose"] + "_INVALID")
    return {
        **result,
        "validation": {
            "id": checked.id,
            "valid": checked.valid,
            "violations": len(checked.violations),
            "required_skips": checked.required_skips,
            "coverage": result["validation"]["coverage"],
        },
    }


def schedule_step(services: Services, request: PipelineRequest, purpose: str, admission: dict) -> dict:
    """Execute one purpose or recover its completed WorkerRun and candidate ID."""
    if services.settings.role != "app":
        raise SqlError("ROLE_MISMATCH")
    if services.settings.scope_key != request.scope:
        raise SqlError("SCOPE_MISMATCH")
    if purpose not in ("EXECUTABLE", "FORECAST"):
        raise SqlError("INVALID_PURPOSE")
    try:
        options = _options(services, request, purpose, admission)
        key, worker_id = _worker_key(services, request, purpose, options)
        result = schedule_for_pipeline(services, key, options, handler=_pipeline_worker)
        return _receipt(services, request, options, worker_id, result)
    except WorkerError as exc:
        raise SqlError(exc.code) from None
    except (ValueError, TypeError, KeyError) as exc:
        raise SqlError("SCHEDULE_RECEIPT_MISMATCH") from exc
