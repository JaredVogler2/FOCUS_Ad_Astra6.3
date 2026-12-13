"""Same-settings, non-publishable forecast comparisons on admitted snapshot copies."""

from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal
from time import monotonic_ns
from types import MappingProxyType

from focus.analytics.scenario_changes import (
    FIELDS,
    ScenarioChangeError,
    apply_changes,
    normalize_changes,
)
from focus.codec import content_sha256, strict_loads
from focus.data.scenario_store import prior_result, register_copy, save_result
from focus.data.snapshot_builder import _census_document, _section_documents, _snapshot_payload
from focus.data.snapshot_store import Snapshots
from focus.engine.max.optimizer.orchestrator import SchedulingError, run_plan
from focus.engine.model import EngineContext
from focus.engine.schedule_cli import persist
from focus.ids import digest_id
from focus.performance.commands import authorize_command
from focus.timebase import from_minute, to_minute
from focus.web.envelope import ApiError
from focus.web.operations import REGISTRY, validate_body
from focus.workers import RunCancelled, WorkerError, checkpoint

__all__ = [
    "FIELDS",
    "ScenarioChangeError",
    "ScenarioResult",
    "apply_changes",
    "execute",
    "normalize_changes",
    "run_scenario",
]

_SECOND = 1_000_000_000


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    scenario_id: str
    status: str
    baseline_candidate_id: str | None
    scenario_candidate_id: str | None
    comparison: dict

    @classmethod
    def from_row(cls, row):
        return cls(
            row["scenario_id"],
            row["result"]["status"],
            row["baseline_candidate_id"],
            row["scenario_candidate_id"],
            row["result"],
        )


def _request(services, run):
    if (
        services.settings.role != "app"
        or run.kind != "scenario"
        or run.role != "app"
        or run.scope_key != services.settings.scope_key
        or run.run_id != digest_id("WRK", (run.kind, run.scope_key, run.idempotency_key))
    ):
        raise WorkerError("ROLE_MISMATCH", 403)
    request = strict_loads(run.request_payload)
    op = REGISTRY["create_scenario"]
    if (
        type(request) is not dict
        or request.keys() != {"op", "body", "_server"}
        or request["op"] != op.name
    ):
        raise WorkerError("INVALID_BODY", 422)
    authorize_command(services, run.kind, request["_server"], run.requested_by, grants=op.grants)
    try:
        body = validate_body(op, request["body"])
    except ApiError as exc:
        raise WorkerError(exc.code, exc.http_status) from None
    if body["idempotency_key"] != run.idempotency_key or body["budget_seconds"] != run.budget_seconds:
        raise WorkerError("INVALID_BODY", 422)
    return body["source_run_id"], normalize_changes(body["changes"])


def _copy(base, snap, scenario_id, arm, changes, datasets, limit):
    """Seal every changed fact. Preserve original source and policy identities."""
    doc = {
        "schema_version": 1,
        "namespace": "SCENARIO",
        "base_snapshot_id": base.id,
        "scenario_id": scenario_id,
        "arm": arm,
        "changes": changes,
        "source_run_id": base.source_run_id,
        "policy_id": base.policy_id,
        "cutoff_utc": base.cutoff,
        "site": base.site,
        "program": base.program,
        "datasets": datasets,
        "census": _census_document(snap.census, snap.dispositions, snap.job_facts, 10),
        "sections": _section_documents(snap.sections),
        "gaps_summary": snap.gaps_summary,
    }
    return replace(snap, payload=_snapshot_payload(doc, max_bytes=limit))


def _summary(plan, check):
    # Keep only compact aggregates for the comparison while the second solve runs.
    return {
        "candidate_id": plan.id,
        "head": plan.receipt["incumbent"]["head_at_schedule"],
        "travel": sum(to_minute(d.end) - to_minute(d.start) for d in plan.duties if d.kind == "TRAVEL"),
        "overtime": dict(plan.objective_key)["ot_minutes"],
        "commitments": dict(Counter(r.outcome for r in plan.commitment_results)),
        "lines": {
            r["line"]: (r["completion"].finish_minute, r["cost"]) for r in plan.aircraft_outcomes
        },
        "check": {
            "validation_id": check.id,
            "valid": check.valid,
            "violations": len(check.violations),
            "required_skips": check.required_skips,
        },
    }


def _solve(services, run, snap, created, deadline):
    checkpoint(services, run)
    ctx = EngineContext.build(snap, snap.policy, "SCENARIO", services)
    last = 0

    def cancelled():
        nonlocal last
        now = monotonic_ns()
        if now - last >= _SECOND // 4:
            checkpoint(services, run)
            last = now
        return now >= deadline

    remaining = deadline - monotonic_ns()
    if remaining <= 0:
        return None
    try:
        solve, plan, check, _ = run_plan(
            ctx,
            services,
            purpose="SCENARIO",
            requested_mode="full",
            budget=Decimal(remaining) / _SECOND,
            created_at=created,
            worker_run_id=run.run_id,
            grading_policy=services.policies.grading,
            cancelled=cancelled,
        )
    except SchedulingError as exc:
        if exc.code == "CANCELLED":
            checkpoint(services, run)
            if monotonic_ns() >= deadline:
                return None
            raise RunCancelled() from None
        raise
    checkpoint(services, run)
    if solve.stop_reason == "DEADLINE" or monotonic_ns() >= deadline:
        return None
    persist(
        services.repositories.plans,
        run,
        solve,
        plan,
        check,
        max(created, services.clock.now()),
        snapshot=snap,
        purpose="SCENARIO",
    )
    return _summary(plan, check)


def _compare(baseline, changed):
    first, second = baseline or {}, changed or {}
    notes = ["SCENARIO_ONLY"]
    completed = bool(first and second)
    if not completed:
        notes.append("SCENARIO_TIMED_OUT" if first else "BASELINE_TIMED_OUT")
    result = {
        "status": "COMPLETED" if completed else "TIMED_OUT",
        "capability": "SCENARIO_ONLY",
        "baseline_valid": bool(first),
        "scenario_valid": bool(second),
        "checks": {"baseline": first.get("check"), "scenario": second.get("check")},
        "commitments": {
            "baseline": first.get("commitments", {}),
            "scenario": second.get("commitments", {}),
        },
        "completion": [],
        "notes": notes,
    }
    for key in ("travel", "overtime"):
        result[key] = {
            "baseline": first.get(key),
            "scenario": second.get(key),
            "delta_minutes": second[key] - first[key] if completed else None,
        }
    if not completed:
        return result
    if first["head"] != second["head"]:
        raise WorkerError("INCUMBENT_CHANGED")
    if first["lines"].keys() != second["lines"].keys():
        raise WorkerError("CENSUS_MISMATCH")
    for line in sorted(first["lines"]):
        a, original = first["lines"][line]
        b, revised = second["lines"][line]
        a_cost, b_cost = original.penalty_cents, revised.penalty_cents
        result["completion"].append(
            {
                "line": line,
                "baseline_finish": None if a is None else from_minute(a),
                "scenario_finish": None if b is None else from_minute(b),
                "delta_minutes": None if a is None or b is None else b - a,
                "baseline_cost_exact": a_cost,
                "scenario_cost_exact": b_cost,
                "delta_cost_exact": None if a_cost is None or b_cost is None else b_cost - a_cost,
                "baseline_cost_reasons": [original.reason] if original.reason else [],
                "scenario_cost_reasons": [revised.reason] if revised.reason else [],
                # Round only the two whole-cent display values.
                "baseline_cost": None if a_cost is None else round(a_cost),
                "scenario_cost": None if b_cost is None else round(b_cost),
            }
        )
    return result


def run_scenario(services, run) -> ScenarioResult:
    source, changes = _request(services, run)
    repos = services.repositories
    plans = repos.plans
    current = repos.worker_runs.inspect(run.scope_key, run.role, run.run_id)
    if current is None or current[0].request_sha != run.request_sha:
        raise WorkerError("IDEMPOTENCY_CONFLICT")
    if current[0].cancel_requested_at is not None:
        raise RunCancelled()
    prior = prior_result(plans.store, run)
    if prior is not None:
        expected = digest_id(
            "SCN",
            (prior["base_snapshot_id"], content_sha256(changes), run.requested_by, run.idempotency_key),
        )
        if prior["scenario_id"] != expected or prior["changes_sha"] != content_sha256(changes):
            raise WorkerError("IDEMPOTENCY_CONFLICT")
        return ScenarioResult.from_row(prior)
    checkpoint(services, run)
    base = Snapshots(plans.store, max_payload_bytes=plans.limit).replay_run(
        run.scope_key,
        source,
        repos.sources,
        settings=services.settings,
        policies=services.policies,
    )
    if (
        base is None
        or base.namespace != services.settings.mode.upper()
        or "economics" not in base.sections
    ):
        raise WorkerError("SNAPSHOT_NOT_ADMITTED")
    changes_sha = content_sha256(changes)
    identifier = digest_id("SCN", (base.id, changes_sha, run.requested_by, run.idempotency_key))
    datasets = {
        d.name: {"dataset_id": d.id, "content_sha": d.content_sha, "status": d.receipt_status}
        for d in repos.sources.read_run(source).datasets
    }
    template = replace(
        base,
        namespace="SCENARIO",
        sections=MappingProxyType(dict(base.sections, scenario_origin=base.namespace)),
    )
    baseline = _copy(base, template, identifier, "BASELINE", (), datasets, plans.limit)
    revised, _ = apply_changes(baseline, changes, base.policy)
    checkpoint(services, run)
    register_copy(plans, base, baseline)
    changed = _copy(base, revised, identifier, "CHANGED", changes, datasets, plans.limit)
    del revised
    register_copy(plans, base, changed)
    base_id = base.id
    created = max(base.cutoff, services.clock.now())
    # Both copies carry their own payload. Release the admitted byte stream
    # before constructing any search or independent validation indexes.
    del template, base
    # Budget covers both solves, including independent FINAL validation.
    start = monotonic_ns()
    window = run.budget_seconds * _SECOND
    first = _solve(services, run, baseline, created, start + window // 2)
    del baseline
    second = None
    can_continue = first is not None and monotonic_ns() < start + window // 2
    if can_continue:
        second = _solve(services, run, changed, created, start + window)
    result = _compare(first, second)
    if first is not None and not can_continue:
        # A long candidate readback may consume the rest of the first share.
        result["notes"] = ["SCENARIO_ONLY", "BASELINE_TIMED_OUT"]
    if any(c["type"] == "daily_cost" for c in changes):
        result["notes"].append("SCENARIO_ASSUMED")
    row = {
        "scenario_id": identifier,
        "base_snapshot_id": base_id,
        "scenario_snapshot_id": changed.id,
        "changes": changes,
        "changes_sha": changes_sha,
        "baseline_candidate_id": first and first["candidate_id"],
        "scenario_candidate_id": second and second["candidate_id"],
        "result": result,
    }
    checkpoint(services, run)
    return ScenarioResult.from_row(save_result(plans.store, run, row, services.clock.now()))


def execute(services, run):
    """Worker receipt deliberately excludes all economics and raw planning facts."""
    try:
        result = run_scenario(services, run)
    except (ScenarioChangeError, SchedulingError) as exc:
        raise WorkerError(exc.code) from None
    return {"status": "ok", "scenario_id": result.scenario_id, "outcome": result.status}
