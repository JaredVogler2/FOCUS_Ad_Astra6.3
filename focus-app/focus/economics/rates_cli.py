"""Operate the rate repository or build scenario import files (D-31, A211)."""

from datetime import UTC, datetime
from pathlib import Path

from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.economics import rate_file
from focus.economics.rate_table_store import RateTableStore
from focus.ids import require_id
from focus.policy import load_policy
from focus.timebase import as_utc


def _arguments(command, argv):
    parser = _Parser(f"rates {command}")
    if command == "load":
        parser.add_argument("--rates", type=Path, required=True)
        parser.add_argument("--customers", type=Path, required=True)
        parser.add_argument("--scope", required=True)
        parser.add_argument("--key", required=True)
        parser.add_argument("--decision", required=True)
        parser.add_argument("--effective-from")
        parser.add_argument("--owner")
        parser.add_argument("--activate", action="store_true")
        parser.add_argument("--expected-version", type=int)
    elif command == "verify":
        parser.add_argument("--rate-table", required=True)
    elif command == "show":
        parser.add_argument("--customer")
        parser.add_argument("--model", choices=tuple(rate_file.MODELS))
    else:
        raise InvalidArguments()
    return parser.parse_args(argv)


def _inputs(args, rate_column):
    problems = []
    parsed = []
    for name, path, parse in (
        ("rates", args.rates, lambda data: rate_file.parse_rates(data, rate_column)),
        ("customers", args.customers, rate_file.parse_customers),
    ):
        try:
            raw = path.read_bytes()
            parsed.append((raw, parse(raw)))
        except OSError:
            problems.append("RATE_FILE_UNREADABLE " + name)
        except rate_file.RateFileError as error:
            problems.extend(error.problems)
    if problems:
        raise rate_file.RateFileError(problems)
    return parsed


def _load(repo, cfg, args):
    if (
        args.activate != (args.expected_version is not None)
        or args.activate
        and not 0 <= args.expected_version < 2**63 - 1
    ):
        raise InvalidArguments()
    try:
        # Defaults match the published fixture seed, including its D-31 effective date.
        effective = (
            as_utc(parse_datetime(args.effective_from))
            if args.effective_from
            else datetime(2026, 11, 11, tzinfo=UTC)
        )
    except ValueError:
        raise InvalidArguments() from None
    rate_column = rate_file.policy_rate_column(load_policy(cfg.app_root, cfg.policy_id))
    (rb, rate_table), (cb, customers) = _inputs(args, rate_column)
    digest = rate_file.canonical_sha(args.scope, rate_table, customers)
    owner = args.owner if args.owner is not None else "program owner (D-31, 2026-11-11)"
    result = repo.load(
        rb,
        cb,
        rate_table,
        customers,
        scope=args.scope,
        key=args.key,
        decision=args.decision,
        effective_from=effective,
        owner=owner,
        canonical_sha=digest,
        source_file_name=args.rates.name,
        customer_file_name=args.customers.name,
        rate_column=rate_column,
    )
    version = None
    if args.activate:
        version = repo.activate(
            args.scope, result.rate_table_id, args.expected_version, args.decision, actor="rates"
        )
    return {
        "status": "ok",
        "outcome": "replayed" if result.replayed else "stored",
        "rate_table_id": result.rate_table_id,
        "version": version,
        "rates": len(rate_table.rows),
        "operators": rate_table.operator_count,
        "customers": len(customers.rows),
    }


@_guard
def rates(argv: list[str]) -> dict:
    if not argv:
        raise InvalidArguments()
    command = argv[0]
    if command == "build":
        return rate_file.build(argv[1:])
    args = _arguments(command, argv[1:])
    cfg = load_settings()
    if cfg.mode != "fixture" or cfg.role != "rates":
        return {"status": "unavailable", "code": "FIXTURE_RATES_ROLE_REQUIRED"}
    try:
        if cfg.sql_host:
            if not cfg.sql_configured or (cfg.sql_host, cfg.sql_port, cfg.sql_database) != (
                "127.0.0.1",
                16393,
                "FOCUS_VERIFY",
            ):
                return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
            repo = RateTableStore(SqlStore(SqlConnectionFactory(cfg)))
        else:
            repo = RateTableStore(FixtureStore(cfg.runtime_dir / cfg.scenario_id))
        if command == "load":
            return _load(repo, cfg, args)
        if command == "verify":
            try:
                require_id(args.rate_table, "RTB")
            except ValueError:
                raise InvalidArguments() from None
            match = repo.verify(args.rate_table)
            return {
                "status": "ok" if match else "invalid",
                "outcome": "match" if match else "difference",
                "rate_table_id": args.rate_table,
            }
        rows = [
            row
            for row in repo.coverage(cfg.scope_key)
            if (args.customer is None or row["CustomerCode"] == args.customer)
            and (args.model is None or row["MinorModelText"] == args.model)
        ]
        return {"status": "ok", "scope_key": cfg.scope_key, "rows": rows}
    except rate_file.RateFileError as error:
        return {
            "status": "error",
            "outcome": "invalid_input",
            "code": error.code,
            "problems": error.problems,
        }
    except SqlError as error:
        if error.code in {"SQL_UNAVAILABLE", "SQL_PERMISSION_DENIED", "REPOSITORY_UNAVAILABLE"}:
            return {"status": "unavailable", "code": error.code}
        if command == "verify":
            return {"status": "invalid", "outcome": "difference", "code": error.code}
        return {"status": "error", "code": error.code}
