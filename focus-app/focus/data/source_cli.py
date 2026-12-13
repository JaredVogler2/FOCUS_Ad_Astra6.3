"""Read-only source inspection and whole-fleet inventory commands."""

import re
from collections import Counter
from contextlib import closing

from focus.calendar import site_timezone
from focus.clock import FIXTURE_CLOCK
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.datasets import REGISTRY, FixtureDatasetReader
from focus.data.discovery import discover
from focus.data.discovery_store import Discoveries
from focus.data.fixture_store import FixtureStore
from focus.data.scope import CensusError, build_census, read_scope_receipt, reconcile
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.policy import load_policy
from focus.timebase import as_utc


def _settings(args):
    cfg = load_settings()
    if args.mode and args.mode != cfg.mode:
        raise InvalidArguments()
    return cfg


@_guard
def source_discover(argv):
    p = _Parser("source-discover")
    p.add_argument("--mode", choices=("fixture", "live"))
    p.add_argument("--read-only", action="store_true", required=True)
    cfg = _settings(p.parse_args(argv))
    if cfg.mode != "fixture" or cfg.role != "source":
        return {"status": "unavailable", "code": "FIXTURE_SOURCE_ROLE_REQUIRED"}
    if not cfg.sql_configured:
        result = discover(None, cfg.scope_key, cfg.mode)
        store = FixtureStore(cfg.runtime_dir / cfg.scenario_id)
    else:
        if (cfg.sql_host, cfg.sql_port, cfg.sql_database) != ("127.0.0.1", 16393, "FOCUS_VERIFY"):
            return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
        store = SqlStore(SqlConnectionFactory(cfg))
        try:
            with closing(store.factory.connect()) as conn:
                result = discover(conn, cfg.scope_key, cfg.mode, catalog=store.catalog)
        except SqlError:
            result = discover(None, cfg.scope_key, cfg.mode, failed=True)
    return record_discovery(store, result)


def record_discovery(store, result):
    """Persist the outcome before reporting it, even when metadata access failed."""
    try:
        run_id = Discoveries(store).record(result)
    except SqlError as exc:
        return {"status": "blocked", "outcome": result.outcome, "code": exc.code, "recorded": False}
    status = {"MATCH": "ok", "NOT_PROBED": "unavailable", "DRIFT": "invalid", "FAILED": "error"}
    return {
        "status": status[result.outcome],
        "outcome": result.outcome,
        "discovery_run_id": run_id,
        "contracts_sha": result.contracts_sha,
        "objects": len(result.payload),
        "findings": result.findings,
        "recorded": True,
    }


@_guard
def census(argv):
    p = _Parser("census")
    p.add_argument("--dry-run", required=True, action="store_true")
    p.add_argument("--mode", choices=("fixture", "live"))
    p.add_argument("--cutoff")
    p.add_argument("--scenario")
    args = p.parse_args(argv)
    cfg = _settings(args)
    if cfg.mode != "fixture":
        return {"status": "unavailable", "code": "LIVE_SOURCE_NOT_CONFIGURED"}
    scenario = args.scenario or cfg.scenario_id
    if not re.fullmatch("[A-Za-z0-9_-]+", scenario):
        raise InvalidArguments()
    try:
        cutoff = as_utc(parse_datetime(args.cutoff)) if args.cutoff else FIXTURE_CLOCK.now()
    except ValueError:
        raise InvalidArguments() from None
    path = cfg.app_root / "fixtures" / "inputs" / scenario
    policy = load_policy(cfg.app_root, cfg.policy_id)
    reader = FixtureDatasetReader(
        site_zone=site_timezone(policy),
        timezone_map=cfg.source_timezone_map_json,
        scope_key=cfg.scope_key,
    )
    master = reader.capture(REGISTRY["master_task_list"], path, cutoff)
    scope_receipt = reader.capture(REGISTRY["scope_receipt"], path, cutoff)
    if not master.captured:
        return {
            "status": "blocked",
            "code": "CENSUS_UNAVAILABLE",
            "cause": master.error_code or master.status,
        }
    try:
        scope, gaps = read_scope_receipt(scope_receipt, cfg)
        inventory = build_census(master, scope, policy)
        proof = reconcile(inventory, inventory.dispositions)
    except CensusError as exc:
        return {"status": "blocked", "code": exc.code}
    if not proof.ok:
        return {"status": "blocked", "code": "CENSUS_NOT_RECONCILED"}
    return {
        "status": "ok",
        "basis": scope.basis,
        "cutoff": cutoff,
        "scenario": scenario,
        "master_content_sha": master.content_sha,
        "aircraft": len(inventory.lines),
        "rows": inventory.rows,
        "jobs": len(inventory.jobs),
        "duplicate_rows": proof.duplicate_rows,
        "lines": [
            {
                "line": line,
                "statuses": {
                    k if k is not None else "<invalid>": count
                    for k, count in inventory.status_counts[line].items()
                },
            }
            for line in inventory.lines
        ],
        "dispositions": dict(proof.counts),
        "reconciled": True,
        "scope_receipt": scope_receipt.status,
        "gaps": dict(Counter(g.code for g in (*gaps, *inventory.gaps))),
    }
