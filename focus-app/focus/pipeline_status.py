"""Read a persisted step trace without replaying sources, scheduling or publication."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256

from focus.codec import canonical_bytes, strict_loads
from focus.data.runtime_store import PIPELINE_OPTIONAL_STEPS as _ALLOW_FAILURE
from focus.data.runtime_store import OutboxEvent, PipelineRequest, PipelineStep
from focus.data.sql import SqlError
from focus.runtime import Services
from focus.timebase import as_utc

WINDOW_STEPS = (
    "acquire_admit",
    "schedule_executable",
    "validate_executable",
    "stage_readback_executable",
    "sign_accept_executable",
)
_PURPOSES = ("EXECUTABLE", "FORECAST")
_MICROSECOND = timedelta(microseconds=1)
_TARGET = timedelta(seconds=900)


def _stamp(dt):
    return None if dt is None else as_utc(dt).isoformat().replace("+00:00", "Z")


def _instant(value):
    if value is None:
        return None
    return as_utc(datetime.fromisoformat(value))


def _seconds(delta):
    if delta is None:
        return None
    value = Decimal(delta // _MICROSECOND) / 1_000_000
    return int(value) if value == int(value) else format(value, "f")


def _minutes(elapsed, quantum):
    if elapsed is None:
        return None
    raw = Decimal(elapsed // _MICROSECOND) / 60_000_000
    return str(raw.quantize(Decimal(quantum), rounding=ROUND_HALF_UP))


def step_budgets(policy):
    if (
        policy.str("pipeline.window_start") != "SOURCE_RUN_CUTOFF"
        or policy.str("pipeline.window_end") != "EXECUTABLE_FINALIZE_COMMIT"
    ):
        raise SqlError("UNSUPPORTED_PIPELINE_WINDOW")
    budgets = policy.map("pipeline.step_budget_seconds")
    if not {"stage_sources", *WINDOW_STEPS} <= budgets.keys():
        raise SqlError("INVALID_PIPELINE_BUDGET")
    return budgets


def index_receipts(
    services: Services,
    request: PipelineRequest,
    steps: tuple[PipelineStep, ...],
) -> tuple[dict[str, PipelineStep], dict[str, dict]]:
    """Bind completed outputs to their stored hashes before consumption or reporting."""
    if request.scope != services.settings.scope_key:
        raise SqlError("SCOPE_MISMATCH")
    stored = {}
    receipts = {}
    for step in steps:
        if step.name in stored:
            raise SqlError("DUPLICATE_STEP")
        stored[step.name] = step
        if step.status != "completed":
            continue
        if step.receipt is None or sha256(step.receipt).hexdigest() != step.output_sha:
            raise SqlError("STEP_RECEIPT_MISMATCH")
        data = strict_loads(step.receipt)
        if not isinstance(data, dict) or canonical_bytes(data) != step.receipt:
            raise SqlError("STEP_RECEIPT_MISMATCH")
        receipts[step.name] = data
    return stored, receipts


def _window(services, request, stored, receipts):
    budgets = step_budgets(services.policies.planning)
    source = receipts.get("acquire_admit", {})
    cut = as_utc(request.cutoff)
    if "acquire_admit" in receipts and _instant(source.get("cutoff")) != cut:
        raise SqlError("CUTOFF_MISMATCH")
    target = as_utc(request.shift_start)
    ready = _instant(receipts.get("sign_accept_executable", {}).get("finalized_at_utc"))
    if ready is not None and (not source or ready < cut):
        raise SqlError("FINALIZE_TIME_INVALID")
    elapsed = ready - cut if ready is not None else None
    limit = timedelta(minutes=request.budget_minutes)
    late = ready > target if ready is not None else None
    start = stored.get("acquire_admit")
    overhead = as_utc(start.started_at) - cut if start and start.started_at is not None else None
    seconds = {"stage_sources": source.get("stage_sources_seconds")}
    for name in WINDOW_STEPS:
        step = stored.get(name)
        ms = step.duration_ms if step else None
        seconds[name] = None if ms is None else _seconds(timedelta(milliseconds=ms))
    over = [
        name for name, value in seconds.items() if value is not None and Decimal(value) > budgets[name]
    ]
    flags = ["OVER_STEP_BUDGET"] if over else []
    # Replica step times come from the server clock, while the exercise may
    # anchor cut and finalize to a simulated shift. Never subtract across clocks.
    if overhead is not None and (overhead < timedelta(0) or elapsed is not None and overhead > elapsed):
        overhead = None
        flags.append("ACQUISITION_CLOCK_MISMATCH")
    if elapsed is None:
        note = "The executable plan has no confirmed finalize time."
    elif late:
        note = (
            "Finalized after shift start. Use the earlier covering plan if available. "
            "Otherwise this plan stands in for the shift."
        )
    else:
        note = "The executable plan finalized by shift start."
    return {
        "budget_minutes": request.budget_minutes,
        "data_cut_utc": _stamp(cut),
        "plan_and_dashboard_ready_utc": _stamp(ready),
        "target_shift_id": f"{services.settings.site}:{request.shift_date.isoformat()}:S{request.shift_number}",
        "target_shift_start_utc": _stamp(target),
        "minutes": _minutes(elapsed, "0.1"),
        "minutes_used": _minutes(elapsed, "0.01"),
        "within_budget": elapsed <= limit if ready is not None else None,
        "late": late,
        "warn": elapsed > _TARGET if ready is not None else None,
        "page": elapsed > limit or late if ready is not None else None,
        "step_seconds": seconds,
        "over_step_budget": over,
        "flags": flags,
        "pipeline_overhead_seconds": _seconds(overhead),
        "note": note,
    }


def window(services: Services, request: PipelineRequest, steps: tuple[PipelineStep, ...]) -> dict:
    """D-28 runs from the cut to executable finalize, including all intervening waits."""
    return _window(services, request, *index_receipts(services, request, steps))


def _projection_status(purpose, stored, receipts):
    suffix = purpose.lower()
    sign = receipts.get("sign_accept_" + suffix, {})
    step = stored.get("project_" + suffix)
    project = receipts.get("project_" + suffix, {})
    if not (sign or project or (step and step.status == "failed")):
        return None
    if (
        project.get("verified") is True
        and bool(sign.get("plan_id"))
        and sign["plan_id"] == project.get("plan_id")
        and bool(sign.get("manifest_sha"))
        and sign["manifest_sha"] == project.get("manifest_sha") == project.get("rehashed_sha")
        and sign.get("finalized_at_utc") is not None
    ):
        return "READ_MODEL_VERIFIED"
    # Exhaustion replaces the original error code. A missing projection
    # verification must remain visible even after that final retry.
    return "DISPLAY_NOT_VERIFIED"


def _engineering(request, receipts, projection_status):
    """Separate owner target. A pipeline clock alone cannot prove an authorized display."""
    sign = receipts.get("sign_accept_executable", {})
    project = receipts.get("project_executable", {})
    source = receipts.get("acquire_admit", {})
    first = _instant(source.get("first_pull_utc"))
    cut = as_utc(request.cutoff)
    start = min(cut, first) if first is not None else cut
    verified = projection_status == "READ_MODEL_VERIFIED"
    finish = _instant(sign.get("finalized_at_utc"))
    display = _instant(project.get("authorized_display_utc")) if verified else None
    if display is not None and (finish is None or display < finish):
        raise SqlError("DISPLAY_TIME_INVALID")
    elapsed = display - start if display is not None and first is not None else None
    reason = None
    if projection_status == "DISPLAY_NOT_VERIFIED":
        reason = projection_status
    elif display is None:
        reason = "AUTHORIZED_DISPLAY_UNOBSERVED"
    elif first is None:
        reason = "FIRST_PULL_UNKNOWN"
    elif first > finish:
        elapsed = None
        reason = "ACQUISITION_CLOCK_MISMATCH"
    return {
        "target_seconds": 900,
        "first_pull_utc": _stamp(first),
        "earlier_pull_or_cut_utc": _stamp(start) if first is not None else None,
        "authorized_display_utc": _stamp(display),
        "elapsed_seconds": _seconds(elapsed),
        "within_target": elapsed <= _TARGET if elapsed is not None else None,
        "display_by_shift_start": display <= as_utc(request.shift_start)
        if display is not None
        else None,
        "reason": reason,
    }


def _state(steps):
    mandatory = {step.status for step in steps if step.name not in _ALLOW_FAILURE}
    if "failed" in mandatory:
        return "failed"
    if "blocked" in mandatory:
        return "blocked"
    if steps and all(
        s.status == "completed" or (s.name in _ALLOW_FAILURE and s.status in ("failed", "blocked"))
        for s in steps
    ):
        return "completed"
    return "in_progress"


def _outbox(pid, stored, events):
    emitted = set()
    for event in events:
        if event.topic != "step.completed":
            continue
        data = strict_loads(event.payload)
        if data["pipeline_id"] != pid:
            continue
        name = data["step"]
        step = stored.get(name)
        # Steps and events are separate reads. Another role may have completed
        # the step between the reads. Let the reporter retry the whole view.
        if step is not None and step.status in ("running", "pending"):
            raise SqlError("CONTENDED")
        if (
            name in emitted
            or step is None
            or step.status != "completed"
            or step.output_sha != data["output_sha"]
        ):
            raise SqlError("OUTBOX_RECEIPT_MISMATCH")
        emitted.add(name)
    return [
        {"step": step.name, "output_sha": step.output_sha, "completed_utc": _stamp(step.finished_at)}
        for step in stored.values()
        if step.name in emitted
    ]


def _step(step):
    return {
        "name": step.name,
        "role": step.role,
        "status": step.status,
        "attempts": step.attempts,
        "owner": step.lease.owner if step.lease else None,
        "lease_until": _stamp(step.lease.until) if step.lease else None,
        "output_sha": step.output_sha,
        "error": step.error_code,
        "started_utc": _stamp(step.started_at),
        "finished_utc": _stamp(step.finished_at),
        "duration_ms": step.duration_ms,
    }


def report(
    services: Services,
    request: PipelineRequest,
    steps: tuple[PipelineStep, ...],
    events: tuple[OutboxEvent, ...],
) -> dict:
    """Operator report, including partial outcomes when either purpose failed."""
    stored, receipts = index_receipts(services, request, steps)
    source = receipts.get("acquire_admit", {})
    gaps = source.get("readiness_gaps", {})
    reports = {purpose: receipts.get("schedule_" + purpose.lower(), {}) for purpose in _PURPOSES}
    search = {}
    for purpose, row in reports.items():
        search[purpose] = (
            None
            if not row
            else {**row["search"], "mode_ran": row["mode_ran"], "mode_reason": row["mode_reason"]}
        )
    projections = {p: _projection_status(p, stored, receipts) for p in _PURPOSES}
    by_size = dict(sorted(gaps.items(), key=lambda kv: (-kv[1], kv[0])))
    result = {
        "pipeline_id": request.pipeline_id,
        "scope": request.scope,
        "key": request.key,
        "version": sum(step.version for step in steps),
        "state": _state(steps),
        "source_run_id": source.get("source_run_id"),
        "executable_plan_id": receipts.get("sign_accept_executable", {}).get("plan_id"),
        "forecast_plan_id": receipts.get("sign_accept_forecast", {}).get("plan_id"),
        "steps": [_step(step) for step in steps],
        "window": _window(services, request, stored, receipts),
        "projection_status": projections,
        "engineering": _engineering(request, receipts, projections["EXECUTABLE"]),
        "readiness_gaps": by_size,
        # Canonical JSON sorts object keys when persisted.
        "readiness_gap_order": list(by_size),
        "objective": {p: r.get("objective") for p, r in reports.items()},
        "criticality": {p: r.get("criticality") for p, r in reports.items()},
        "search": search,
        "outbox": _outbox(request.pipeline_id, stored, events),
    }
    if "evaluate" in stored:
        result["evaluation"] = receipts.get("evaluate")
    return result
