"""Synthetic observation commands. Service roles and scope come from settings."""

import os
from dataclasses import replace

from focus.clock import FixedClock
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.observation_store import Observations
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.performance.collection import collect_observations
from focus.performance.registry import load_registry
from focus.pipeline_evaluate import _collection
from focus.pipeline_source import _instant
from focus.runtime import RepositoryUnavailable, build_services


def _execute(argv, command):
    parser = _Parser(command)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--mode", choices=("fixture", "live"))
    parser.add_argument("--as-of", required=command == "collect-observations")
    if command == "review-queue":
        parser.add_argument("--limit", type=int, default=100)
    if command == "plan-of-record":
        parser.add_argument("--team", required=True)
        parser.add_argument("--shift-id", required=True)
    args = parser.parse_args(argv)
    cfg = load_settings()
    if cfg.scope_key != args.scope:
        return {"status": "error", "code": "SCOPE_MISMATCH"}
    if args.mode and args.mode != cfg.mode:
        raise InvalidArguments
    # Support the documented standalone fixture demo. An explicitly bound
    # principal, SQL connection or live invocation never gains an evaluator role.
    if cfg.mode == "fixture" and not cfg.sql_configured and "FOCUS_ROLE" not in os.environ:
        cfg = replace(cfg, role="evaluator")
    if cfg.role != "evaluator":
        return {"status": "error", "code": "ROLE_MISMATCH"}
    store = fixture_store(cfg)
    if store is None:
        raise RepositoryUnavailable
    at = _instant(args.as_of, "BAD_DATETIME") if args.as_of else None
    services = build_services(
        cfg,
        repositories=RuntimeRepositories(store),
        clock=FixedClock(at) if at and cfg.mode == "fixture" else None,
    )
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
