"""Scoped, read-only host views and command submission (reference 11 §§2, 6–7)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from focus.codec import canonical_bytes, strict_loads
from focus.config import SUPPORT_GRANTS
from focus.ids import digest_id
from focus.policy import Policy
from focus.runtime import (
    Heads,
    IdempotencyConflict,
    PlanHead,
    RepositoryUnavailable,
    RunNotCancellable,
    Services,
    WorkerRun,
)
from focus.web.envelope import STALE, ApiError, envelope, reason
from focus.web.operations import WORKER_KINDS

if TYPE_CHECKING:
    from focus.web.security import RequestContext


def command_budget_allowed(seconds: int | None, policy: Policy) -> bool:
    return seconds is None or (
        type(seconds) is int and 0 < seconds <= policy.int("api.command_budget_max_seconds")
    )


def _stamp(instant: datetime) -> str:
    return instant.isoformat().replace("+00:00", "Z")


def _plan_check(head: PlanHead | None) -> dict:
    return {
        "plan_id": head.plan_id if head else None,
        "version": head.version if head else None,
        "manifest_ok": head.manifest_ok if head else None,
    }


def _health(services: Services) -> tuple[Heads, dict]:
    """Read the scoped headers once for both the health checks and the context."""
    settings = services.settings
    repos = services.repositories
    available = True
    issues = []
    try:
        from focus.web.read_model_guard import read_models_for_services

        heads = read_models_for_services(services).heads(settings.scope_key)
    except RepositoryUnavailable:
        heads = Heads()
        available = False
        issues.append(
            reason("REPOSITORY_UNAVAILABLE", "Store unavailable.", "Check repository access.")
        )

    policy = services.policies.planning
    policy_status = "DEMONSTRATION" if settings.mode == "fixture" else heads.policy_status
    if not policy_status or policy.mode != settings.mode:
        issues.append(reason("POLICY_UNAVAILABLE", "Policy unavailable.", "Check the active revision."))
    if settings.mode == "live" and settings.identity_provider in ("none", "fixture"):
        issues.append(
            reason("IDENTITY_MISCONFIGURED", "Identity unavailable.", "Configure trusted sign-in.")
        )
    if available:
        if heads.schema_matches is False or (settings.mode == "live" and not heads.schema_matches):
            issues.append(
                reason("SCHEMA_VERSION_MISMATCH", "Schema unverified.", "Verify the migration ledger.")
            )
        if heads.source is None:
            issues.append(
                reason("NO_SOURCE_RUN", "No source run is current.", "Wait for a complete data cut.")
            )
        if heads.executable is None:
            issues.append(
                reason(
                    "NO_ACCEPTED_PLAN",
                    "No executable plan has been published.",
                    "Wait for plan acceptance.",
                )
            )
        if any(head and not head.manifest_ok for head in (heads.executable, heads.forecast)):
            issues.append(
                reason(
                    "READ_MODEL_MISSING",
                    "Plan display data is unverified.",
                    "Check the projection manifest.",
                )
            )
    checks = {
        "repository": {"kind": repos.kind, "available": available},
        "policy": {"id": policy.policy_id, "status": policy_status},
        "schema": {"version": heads.schema_version, "matches": heads.schema_matches},
        "source_head": {
            "run_id": heads.source.run_id if heads.source else None,
            "version": heads.source.version if heads.source else None,
        },
        "executable_plan_head": _plan_check(heads.executable),
        "forecast_plan_head": _plan_check(heads.forecast),
    }
    return heads, {"status": "not_ready" if issues else "ready", "checks": checks, "reasons": issues}


def readiness(services: Services) -> dict:
    return _health(services)[1]


def _plan_view(head: PlanHead | None) -> dict | None:
    if head is None:
        return None
    return {
        "plan_id": head.plan_id,
        "head_version": head.version,
        "accepted_at": _stamp(head.accepted_at),
        "manifest_ok": head.manifest_ok,
    }


def get_context(ctx: RequestContext, op, params: dict, body: dict | None) -> dict:
    from flask import has_request_context

    from focus.web.security import DEMO_PERSONAS, csrf_token, public_identity, public_scope

    settings = ctx.settings
    heads, health = _health(ctx.services)
    data = {
        "identity": public_identity(ctx.identity),
        "mode": settings.mode,
        "platform": settings.platform,
        "csrf_token": None,
    }
    if settings.mode == "fixture" and settings.identity_provider == "fixture":
        data["demo_personas"] = list(DEMO_PERSONAS)
    status = "ready" if health["status"] == "ready" else "unknown"
    if not ctx.subject:
        return envelope(ctx, data, status=status, reasons=health["reasons"])

    from focus.web.api_gridiron import capabilities
    from focus.web.read_model_guard import read_models_for
    from focus.web.views import view_registry

    source = heads.source
    policies = ctx.services.policies
    now = _stamp(ctx.services.clock.now())
    game = capabilities(settings, policies.gridiron)
    inbox_allowed = bool(ctx.identity.grants & SUPPORT_GRANTS)
    views = [
        v
        for v in view_registry(settings)
        if (game["enabled"] or v["group"] != "Gridiron") and (inbox_allowed or v["id"] != "inbox")
    ]
    economics = bool(ctx.identity.grants & {"manager", "scenario_planner"})
    for item in views:
        if item["id"] == "economics" and not economics:
            item["withheld"] = True
    data.update(
        scope=public_scope(ctx.identity),
        site=ctx.settings.site,
        scope_key=ctx.scope_key,
        csrf_token=csrf_token(ctx) if has_request_context() else None,
        choices={"teams": [], "lines": [], "obligation_dates": [], "default_date": None},
        source={
            "run_id": source.run_id,
            "head_version": source.version,
            "cutoff_utc": _stamp(source.cutoff_utc),
            "updated_at": _stamp(source.updated_at),
            "freshness_hours": source.freshness_hours,
        }
        if source
        else None,
        plans={"EXECUTABLE": _plan_view(heads.executable), "FORECAST": _plan_view(heads.forecast)},
        policy={
            "policy_id": policies.planning.policy_id,
            "status": health["checks"]["policy"]["status"],
            "hash_prefix": policies.planning.content_sha[:12],
        },
        shift={"now": now, "current_shift_id": None, "next_shift_start_utc": None},
        evidence={"observation_run_id": None, "as_of": None, "feeds": []},
        views=views,
        capabilities={
            "executable_plan": bool(heads.executable and heads.executable.manifest_ok),
            "forecast": bool(heads.forecast and heads.forecast.manifest_ok),
            "dispatch": False,
            "explanations": {"deterministic": False, "provider": settings.llm_provider},
            "solver": settings.solver_enabled,
            "mcp": settings.mcp_enabled,
            "observations": False,
            "economics": economics,
            "gridiron": game,
        },
    )
    if health["checks"]["repository"]["available"]:
        details = read_models_for(ctx).context(
            ctx.scope_key, heads, ctx.identity.scope, ctx.services.clock.now()
        )
        for name in ("choices", "shift", "evidence"):
            if name in details:
                data[name].update(details[name])
        data["capabilities"]["observations"] = bool(data["evidence"]["observation_run_id"])
        data["capabilities"]["dispatch"] = bool(heads.executable and heads.executable.manifest_ok)
        data["capabilities"]["explanations"]["deterministic"] = data["capabilities"]["dispatch"]
    return envelope(
        ctx,
        data,
        status=status,
        reasons=health["reasons"],
        as_of_utc=data["shift"]["now"],
        source_run_id=source.run_id if source else None,
        policy_id=policies.planning.policy_id,
    )


def _view(run: WorkerRun, *, replayed: bool = False) -> dict:
    """Only the worker's public receipt is readable. The command payload stays private."""
    updated = max(
        stamp
        for stamp in (run.created_at, run.started_at, run.cancel_requested_at, run.finished_at)
        if stamp is not None
    )
    return {
        "run_id": run.run_id,
        "kind": run.kind,
        "status": run.status,
        "created_at": _stamp(run.created_at),
        "updated_at": _stamp(updated),
        "attempts": run.attempts,
        "budget_seconds": run.budget_seconds,
        "result_receipt": strict_loads(run.result_receipt) if run.result_receipt is not None else None,
        "error": run.error_code,
        "replayed": replayed,
    }


def _unavailable() -> ApiError:
    return ApiError("REPOSITORY_UNAVAILABLE", "The run store is unavailable.", 503)


def _run(ctx: RequestContext, run_id: str, *, cancel: bool) -> WorkerRun:
    # Filter by requester inside the repository. Merely having broad team access
    # does not grant access to another person's commands.
    operators = {"manager"} if cancel else {"manager", "source_worker", "signer"}
    if not ctx.subject:
        raise ApiError("UNAUTHENTICATED", "Sign in to continue.", 401)
    owner = None if ctx.identity.grants & operators else ctx.subject
    try:
        runs = ctx.services.repositories.worker_runs
        if cancel:
            run = runs.request_cancel(
                run_id, ctx.services.clock.now(), scope_key=ctx.scope_key, requested_by=owner
            )
        else:
            run = runs.get(run_id, scope_key=ctx.scope_key, requested_by=owner)
    except RepositoryUnavailable:
        raise _unavailable() from None
    except RunNotCancellable:
        raise ApiError("RUN_NOT_CANCELLABLE", "The worker has finished this run.", 409) from None
    if run is None:
        raise ApiError("NOT_FOUND", "Run not found.", 404)
    return run


def get_run(ctx: RequestContext, op, params: dict, body: dict | None) -> dict:
    return envelope(ctx, _view(_run(ctx, params["run_id"], cancel=False)))


def cancel_run(ctx: RequestContext, op, params: dict, body: dict | None) -> dict:
    run = _run(ctx, params["run_id"], cancel=True)
    return envelope(ctx, {**_view(run), "cancel_requested": run.cancel_requested_at is not None})


def command_authority(identity, kind):
    """Server-only provenance. Evaluator commands recheck the granted mapping on drain."""
    from focus.web.security import public_scope

    server = {
        "requested_by": identity.subject,
        "scope": public_scope(identity),
        "grants": sorted(identity.grants),
    }
    if not identity.demo and kind in {
        "explanation",
        "scenario",
        "ie_review",
        "disruption_claim",
        "excusal_decision",
        "amendment",
        "reported_observation",
    }:
        server["groups"] = sorted(set(identity.groups))
    if kind == "excusal_decision":
        server["authority_role"] = "excusal_decider"
    return server


def validate_command_budget(ctx, body):
    budget = body.get("budget_seconds")
    policy = ctx.services.policies.planning
    if not command_budget_allowed(budget, policy):
        if type(budget) is not int or budget < 1:
            raise ApiError("INVALID_BODY", "Use a positive whole number of seconds.", 422)
        limit = policy.int("api.command_budget_max_seconds")
        raise ApiError("BUDGET_TOO_LARGE", f"The maximum budget is {limit} seconds.", 422)
    return budget


def submit_command(ctx, op, params, body):
    from focus.web.command_api import submit_command as submit

    return submit(ctx, op, params, body)


def read_view(ctx, op, params, body):
    from focus.web.serializers import read_view as read

    return read(ctx, op, params)


def enqueue(ctx: RequestContext, op, params: dict, body: dict | None, *, server_facts=None) -> dict:
    """Submit a schema-checked command. Server-derived facts participate in replay checks."""
    if not ctx.subject:
        raise ApiError("UNAUTHENTICATED", "Sign in to continue.", 401)
    if body is None or op.read_only or op.name not in WORKER_KINDS:
        raise ApiError("INVALID_BODY", "A worker command is required.", 422)
    budget = validate_command_budget(ctx, body)
    kind, role = WORKER_KINDS[op.name]
    key = body["idempotency_key"]
    server = command_authority(ctx.identity, kind)
    if server_facts:
        if server.keys() & server_facts.keys():
            raise ValueError("RESERVED_AUTHORITY_FIELD")
        server.update(server_facts)
    row = WorkerRun(
        run_id=digest_id("WRK", (kind, ctx.scope_key, key)),
        kind=kind,
        role=role,
        scope_key=ctx.scope_key,
        idempotency_key=key,
        requested_by=ctx.subject,
        request_payload=canonical_bytes({"op": op.name, "body": body, "_server": server}),
        budget_seconds=budget,
        created_at=ctx.services.clock.now(),
    )
    try:
        run, replayed = ctx.services.repositories.worker_runs.insert(row)
    except RepositoryUnavailable:
        raise _unavailable() from None
    except IdempotencyConflict:
        raise ApiError(
            "IDEMPOTENCY_CONFLICT", "The key is bound to a different request.", 409
        ) from None

    queued = reason("QUEUED", "Request queued.", f"Poll /api/v1/runs/{run.run_id}")
    return envelope(
        ctx, _view(run, replayed=replayed), reasons=(queued,) if run.status == "queued" else ()
    )


def _status_store(ctx, op):
    from focus.web.security import require_grants

    require_grants(ctx.identity, op.grants)
    if not ctx.identity.scope.all_teams:
        raise ApiError("FORBIDDEN", "This run covers the full site and program.", 403)
    plans = getattr(ctx.services.repositories, "plans", None)
    if plans is None:
        raise _unavailable()
    return plans.store


def get_source_run(ctx: RequestContext, op, params: dict, body: dict | None) -> dict:
    from focus.data.pipeline_headers import source_headers
    from focus.data.sql import SqlError

    run_id = params["source_run_id"]
    try:
        result = source_headers(_status_store(ctx, op), ctx.scope_key, run_id)
    except SqlError:
        raise _unavailable() from None
    if result is None:
        raise ApiError("NOT_FOUND", "Run not found.", 404)
    return envelope(ctx, result, source_run_id=run_id)


def get_pipeline_run(ctx: RequestContext, op, params: dict, body: dict | None) -> dict:
    """Read a persisted operator summary. Never enqueue, claim, run or repair a step."""
    from focus.data.runtime_store import Pipelines
    from focus.data.sql import SqlError
    from focus.pipeline_status import WINDOW_STEPS

    pid = params["pipeline_id"]
    try:
        report = Pipelines(_status_store(ctx, op)).status(ctx.scope_key, pid)
    except SqlError:
        raise _unavailable() from None
    if not report or report.get("scope") != ctx.scope_key or report.get("pipeline_id") != pid:
        raise ApiError("NOT_FOUND", "Run not found.", 404)
    window = report["window"]
    purposes = ("EXECUTABLE", "FORECAST")
    durations = window["step_seconds"]
    data = {
        "steps": [
            {
                "step": s["name"],
                "role": s["role"],
                "status": s["status"],
                "attempts": s["attempts"],
                "duration_ms": s["duration_ms"],
                "error_code": s["error"],
            }
            for s in report["steps"]
        ],
        "window": {
            key: window[key]
            for key in (
                "budget_minutes",
                "data_cut_utc",
                "plan_and_dashboard_ready_utc",
                "minutes",
                "within_budget",
                "late",
            )
        },
        "status_report_summary": {
            "state": report["state"],
            "version": report["version"],
            "readiness_gaps": report["readiness_gaps"],
            "projection_status": {p: report["projection_status"][p] for p in purposes},
            "engineering": {
                k: report["engineering"][k]
                for k in (
                    "target_seconds",
                    "elapsed_seconds",
                    "within_target",
                    "display_by_shift_start",
                    "reason",
                )
            },
            "cost_steering": {
                purpose: (report["objective"].get(purpose) or {}).get("cost_steering")
                for purpose in purposes
            },
        },
    }
    data["window"]["step_seconds"] = {
        name: durations[name] for name in ("stage_sources", *WINDOW_STEPS)
    }
    if report.get("stale"):
        return envelope(
            ctx,
            data,
            status=STALE,
            source_run_id=report.get("source_run_id"),
            reasons=[
                reason(
                    "PIPELINE_STATUS_STALE",
                    "The pipeline changed after this report was saved.",
                    "Refresh after the worker saves an updated report.",
                )
            ],
        )
    return envelope(ctx, data, source_run_id=report.get("source_run_id"))


def read_gridiron(ctx, op, params, body):
    from focus.web.api_gridiron import dispatch

    return dispatch(ctx, op, params)


def get_simulation(ctx, op, params: dict, body: dict | None) -> dict:
    from focus.web.sim_api import read

    return read(ctx, op, params)
