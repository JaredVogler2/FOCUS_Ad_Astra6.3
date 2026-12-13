"""Scoped pre-publication scheduler command. No active head is changed."""

from __future__ import annotations

from dataclasses import fields
from math import ceil
from time import monotonic_ns
from uuid import uuid4

from focus.codec import canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store, in_scope
from focus.data.payloads import encode_payload
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import AdmissionError, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.engine.max.optimizer.orchestrator import (
    VERSION,
    SchedulingError,
    _budget,
    solve,
    worker_schedule,
)
from focus.engine.max.optimizer.solver import stored_status
from focus.engine.model import EngineContext
from focus.ids import digest_id, require_id
from focus.money import display_cents
from focus.runtime import WorkerRun, build_services


def _projection(plan, worker, status):
    key = dict(plan.objective_key)
    obj = plan.receipt["objective"]
    costs = [row["cost"] for row in plan.aircraft_outcomes if row["cost"].penalty_cents is not None]
    known = len(costs)
    if known != obj["cost_known"] or len(plan.aircraft_outcomes) != obj["aircraft"]:
        raise SchedulingError("COST_COUNT_MISMATCH")
    return {
        "SnapshotId": plan.snapshot_id,
        "PolicyId": plan.receipt["policy_id"],
        "Purpose": plan.purpose,
        "Mode": plan.mode,
        "WorkerRunId": worker.run_id,
        "IncumbentPlanId": plan.receipt.get("incumbent_id"),
        "AlgorithmVersion": VERSION,
        "StopReason": status["stop_reason"],
        "SolverStatus": stored_status(status["solver"]["status"]),
        "GlobalOptimalityProven": False,
        "Seed": status["seed"],
        "BudgetSeconds": worker.budget_seconds,
        "ElapsedMs": status["first_pass_ms"] + status["search_ms"],
        "AircraftTotal": obj["aircraft"],
        "CostKnownAircraft": known,
        "CostUnknownAircraft": obj["aircraft"] - known,
        "ControllableCostCentsDisplay": display_cents(key["controllable_known_cents"])
        if known
        else None,
        "UnavoidableCostCentsDisplay": display_cents(sum(c.unavoidable_cents for c in costs))
        if known
        else None,
        "NvaMinutes": key["travel_plus_wait_minutes"],
        "OvertimeMinutes": key["ot_minutes"],
        "CrewChanges": key["continuity_breaks"],
        "UnplacedForCapacity": key["deferred_phases"],
        "DefendedCommitments": -key["commitments_defended"],
        "ExactCommitments": -key["commitments_exact"],
        "CostSteering": obj["cost_steering"],
    }


def persist(plans, worker, run, plan, check, at):
    """Persist only retained paths and FINAL. Verify both stored byte streams."""
    for candidate, result in (*run.retained, (plan, check)):
        # CND covers the content before attachment of its own id and checksum.
        raw = encode_payload(
            {
                f.name: getattr(candidate, f.name)
                for f in fields(candidate)
                if f.name not in candidate.__hash_exclude__
            }
        )
        if candidate.sha != raw.content_sha or candidate.id != result.candidate_id:
            raise SchedulingError("CANDIDATE_HASH_MISMATCH")
        scope = worker.scope_key
        obj = _projection(candidate, worker, run.algorithm_status)
        saved = plans.put_candidate(scope, raw, obj)
        if saved != candidate.id or plans.read_candidate(scope, saved) != raw.raw:
            raise SchedulingError("CANDIDATE_READBACK_FAILED")
        plans.record_validation(scope, result, at)
        if plans.validation(scope, result.id) != result:
            raise SchedulingError("VALIDATION_READBACK_FAILED")


def execute_worker(services, worker):
    cfg, policies, repos = services.settings, services.policies, services.repositories
    if (
        cfg.role != "app"
        or worker.role != "app"
        or worker.kind != "schedule"
        or cfg.scope_key != worker.scope_key
    ):
        raise SchedulingError("ROLE_MISMATCH")
    options = strict_loads(worker.request_payload)
    scope = worker.scope_key
    source = options["source_run"]
    policy = policies.planning
    if options.get("policy") not in (None, policy.policy_id):
        raise SchedulingError("POLICY_MISMATCH")
    store = repos.plans.store
    if not in_scope(store, scope, source, snapshot=False):
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    start = monotonic_ns()
    stored = Snapshots(store).for_run(source)
    if stored is None:
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    evidence = repos.sources.read_evidence(source)
    snap = rebuild_from_run(
        source, repos.sources, policy, evidence.code_ref, settings=cfg, policy_set=policies
    )
    if (
        stored.payload.raw != snap.payload.raw
        or snap.scope != scope
        or "economics" not in snap.sections
    ):
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    purpose = options["purpose"]
    if purpose not in ("EXECUTABLE", "FORECAST"):
        raise SchedulingError("INVALID_PURPOSE")
    from focus.engine.commitments import defended_tasks

    if options.get("planning") == "repair":
        # Bounded repair mode is separate from defending a full solve.
        raise SchedulingError("INCUMBENT_DEFENSE_REQUIRED")
    ctx = EngineContext.build(snap, policy, purpose, services)
    defense = defended_tasks(services, ctx)
    loaded = (monotonic_ns() - start) // 1_000_000
    last = 0
    stopped = False

    def cancelled(force=False):
        nonlocal last, stopped
        if stopped:
            return True
        now = monotonic_ns()
        if not force and now - last < 250_000_000:
            return False
        last = now
        row = repos.worker_runs.get(worker.run_id, scope_key=scope, requested_by=worker.requested_by)
        stopped = row is None or row.cancel_requested_at is not None
        return stopped

    if cancelled(True):
        return {"status": "blocked", "code": "CANCELLED"}
    created = services.clock.now()
    run, plan, check = solve(
        ctx,
        created_at=created,
        defense=defense,
        worker_run_id=worker.run_id,
        grading_policy=policies.grading,
        budget_seconds=options.get("budget_seconds") or worker.budget_seconds,
        solver_enabled=options.get("solver_enabled"),
        seed=options.get("seed"),
        max_moves=options.get("max_moves"),
        cancelled=cancelled,
    )
    if cancelled(True) or run.stop_reason == "CANCELLED":
        return {
            "status": "blocked",
            "code": "CANCELLED",
            "stop_reason": "CANCELLED",
            "repeatable": False,
        }
    saving = monotonic_ns()
    persist(repos.plans, worker, run, plan, check, services.clock.now())
    result = {
        **plan.receipt,
        "worker_run_id": worker.run_id,
        "candidate_id": plan.id,
        "validation": check,
        "status": "ok" if check.valid else "error",
        "dispositions": plan.dispositions,
        "commitment_results": plan.commitment_results,
        "aircraft_outcomes": plan.aircraft_outcomes,
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "timings_ms": {
            "load": loaded,
            "assembly": run.assembly_ms,
            "final_validation": run.final_ms,
            "store_and_verify": (monotonic_ns() - saving) // 1_000_000,
            "total": (monotonic_ns() - start) // 1_000_000,
        },
    }
    if not check.valid:
        result["code"] = "FINAL_VALIDATION_FAILED"
    return result


def _launch(services, options):
    scope = services.settings.scope_key
    workers = services.repositories.worker_runs
    key = str(uuid4())
    budget = ceil(
        _budget(services.policies.planning, options["purpose"], options.get("budget_seconds"))
    )
    worker = WorkerRun(
        digest_id("WRK", ("schedule", scope, key)),
        "schedule",
        scope,
        key,
        "app",
        "fixture-scheduler",
        canonical_bytes(options),
        budget,
        services.clock.now(),
    )
    worker, _ = workers.insert(worker)
    lease = workers.claim(
        scope,
        worker.run_id,
        role="app",
        owner="schedule-" + key,
        expected_version=1,
        lease_seconds=max(1200, budget),
    )
    try:
        result = worker_schedule(services, worker)
    except (SqlError, SchedulingError, AdmissionError) as exc:
        result = {
            "status": "error",
            "code": exc.code,
            "validator_rejections": getattr(exc, "rejections", ()),
        }
    except Exception:
        workers.finish(
            lease,
            "failed",
            canonical_bytes({"status": "error", "code": "SCHEDULE_FAILED"}),
            error_code="SCHEDULE_FAILED",
        )
        raise
    error = result.get("code")
    cancelled = error == "CANCELLED"
    workers.finish(
        lease,
        "cancelled" if cancelled else "failed" if error else "completed",
        canonical_bytes(result),
        error_code=None if cancelled else error,
    )
    return result


@_guard
def schedule(argv):
    parser = _Parser("schedule")
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--policy")
    parser.add_argument("--purpose", required=True, choices=("EXECUTABLE", "FORECAST"))
    parser.add_argument("--budget-seconds")
    parser.add_argument("--max-moves", type=int)
    parser.add_argument("--planning", choices=("full", "auto", "repair"), default="auto")
    parser.add_argument("--solver", choices=("on", "off"))
    parser.add_argument("--seed", type=int)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        require_id(args.source_run, "RUN")
        if any(k is not None and not 0 <= k < 2**31 for k in (args.max_moves, args.seed)):
            raise InvalidArguments()
    except ValueError:
        raise InvalidArguments() from None
    cfg = load_settings()
    if cfg.role != "app":
        return {"status": "unavailable", "code": "APP_ROLE_REQUIRED"}
    store = fixture_store(cfg)
    if store is None:
        return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
    services = build_services(cfg, repositories=RuntimeRepositories(store))
    options = vars(args)
    flag = options.pop("solver")
    options["solver_enabled"] = (cfg.solver_enabled or None) if flag is None else flag == "on"
    try:
        return _launch(services, options)
    except SchedulingError as exc:
        return {"status": "invalid", "code": exc.code}
    except SqlError as exc:
        return {"status": "error", "code": exc.code}
