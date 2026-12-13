"""Synthetic observation commands. Service roles and scope come from settings."""

from dataclasses import replace
from datetime import date

from focus.clock import FixedClock
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.observation_store import Observations
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.performance.collection import collect_observations
from focus.performance.registry import load_registry
from focus.performance.rollup import RollupError
from focus.pipeline_evaluate import _collection, queue_twin
from focus.pipeline_source import _instant
from focus.runtime import RepositoryUnavailable, build_services


def _execute(argv, command):
    parser = _Parser(command)
    parser.add_argument("--scope")
    parser.add_argument("--mode", choices=("fixture", "live"))
    parser.add_argument("--as-of", required=command == "collect-observations")
    if command == "review-queue":
        parser.add_argument("--limit", type=int, default=100)
    if command == "plan-of-record":
        parser.add_argument("--team", required=True)
        parser.add_argument("--shift-id", required=True)
    if command == "evaluate":
        parser.add_argument("--team")
        target = parser.add_mutually_exclusive_group(required=True)
        target.add_argument("--shift", "--shift-id", dest="shift_id")
        target.add_argument("--closed", action="store_true")
    if command == "performance-ledger":
        parser.add_argument("--from", dest="start", type=date.fromisoformat)
        parser.add_argument("--to", dest="end", type=date.fromisoformat)
        parser.add_argument("--freeze-period", action="store_true")
        parser.add_argument("--level", choices=("team", "superintendent", "business_unit"))
        parser.add_argument("--node")
        parser.add_argument("--period")
        parser.add_argument("--shift", type=int, choices=(1, 2, 3))
    if command == "performance-details":
        parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    cfg = load_settings()
    if args.scope is None:
        args.scope = cfg.scope_key
    if cfg.scope_key != args.scope:
        return {"status": "error", "code": "SCOPE_MISMATCH"}
    if args.mode and args.mode != cfg.mode:
        raise InvalidArguments
    # Support the documented standalone fixture demo. An explicitly bound
    # principal, SQL connection or live invocation never gains an evaluator role.
    role = "retention" if command == "performance-details" else "evaluator"
    if cfg.mode == "fixture" and not cfg.sql_configured and not cfg.role_configured:
        cfg = replace(cfg, role=role)
    if cfg.role != role:
        return {"status": "error", "code": "ROLE_MISMATCH"}
    store = fixture_store(cfg)
    if store is None:
        raise RepositoryUnavailable
    at = _instant(args.as_of, "BAD_DATETIME") if args.as_of else None
    if at and cfg.mode != "fixture" and command in ("performance-details", "performance-ledger"):
        raise InvalidArguments
    services = build_services(
        cfg,
        repositories=RuntimeRepositories(store),
        clock=FixedClock(at) if at and cfg.mode == "fixture" else None,
    )
    if command == "performance-details":
        from focus.performance.details import retention

        return {"status": "ok", "scope": args.scope, **retention(services, apply=args.apply)}
    if command == "performance-ledger":
        from focus.performance import history

        if not args.freeze_period and any((args.level, args.node, args.period, args.shift)):
            raise InvalidArguments
        if (args.start is None) != (args.end is None) or (args.freeze_period and not args.start):
            raise InvalidArguments
        if args.start and args.end < args.start:
            raise InvalidArguments
        receipt = {"status": "ok", "scope": args.scope}
        if args.freeze_period:
            from focus.performance.rollup import freeze_period

            frozen = freeze_period(
                services,
                level=args.level or "business_unit",
                node=args.node,
                period=args.period or "custom",
                start=args.start,
                end=args.end,
                shift=args.shift,
            )
            receipt["frozen"] = frozen.evaluation
            receipt["appended"] = frozen.appended
        else:
            receipt.update(history.rebuild(services, args.start, args.end))
        return receipt
    if command == "collect-observations":
        run = collect_observations(services, at)
        return {
            "status": "ok",
            "scope": args.scope,
            **_collection(run),
            "quarantine_count": len(run.quarantine),
            "quarantine": run.quarantine[:100],
            "truncated": len(run.quarantine) > 100,
            "graph_snapshot_id": run.graph_snapshot_id,
        }
    head = Observations(store).head(args.scope)
    if at is None:
        at = services.clock.now()
        if head:
            at = max(at, head[1].as_of)
    if command == "evaluate":
        from focus.analytics.recognition_worker import after_evaluation
        from focus.performance.evaluation import evaluate_cut

        if (args.team is not None and not args.team.strip()) or (
            args.shift_id is not None and not args.shift_id.strip()
        ):
            raise InvalidArguments
        saved, unassigned = evaluate_cut(services, at, team=args.team, shift_id=args.shift_id)
        queue_twin(services, saved)
        return {
            "status": "ok",
            "scope": args.scope,
            "as_of": at,
            "evaluated": len(saved),
            "appended": sum(s.appended for s in saved),
            "unchanged": sum(not s.appended for s in saved),
            "unassigned_completions": unassigned,
            "evaluations": [s.evaluation for s in saved],
            "recognition": after_evaluation(services, at),
        }
    if command == "review-queue":
        from focus.performance.commands import review_queue

        return review_queue(services, args.scope, at, limit=args.limit)
    if not args.team.strip() or not args.shift_id.strip():
        raise InvalidArguments
    reg = load_registry(services, at)
    if args.shift_id not in reg.shifts:
        return {"status": "invalid", "code": "BAD_SHIFT"}
    record = reg.plan_of_record(args.team, args.shift_id)
    goal = reg.goal_of_record(args.team, args.shift_id)
    return {
        "status": "ok",
        "scope": args.scope,
        "as_of": at,
        "team": args.team,
        "shift_id": args.shift_id,
        "plan_id": record.plan_id if record else None,
        "goal_id": goal.id if goal else None,
        "frozen_units": len(goal.units) if goal else 0,
        "original_spm": goal.b0 if goal else None,
        "finalized_at_utc": record.plan.finalized_at_utc if record else None,
        "stand_in": record.stand_in if record else None,
        "reason": None if record else "NO_OBLIGATION_PLAN",
    }


def _command(name):
    @_guard
    def run(argv):
        try:
            return _execute(argv, name)
        except RepositoryUnavailable:
            return {"status": "unavailable", "code": "STORE_UNAVAILABLE"}
        except RollupError as exc:
            return {"status": "invalid", "code": exc.code}
        except SqlError as exc:
            unavailable = exc.code in {
                "SQL_UNAVAILABLE",
                "SQL_NOT_CONFIGURED",
                "REPOSITORY_UNAVAILABLE",
            }
            return {"status": "unavailable" if unavailable else "error", "code": exc.code}

    return run


collect = _command("collect-observations")
review = _command("review-queue")
plan = _command("plan-of-record")

evaluate = _command("evaluate")
ledger = _command("performance-ledger")
details = _command("performance-details")
