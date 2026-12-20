"""Bind a pre-shift cut and admit its source evidence under the pipeline's own key."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from focus.calendar import ShiftPolicy, local_date_of, shifts_between
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit, read_stage_receipt
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import PipelineRequest
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.policy import Policy
from focus.runtime import Services
from focus.timebase import as_utc, from_minute, to_minute
from focus.web.api import command_budget_allowed

if TYPE_CHECKING:
    from focus.engine.max.optimizer.planning import ShiftRef

_MODES = {"auto": "AUTO", "full": "FULL_SOLVE", "repair": "REPAIR"}


def _instant(value, code="INVALID_CUTOFF"):
    try:
        return as_utc(parse_datetime(value))
    except (ValueError, TypeError, OverflowError):
        raise SqlError(code) from None


def _stamp(instant):
    return as_utc(instant).isoformat().replace("+00:00", "Z")


def _code_ref(settings) -> str:
    if settings.mode == "fixture":
        return "fixture-v1"
    if not settings.ci_ref_protected or not settings.ci_code_ref:
        raise SqlError("UNPROTECTED_CODE_REF")
    return settings.ci_code_ref


def cut_lead_minutes(policy: Policy) -> int:
    """Use the same local shift boundary for scheduling and source experiments."""
    return policy.int("pipeline.cut_lead_before_shift_minutes")


def next_cut_utc(request: PipelineRequest, policy: Policy) -> datetime:
    """Next scheduled plant cut from local shift templates, including DST changes."""
    lead = cut_lead_minutes(policy)
    day = request.shift_date
    shifts = shifts_between(day, day + timedelta(days=1), ShiftPolicy.from_policy(policy), policy.scope)
    start = to_minute(request.shift_start)
    return from_minute(next(shift.start for shift in shifts if shift.start > start) - lead)


def _evaluation_shift(as_of: datetime, policy: Policy) -> ShiftRef:
    """Label the evaluation by the last elapsed shift window, never authorize actual OT here."""
    from focus.engine.max.optimizer.planning import ShiftRef

    lag = policy.int("pipeline.evaluate_after_credit_deadline_minutes")
    calendar = ShiftPolicy.from_policy(policy)
    at = to_minute(as_of) - lag
    day = local_date_of(at, calendar)
    for shift in reversed(shifts_between(day - timedelta(days=2), day, calendar, policy.scope)):
        deadline = shift.ot_windows[-1][1] if shift.ot_windows else shift.end
        if deadline <= at:
            return ShiftRef(shift.start_date, shift.number, from_minute(shift.start))
    raise SqlError("TARGET_SHIFT_UNAVAILABLE")


def _stage_facts(stage):
    """Dataset pulls can overlap. Only a reported loader duration measures the whole stage."""
    if stage is None:
        return {"stage_receipt_sha": None, "stage_sources_seconds": 0, "first_pull_utc": None}
    duration = stage.get("duration_seconds")
    if duration is not None and (
        type(duration) not in (int, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(duration))
    ):
        raise SqlError("INVALID_STAGE_DURATION")
    first = stage.get("first_pull_utc")
    return {
        "stage_receipt_sha": content_sha256(stage),
        "stage_sources_seconds": duration,
        "first_pull_utc": _instant(first, "INVALID_FIRST_PULL") if first is not None else None,
    }


def create_request(
    services: Services,
    key: str,
    *,
    part: str = "plan",
    planning: str | None = None,
    cutoff: str | datetime | None = None,
    stage_receipt: str | Path | None = None,
    budget_seconds: int | None = None,
    max_moves: int | None = None,
    solver_enabled: bool | None = None,
) -> PipelineRequest:
    """Freeze the caller's inputs once. The path to the receipt is worker-local."""
    from focus.engine.max.optimizer.planning import choose_mode, target_shift

    settings = services.settings
    policy = services.policies.planning
    code_ref = _code_ref(settings)
    if (
        type(key) is not str
        or not key.strip()
        or len(key) > 128
        or not key.isascii()
        or "\0" in key
        or part not in ("plan", "evaluate")
        or (planning is not None and (type(planning) is not str or planning not in _MODES))
        or (max_moves is not None and (type(max_moves) is not int or not 0 <= max_moves < 2**31))
        or (solver_enabled is not None and type(solver_enabled) is not bool)
    ):
        raise SqlError("INVALID_PIPELINE_INPUT")
    if not command_budget_allowed(budget_seconds, policy):
        raise SqlError("BUDGET_TOO_LARGE")
    path = Path(stage_receipt) if stage_receipt is not None else None
    if path is None and settings.mode == "live":
        path = settings.stage_receipt
    stage = read_stage_receipt(path)
    if path is not None and not stage:
        raise SqlError("STAGE_RECEIPT_MISSING")
    if cutoff is not None:
        cut = _instant(cutoff)
        if (
            part == "evaluate"
            and stage
            and cut != _instant(stage.get("extraction_instant_utc"), "STAGE_RECEIPT_MISSING")
        ):
            raise SqlError("CUTOFF_MISMATCH")
    elif stage:
        cut = _instant(stage.get("extraction_instant_utc"), "STAGE_RECEIPT_MISSING")
    else:
        # The frozen demonstration is deliberately at S1 start. Simulations can inject
        # a scheduled cut or supply a clock at that instant. Never subtract lead twice.
        cut = as_utc(services.clock.now())
    try:
        target = target_shift(cut, policy) if part == "plan" else _evaluation_shift(cut, policy)
        mode = choose_mode(planning, policy, None, target.number, cut).requested
    except (ValueError, OverflowError):
        raise SqlError("TARGET_SHIFT_UNAVAILABLE") from None
    minutes = policy.int("pipeline.pre_shift_budget_minutes")
    payload = canonical_bytes(
        {
            "scope": settings.scope_key,
            "key": key,
            "code_ref": code_ref,
            "source_mode": settings.mode,
            "scenario": settings.scenario_id,
            "policy_id": policy.policy_id,
            "grading_policy_id": services.policies.grading.policy_id,
            "gridiron_policy_id": services.policies.gridiron.policy_id,
            "part": part,
            "planning": mode,
            "budget_seconds": budget_seconds,
            "max_moves": max_moves,
            "solver_enabled": solver_enabled,
            "cutoff": cut,
            **_stage_facts(stage),
        }
    )
    return PipelineRequest(
        settings.scope_key,
        key,
        target.date,
        target.number,
        target.start_utc,
        cut,
        _MODES[mode],
        minutes,
        payload,
        code_ref,
        path,
    )


def with_stage_receipt(request: PipelineRequest, path: str | Path) -> PipelineRequest:
    """Attach a relocated CI artifact to its durable request without changing the identity."""
    stage = read_stage_receipt(path)
    if not stage:
        raise SqlError("STAGE_RECEIPT_MISSING")
    if content_sha256(stage) != strict_loads(request.payload)["stage_receipt_sha"]:
        raise SqlError("STAGE_RECEIPT_MISMATCH")
    return replace(request, stage_receipt_path=Path(path))


def pipeline_store(services: Services):
    """Share the same fixture and SQL boundary for source and observation workers."""
    store = getattr(getattr(services.repositories, "sources", None), "store", None)
    if isinstance(store, SqlStore):
        bound = store.factory.settings
        if services.settings.mode == "fixture":
            if bound.mode != "fixture" or (bound.sql_host, bound.sql_port, bound.sql_database) != (
                "127.0.0.1",
                16393,
                "FOCUS_VERIFY",
            ):
                raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
        elif bound.mode != "live" or bound.role != services.settings.role:
            raise SqlError("ROLE_MISMATCH")
    elif not isinstance(store, FixtureStore) or services.settings.mode != "fixture":
        raise SqlError("REPOSITORY_UNAVAILABLE")
    return store


def verify_input(services: Services, request: PipelineRequest, *, part: str) -> dict:
    """Bind every column and option to these settings before source or observation writes."""
    settings = services.settings
    if settings.role != {"plan": "source", "evaluate": "evaluator"}[part]:
        raise SqlError("ROLE_MISMATCH")
    if request.scope != settings.scope_key:
        raise SqlError("SCOPE_MISMATCH")
    if request.code_ref != _code_ref(settings):
        raise SqlError("UNPROTECTED_CODE_REF")
    body = strict_loads(request.payload)
    if body.get("part") != part:
        raise SqlError("INVALID_PIPELINE_INPUT")
    path = request.stage_receipt_path
    if path is None and body.get("stage_receipt_sha") is not None:
        path = settings.stage_receipt
    expected = create_request(
        services,
        request.key,
        part=part,
        cutoff=request.cutoff,
        stage_receipt=path,
        planning=body.get("planning"),
        budget_seconds=body.get("budget_seconds"),
        max_moves=body.get("max_moves"),
        solver_enabled=body.get("solver_enabled"),
    )
    if expected.payload != request.payload:
        if strict_loads(expected.payload)["stage_receipt_sha"] != body.get("stage_receipt_sha"):
            raise SqlError("STAGE_RECEIPT_MISMATCH")
        raise SqlError("IDEMPOTENCY_CONFLICT")
    if expected != request:
        raise SqlError("IDEMPOTENCY_CONFLICT")
    return body


def acquire_step(services: Services, request: PipelineRequest, *, timing_callback=None) -> dict:
    """Run source capture and admission. A replay emits identical, path-free evidence."""
    body = verify_input(services, request, part="plan")
    settings = services.settings
    path = request.stage_receipt_path
    if body["stage_receipt_sha"] is not None:
        path = path or settings.stage_receipt
    store = pipeline_store(services)
    repo = Sources(store, clock=services.clock)
    deps = Dependencies(
        settings,
        services.policies,
        repo,
        Snapshots(store),
        timing_callback=timing_callback,
        protected_ref=lambda ref: settings.ci_ref_protected and ref == settings.ci_code_ref,
    )
    result = acquire_admit(
        AcquireRequest(
            settings.mode,
            request.scope,
            request.cutoff,
            request.key,
            path,
            settings.scenario_id,
            request.code_ref,
            expected_stage_receipt_sha=body["stage_receipt_sha"],
            require_bound_replay=True,
        ),
        deps,
    )
    if result.status != "COMPLETE":
        if result.reject_code in ("CUTOFF_MISMATCH", "STAGE_RECEIPT_MISSING"):
            raise SqlError(result.reject_code)
        raise SqlError("ACQUISITION_REJECTED")
    if result.outcome == "SUPERSEDED":
        raise SqlError("SOURCE_SUPERSEDED")
    run = repo.read_run(result.run_id)
    evidence = repo.read_evidence(result.run_id)
    if run.cutoff != request.cutoff:
        raise SqlError("CUTOFF_MISMATCH")
    if (
        run.status != "COMPLETE"
        or run.scope != request.scope
        or run.idempotency_key != request.key
        or evidence.policy_id != body["policy_id"]
        or evidence.code_ref != request.code_ref
        or not evidence.manifest
    ):
        raise SqlError("SOURCE_MANIFEST_MISMATCH")
    manifest = strict_loads(evidence.manifest)
    if manifest["stage_receipt_sha"] != body["stage_receipt_sha"]:
        raise SqlError("STAGE_RECEIPT_MISMATCH")
    snapshot_sha = manifest["snapshot"]["content_sha"]
    if result.snapshot_id != "SNP-" + snapshot_sha:
        raise SqlError("SNAPSHOT_REBUILD_MISMATCH")
    # A staged cut may have been pulled long before FOCUS started reading it.
    # Only a direct capture can use its own start without loader evidence.
    first_pull = run.capture_start if body["stage_receipt_sha"] is None else None
    if body["first_pull_utc"] is not None:
        first_pull = min(run.capture_start, _instant(body["first_pull_utc"]))
    return {
        "source_run_id": run.id,
        "snapshot_id": result.snapshot_id,
        "snapshot_sha": snapshot_sha,
        "head_version": result.head_version,
        "readiness_gaps": dict(result.gaps_summary),
        "datasets": {
            row["name"]: {"status": row["status"], "rows": row["rows"]} for row in manifest["datasets"]
        },
        "cutoff": _stamp(run.cutoff),
        "first_pull_utc": _stamp(first_pull) if first_pull is not None else None,
        "stage_sources_seconds": body["stage_sources_seconds"],
        "stage_receipt_sha": body["stage_receipt_sha"],
        "census": manifest["census"],
    }
