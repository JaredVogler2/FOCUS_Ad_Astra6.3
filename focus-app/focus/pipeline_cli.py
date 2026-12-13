"""A single worker invocation, or a fixture driver with isolated role processes."""

from __future__ import annotations

import subprocess
import sys

from focus.codec import strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.runtime_store import Pipelines, RuntimeRepositories
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.orchestration import EVALUATE_STEPS, PLAN_STEPS, Pipeline, late_risk_lead
from focus.pipeline_source import create_request, with_stage_receipt
from focus.runtime import RepositoryUnavailable, build_services


def _parse(argv):
    parser = _Parser("pipeline")
    parser.add_argument("--key")
    parser.add_argument("--part", choices=("plan", "evaluate"))
    parser.add_argument(
        "--role", choices=sorted({"all"} | {s.role for s in PLAN_STEPS + EVALUATE_STEPS})
    )
    parser.add_argument("--step", choices=[s.name for s in PLAN_STEPS + EVALUATE_STEPS])
    parser.add_argument("--through-validation", action="store_true")
    parser.add_argument("--planning", choices=("auto", "full", "repair"))
    parser.add_argument("--cutoff")
    parser.add_argument("--stage-receipt")
    parser.add_argument("--lease-seconds", type=int)
    parser.add_argument("--budget-seconds", type=int)
    parser.add_argument("--max-moves", type=int)
    parser.add_argument("--solver", choices=["on", "off"])
    parser.add_argument("--accepted-by")
    actions = parser.add_mutually_exclusive_group()
    for arg in ("status", "late-risk-check", "reconcile-outbox"):
        actions.add_argument("--" + arg, action="store_true")
    args = parser.parse_args(argv)
    if (
        args.lease_seconds is not None
        and not 1 <= args.lease_seconds < 2**31
        or not args.key
        and not (args.status or args.late_risk_check)
        or args.step
        and (args.status or args.late_risk_check or args.reconcile_outbox or args.role == "all")
        or args.through_validation
        and (args.step not in ("schedule_executable", "schedule_forecast") or args.part == "evaluate")
        or args.accepted_by
        and args.role != "signer"
    ):
        raise InvalidArguments()
    return args


def _all(cfg, args):
    """No SQL credentials or inherited secrets in fixture orchestration."""
    if (
        cfg.mode != "fixture"
        or cfg.sql_configured
        or args.status
        or args.late_risk_check
        or args.reconcile_outbox
    ):
        raise SqlError("ROLE_MISMATCH")
    env = {
        "FOCUS_" + name.upper(): str(getattr(cfg, name))
        for name in (
            "mode",
            "app_root",
            "runtime_dir",
            "scenario_id",
            "scope_key",
            "site",
            "program",
            "policy_id",
            "grading_policy_id",
            "gridiron_policy_id",
        )
    }
    env["FOCUS_SOLVER_ENABLED"] = str(cfg.solver_enabled).lower()
    env["FOCUS_GRIDIRON_ENABLED"] = str(cfg.gridiron_enabled).lower()
    roles = (
        (("evaluator", "gridiron") if cfg.gridiron_enabled else ("evaluator",))
        if args.part == "evaluate"
        else ("source", "app", "stager", "signer", "app", "stager", "signer", "app", "retention")
    )
    base = [
        sys.executable,
        "-m",
        "focus.cli",
        "pipeline",
        "--key",
        args.key,
        "--part",
        args.part or "plan",
    ]
    if args.lease_seconds is not None:
        base += ["--lease-seconds", str(args.lease_seconds)]
    outcomes = []
    for i, role in enumerate(roles):
        cmd = [*base, "--role", role]
        if i == 0:
            for name in (
                "cutoff",
                "stage_receipt",
                "planning",
                "budget_seconds",
                "max_moves",
                "solver",
            ):
                value = getattr(args, name)
                if value is not None:
                    cmd.extend(["--" + name.replace("_", "-"), str(value)])
        child = subprocess.run(cmd, capture_output=True, env={**env, "FOCUS_ROLE": role}, check=False)
        try:
            result = strict_loads(child.stdout)
        except ValueError:
            raise SqlError("ROLE_PROCESS_FAILED") from None
        outcomes.append(result)
        if i == 0 and child.returncode:
            return result
    repo = Pipelines(fixture_store(cfg))
    status = repo.status(cfg.scope_key, digest_id("PIP", (cfg.scope_key, args.key)))
    if status is None:
        raise SqlError("PIPELINE_NOT_FOUND")
    return {**status, "roles": outcomes, "status": "ok" if status["state"] == "completed" else "error"}


def _request(services, prior, args):
    if prior:
        data = strict_loads(prior.payload)
        for name in ("part", "planning", "budget_seconds", "max_moves"):
            if getattr(args, name) is not None and getattr(args, name) != data[name]:
                raise SqlError("IDEMPOTENCY_CONFLICT")
        if args.solver and (args.solver == "on") != data["solver_enabled"]:
            raise SqlError("IDEMPOTENCY_CONFLICT")
        if args.cutoff:
            from focus.pipeline_source import _instant

            if _instant(args.cutoff) != prior.cutoff:
                raise SqlError("IDEMPOTENCY_CONFLICT")
        if args.stage_receipt:
            return with_stage_receipt(prior, args.stage_receipt)
        return prior
    part = args.part or "plan"
    if services.settings.role != ("source" if part == "plan" else "evaluator"):
        raise SqlError("BLOCKED")
    return create_request(
        services,
        args.key,
        part=part,
        planning=args.planning,
        cutoff=args.cutoff,
        stage_receipt=args.stage_receipt,
        budget_seconds=args.budget_seconds,
        max_moves=args.max_moves,
        solver_enabled=(services.settings.solver_enabled or None)
        if args.solver is None
        else args.solver == "on",
    )


def _execute(cfg, args):
    if args.role == "all":
        return _all(cfg, args)
    if args.role and args.role != cfg.role:
        raise SqlError("ROLE_MISMATCH")
    if cfg.mode == "live" and not args.status and not (cfg.ci_ref_protected and cfg.ci_code_ref):
        raise SqlError("UNPROTECTED_CODE_REF")
    if args.through_validation and cfg.role != "app":
        raise SqlError("ROLE_MISMATCH")
    store = fixture_store(cfg)
    if store is None:
        raise RepositoryUnavailable
    scope = cfg.scope_key
    repo = Pipelines(store)
    pid = digest_id("PIP", (scope, args.key)) if args.key else None
    if args.status:
        if not pid:
            latest = repo.latest(scope)
            pid = latest.pipeline_id if latest else None
        status = repo.status(scope, pid) if pid else None
        if status is None:
            raise SqlError("PIPELINE_NOT_FOUND")
        return {**status, "status": "ok"}
    if cfg.role not in {s.role for s in PLAN_STEPS + EVALUATE_STEPS}:
        raise SqlError("ROLE_MISMATCH")
    if (args.late_risk_check or args.reconcile_outbox) and cfg.role != "app":
        raise SqlError("ROLE_MISMATCH")
    svc = build_services(cfg, repositories=RuntimeRepositories(store))
    if args.late_risk_check:
        now = svc.clock.now()
        lead = late_risk_lead(svc.policies.planning)
        prior = repo.request(scope, pid) if pid else repo.alert_target(scope, now, now + lead)
        if prior is None:
            # The independent poller starts beside staging, before admission exists.
            return {"status": "ok", "inserted": False, "target_found": False}
    else:
        prior = repo.request(scope, pid)
        if args.reconcile_outbox and prior is None:
            raise SqlError("PIPELINE_NOT_FOUND")
    request = _request(svc, prior, args)
    flow = Pipeline(svc, request, lease_seconds=args.lease_seconds, accepted_by=args.accepted_by)
    if args.late_risk_check:
        return {"status": "ok", "inserted": flow.late_risk_check()}
    if args.reconcile_outbox:
        return {"status": "ok", "inserted": flow.reconcile_outbox()}
    if args.through_validation:
        return flow.run_role(step=args.step, through_validation=True)
    return flow.run_role(step=args.step)


@_guard
def command(argv):
    try:
        return _execute(load_settings(), _parse(argv))
    except SqlError as exc:
        status = "error"
        if exc.code in {"LEASED", "CONTENDED", "BLOCKED"}:
            status = "blocked"
        elif exc.code in {"INVALID_PIPELINE_INPUT", "BUDGET_TOO_LARGE", "INVALID_CUTOFF"}:
            status = "invalid"
        elif exc.code in {"SQL_UNAVAILABLE", "STAGE_RECEIPT_MISSING"}:
            status = "unavailable"
        return {"status": status, "code": exc.code}
    except (RepositoryUnavailable, OSError):
        return {"status": "unavailable", "code": "STORE_UNAVAILABLE"}
