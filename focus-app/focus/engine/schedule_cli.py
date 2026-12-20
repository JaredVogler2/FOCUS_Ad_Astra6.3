"""Scoped pre-publication scheduler command. No active head is changed."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from math import ceil
from time import monotonic_ns
from uuid import uuid4

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import SettingsError, load_settings
from focus.data.fixture_access import fixture_store, in_scope
from focus.data.payloads import Payload
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import AdmissionError
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.engine.max.optimizer.orchestrator import (
    VERSION,
    SchedulingError,
    _accepted,
    _budget,
    run_plan,
    worker_schedule,
)
from focus.engine.max.optimizer.solver import stored_status
from focus.engine.model import EngineContext
from focus.ids import digest_id, require_id
from focus.money import display_cents
from focus.runtime import WorkerRun, build_services
from focus.timebase import as_utc
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS, VALIDATOR_VERSION, _hashes
from focus.web.api import command_budget_allowed


def _command_budget(services, options, reserved=None):
    policy = services.policies.planning
    configured = services.settings.worker_budget_seconds
    if not command_budget_allowed(configured, policy):
        raise SettingsError("OUT_OF_RANGE", "FOCUS_WORKER_BUDGET_SECONDS")
    override = options.get("budget_seconds")
    if override is None:
        override = reserved if reserved is not None else configured
    seconds = _budget(policy, options["purpose"], override)
    if not command_budget_allowed(ceil(seconds), policy):
        raise SchedulingError("BUDGET_TOO_LARGE")
    if reserved is not None and reserved != ceil(seconds):
        raise SchedulingError("WORKER_BUDGET_MISMATCH")
    return seconds


def _projection(plan, worker, status):
    key = dict(plan.objective_key)
    obj = plan.receipt["objective"]
    costs = [row["cost"] for row in plan.aircraft_outcomes if row["cost"].penalty_cents is not None]
    known = len(costs)
    if known != obj["cost_known"] or len(plan.aircraft_outcomes) != obj["aircraft"]:
        raise SchedulingError("COST_COUNT_MISMATCH")
    budget = status["budget_seconds"]
    if plan.purpose == "SCENARIO":
        # Each solve receives part of a shared worker budget. The precise
        # fractional seconds are carried separately in the candidate receipt.
        budget = ceil(Decimal(budget))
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
        "BudgetSeconds": budget if type(budget) is int else worker.budget_seconds,
        "ElapsedMs": (
            status["first_pass_ms"]
            + status["search_ms"]
            + status.get("planning", {}).get("prior_attempt_ms", 0)
        ),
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


def persist(plans, worker, run, plan, check, at, *, snapshot, purpose, audit_only=False, _capture=None):
    """Persist only retained paths and FINAL. Verify both stored byte streams."""
    pairs = [(*entry, "PATH") for entry in run.retained] + [(plan, check, "FINAL")]
    # Verify the entire batch's lineage before the first insert.
    for candidate, result, kind in pairs:
        rejected = audit_only and kind == "FINAL" and not result.valid
        if (
            candidate.snapshot_id != snapshot.id
            or candidate.purpose != purpose
            or candidate.mode != plan.mode
            or candidate.receipt.get("worker_run_id") != worker.run_id
            or candidate.receipt.get("scope") != worker.scope_key
            or candidate.receipt.get("source_run_id") != snapshot.source_run_id
            or candidate.receipt.get("policy_id") != snapshot.policy_id
            or candidate.receipt.get("policy_sha") != snapshot.policy.semantic_sha
            or result.validator_version != VALIDATOR_VERSION
            or candidate.id != "CND-" + candidate.sha
            or result.id
            != digest_id("VAL", (candidate.id, kind, result.content_sha, result.validator_version))
            or result.kind != kind
            or result.stage_id is not None
            or result.snapshot_sha != snapshot.content_sha
            or result.policy_sha != snapshot.policy.semantic_sha
            or result.candidate_id != candidate.id
            or result.plan_sha != candidate.sha
            or (
                not rejected
                and not _accepted(
                    candidate,
                    result,
                    GATE_CHECKS if kind == "PATH" else REQUIRED_CHECKS,
                    kind=kind,
                    snapshot_sha=snapshot.content_sha,
                    policy_sha=snapshot.policy.semantic_sha,
                )
            )
        ):
            raise SchedulingError("VALIDATION_LINEAGE_MISMATCH")
    for candidate, result, kind in pairs:
        cached = None
        if _capture is not None and not audit_only and kind == "FINAL":
            cached = _capture.take(worker, candidate, result, snapshot, purpose, plans.limit)
        if cached is None:
            with BytesIO() as stream:
                sha, full_sha = _hashes(candidate, payload_stream=stream, limit=plans.limit)
                raw = Payload(stream.getvalue())
        else:
            sha, full_sha, data = cached
            raw = Payload(data)
            del data, cached
        if sha != candidate.sha or sha != raw.content_sha or result.content_sha != full_sha:
            raise SchedulingError("CANDIDATE_HASH_MISMATCH")
        scope = worker.scope_key
        obj = _projection(candidate, worker, run.algorithm_status)
        saved = plans.put_candidate(scope, raw, obj)
        if saved != candidate.id or plans.read_candidate(scope, saved) != raw.raw:
            raise SchedulingError("CANDIDATE_READBACK_FAILED")
        plans.record_validation(scope, result, at)
        if plans.validation(scope, result.id) != result:
            raise SchedulingError("VALIDATION_READBACK_FAILED")


def execute_worker(services, worker, *, _capture_limit=None):
    """The isolated fixture trial is available only to a direct in-process caller."""
    if _capture_limit is None:
        return _execute_worker(services, worker, None)
    if services.settings.mode != "fixture":
        raise SchedulingError("FIXTURE_MODE_REQUIRED")
    from focus.engine.final_capture import FinalCapture

    capture = FinalCapture(worker, _capture_limit)
    try:
        return _execute_worker(services, worker, capture)
    finally:
        capture.close()


def _execute_worker(services, worker, capture):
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
    budget = _command_budget(services, options, worker.budget_seconds)
    # Pipeline forecasts reserve their policy budget in the immutable WorkerRun.
    # Charge only the still-available seconds once the source has actually loaded.
    deadline = None
    if "forecast_deadline_utc" in options:
        if options["purpose"] != "FORECAST":
            raise SchedulingError("INVALID_PURPOSE")
        deadline = as_utc(datetime.fromisoformat(options["forecast_deadline_utc"]))
        if services.clock.now() >= deadline:
            raise SchedulingError("FORECAST_WINDOW_EXPIRED")
    store = repos.plans.store
    if not in_scope(store, scope, source, snapshot=False):
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    start = monotonic_ns()
    snap = Snapshots(store, max_payload_bytes=repos.plans.limit).replay_run(
        scope, source, repos.sources, settings=cfg, policies=policies
    )
    if (
        snap is None
        or snap.scope != scope
        or options.get("snapshot_id", snap.id) != snap.id
        or ("cutoff" in options and as_utc(datetime.fromisoformat(options["cutoff"])) != snap.cutoff)
        or "economics" not in snap.sections
    ):
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    purpose = options["purpose"]
    if purpose not in ("EXECUTABLE", "FORECAST"):
        raise SchedulingError("INVALID_PURPOSE")
    ctx = EngineContext.build(snap, policy, purpose, services)
    loaded = (monotonic_ns() - start) // 1_000_000
    last = 0
    stopped = False

    def cancelled(force=False):
        nonlocal last, stopped
        if stopped:
            return True
        if deadline is not None and services.clock.now() >= deadline:
            stopped = True
            return True
        now = monotonic_ns()
        if not force and now - last < 250_000_000:
            return False
        last = now
        row = repos.worker_runs.get(worker.run_id, scope_key=scope, requested_by=worker.requested_by)
        stopped = row is None or row.cancel_requested_at is not None
        return stopped

    if deadline is not None:
        available = (deadline - services.clock.now()) // timedelta(seconds=1)
        if available < 1:
            raise SchedulingError("FORECAST_WINDOW_EXPIRED")
        budget = min(budget, available)
    if cancelled(True):
        return {"status": "blocked", "code": "CANCELLED"}
    created = max(services.clock.now(), snap.cutoff) if cfg.mode == "fixture" else services.clock.now()

    def audit(run, candidate, checked):
        persist(
            repos.plans,
            worker,
            run,
            candidate,
            checked,
            max(created, services.clock.now()),
            snapshot=snap,
            purpose=purpose,
            audit_only=True,
        )

    run, plan, check, _ = run_plan(
        ctx,
        services,
        purpose=purpose,
        requested_mode=options.get("planning"),
        created_at=created,
        audit=audit,
        _capture=capture,
        worker_run_id=worker.run_id,
        grading_policy=policies.grading,
        budget=budget,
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
    persist(
        repos.plans,
        worker,
        run,
        plan,
        check,
        max(created, services.clock.now()),
        snapshot=snap,
        purpose=purpose,
        _capture=capture,
    )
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
    budget = ceil(_command_budget(services, options))
    worker = WorkerRun(
        digest_id("WRK", ("schedule", scope, key)),
        "schedule",
        scope,
        key,
        "app",
        "fixture-scheduler",
        canonical_bytes(options),
        budget,
        # The worker lease and lifecycle use one clock. Candidate time follows the synthetic cut.
        workers.clock.now(),
    )
    worker, _ = workers.insert(worker)
    lease = workers.claim(
        scope,
        worker.run_id,
        role="app",
        owner="schedule-" + key,
        expected_version=1,
        # The search budget excludes snapshot load, FINAL and storage.
        lease_seconds=budget + 1200,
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


def _fixture_services(cfg, store, source):
    """Bind a CLI trial to the admitted source clock, including multi-day replays."""
    repos = RuntimeRepositories(store)
    if not in_scope(store, cfg.scope_key, source, snapshot=False):
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    run = repos.sources.read_run(source)
    if run.mode != "FIXTURE" or run.scope != cfg.scope_key:
        raise SchedulingError("SNAPSHOT_NOT_ADMITTED")
    clock = FixedClock(max(FIXTURE_CLOCK.now(), run.cutoff, run.capture_end or run.capture_start))
    return build_services(cfg, repositories=repos, clock=clock)


@_guard
def schedule(argv):
    parser = _Parser("schedule")
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--policy")
    parser.add_argument("--purpose", required=True, choices=("EXECUTABLE", "FORECAST"))
    parser.add_argument("--budget-seconds")
    parser.add_argument("--max-moves", type=int)
    parser.add_argument("--planning", choices=("full", "auto", "repair"))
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
    options = vars(args)
    flag = options.pop("solver")
    options["solver_enabled"] = (cfg.solver_enabled or None) if flag is None else flag == "on"
    try:
        return _launch(_fixture_services(cfg, store, args.source_run), options)
    except SchedulingError as exc:
        return {"status": "invalid", "code": exc.code}
    except SqlError as exc:
        return {"status": "error", "code": exc.code}
