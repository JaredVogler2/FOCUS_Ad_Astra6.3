"""A source-role operation with no live fallback or connection inferred from a path."""

from dataclasses import fields
from pathlib import Path

from focus.clock import FIXTURE_CLOCK
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.policy import load_policy_set
from focus.timebase import as_utc


@_guard
def acquire(argv):
    parser = _Parser("acquire")
    parser.add_argument("--mode", choices=("fixture", "live"))
    parser.add_argument("--scenario")
    parser.add_argument("--stage-receipt", type=Path)
    parser.add_argument("--cutoff")
    parser.add_argument("--idempotency-key", required=True)
    args = parser.parse_args(argv)
    # A204 records invalid zone names against the run before any source read.
    cfg = load_settings(defer_zone_check=True)
    if args.mode and args.mode != cfg.mode:
        raise InvalidArguments()
    if cfg.role != "source":
        return {"status": "unavailable", "code": "SOURCE_ROLE_REQUIRED"}
    if cfg.mode != "fixture":
        return {"status": "error", "code": "UNPROTECTED_CODE_REF"}
    scenario = args.scenario or cfg.scenario_id
    if not scenario.isascii() or not scenario.replace("_", "").replace("-", "").isalnum():
        raise InvalidArguments()
    if not args.idempotency_key.strip() or len(args.idempotency_key) > 128:
        raise InvalidArguments()
    try:
        cutoff = as_utc(parse_datetime(args.cutoff)) if args.cutoff else None
    except ValueError:
        raise InvalidArguments() from None
    if cfg.sql_configured:
        if (cfg.sql_host, cfg.sql_port, cfg.sql_database) != ("127.0.0.1", 16393, "FOCUS_VERIFY"):
            return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
        store = SqlStore(SqlConnectionFactory(cfg))
    else:
        store = FixtureStore(cfg.runtime_dir / scenario)
    request = AcquireRequest(
        cfg.mode, cfg.scope_key, cutoff, args.idempotency_key, args.stage_receipt, scenario
    )
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    try:
        result = acquire_admit(request, deps)
    except SqlError as exc:
        if exc.code == "DURATION_SQL_PARITY_DRIFT":
            return {"status": "error", "code": exc.code, "alert": True, "head_moved": False}
        status = "error"
        if exc.code in {"SQL_UNAVAILABLE", "REPOSITORY_UNAVAILABLE"}:
            status = "unavailable"
        elif exc.code == "SOURCE_LOCK_UNAVAILABLE":
            status = "busy"
        elif exc.code == "IDEMPOTENCY_CONFLICT":
            status = "invalid"
        return {"status": status, "code": exc.code}
    return {f.name: getattr(result, f.name) for f in fields(result)}
