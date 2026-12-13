"""Lazy CLI. Every invocation emits one versioned JSON result."""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass, fields

from focus.codec import canonical_bytes

COMMANDS: dict[str, str] = {
    "status": "focus.commands:status",
    "gridiron-league": "focus.cli:gridiron_league",
    "gridiron-evidence": "focus.cli:gridiron_evidence",
    "gridiron-week": "focus.cli:gridiron_week",
    "gridiron-replay": "focus.cli:gridiron_replay",
    "gridiron-erase": "focus.cli:gridiron_erase",
    "gridiron-calibrate": "focus.cli:gridiron_calibrate",
    "collect-observations": "focus.performance.cli:collect",
    "review-queue": "focus.performance.cli:review",
    "evaluate": "focus.performance.cli:evaluate",
    "recognition": "focus.analytics.recognition_cli:recognition",
    "performance-ledger": "focus.performance.cli:ledger",
    "performance-details": "focus.performance.cli:details",
    "plan-of-record": "focus.performance.cli:plan",
    "pipeline": "focus.orchestration:cli_pipeline",
    "worker": "focus.workers:cli_worker",
    "twin": "focus.analytics.commands:twin",
    "scenario": "focus.analytics.commands:scenario",
    "explain": "focus.analytics.commands:explain",
    "record-explanation": "focus.analytics.commands:record_explanation",
    "retention": "focus.retention:cli_retention",
    "demo-run": "focus.demo_bootstrap:cli_run",
    "demo-bootstrap": "focus.demo_bootstrap:cli_bootstrap",
    "serve": "focus.commands:serve",
    "mcp-stdio": "focus.commands:mcp_stdio",
    "mcp-catalog": "focus.commands:mcp_catalog",
    "policy": "focus.commands:policy",
    "migrate": "focus.migrations:migrate",
    "source-discover": "focus.data.source_cli:source_discover",
    "workforce": "focus.data.workforce_cli:workforce",
    "duration-stats": "focus.data.duration_cli:duration_stats",
    "snapshot-graph": "focus.data.graph_cli:snapshot_graph",
    "eligibility": "focus.data.eligibility_cli:eligibility",
    "validate": "focus.validation.stored:command",
    "prepare-publication": "focus.publication.commands:prepare",
    "publish": "focus.publication.commands:publish",
    "project": "focus.publication.projections:command",
    "dispatch-check": "focus.publication.commands:dispatch",
    "schedule": "focus.engine.schedule_cli:schedule",
    "acquire": "focus.data.acquire_cli:acquire",
    "benchmark": "focus.simulation.benchmark:benchmark",
    "rates": "focus.economics.rates_cli:rates",
    "census": "focus.data.source_cli:census",
    "preflight": "focus.commands:preflight",
}
_EXIT = {
    "ok": 0,
    "completed": 0,
    "COMPLETE": 0,
    "REJECTED": 1,
    "served": 0,
    "error": 1,
    "blocked": 1,
    "busy": 1,
    "invalid": 2,
    "unavailable": 3,
}


@dataclass(frozen=True, slots=True)
class _RetentionWindows:
    retention_player_evidence_days: int
    retention_replay_days: int


def gridiron_policy_projection(policy, *, allow_retention_fallback=False):
    """Resolve the optional policy adapter only when the command needs it.

    A91. Removing the league does not suspend the cleanup of existing data.
    Retain just the typed day counts from the host's validated policy values.
    A broken installation or a missing *dependency* is never a fallback.
    """
    try:
        from focus.gridiron.policy import GridironPolicy
    except ModuleNotFoundError as exc:
        if not allow_retention_fallback or exc.name != "focus.gridiron":
            raise
        fields_needed = {item.name for item in fields(_RetentionWindows)}
        values = {}
        for key, row in policy.values.items():
            name = key.removeprefix("gridiron.").replace(".", "_")
            if name in fields_needed:
                if type(row.value) is not int or row.unit != "days" or name in values:
                    raise ValueError("GRIDIRON_POLICY_INVALID") from None
                values[name] = row.value
        if policy.purpose != "GRIDIRON" or values.keys() != fields_needed:
            raise ValueError("GRIDIRON_POLICY_INVALID") from None
        return _RetentionWindows(**values)
    return GridironPolicy.from_policy(policy)


def gridiron_calibrate(argv):
    """Sample synthetic games without opening a league, identity provider or database."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from time import perf_counter_ns

    from focus.commands import InvalidArguments, _Parser
    from focus.config import load_settings
    from focus.gridiron.sim import calibrate, calibration_markdown
    from focus.policy import load_policy_set

    try:
        parser = _Parser("gridiron-calibrate")
        parser.add_argument("--games", type=int, required=True)
        parser.add_argument("--seed", type=int, required=True)
        parser.add_argument("--out", type=Path)
        args = parser.parse_args(argv)
        if args.games < 1:
            raise InvalidArguments
        cfg = load_settings()
        if cfg.role_configured and cfg.role != "gridiron":
            return {"status": "invalid", "code": "ROLE_MISMATCH"}
        if not cfg.gridiron_enabled:
            return {"status": "invalid", "code": "GRIDIRON_DISABLED"}
        source = load_policy_set(cfg).gridiron
        policy = gridiron_policy_projection(source)
        if args.out is not None:
            args.out.mkdir(parents=True, exist_ok=True)
        started = perf_counter_ns()
        report = calibrate(policy, args.games, args.seed)
        elapsed = max(1, perf_counter_ns() - started)
        milli = (report["games_total"] * 10**12 + elapsed // 2) // elapsed
        report.update(
            policy_id=source.policy_id,
            synthetic=True,
            elapsed_ns=elapsed,
            games_per_second=f"{milli // 1000}.{milli % 1000:03d}",
        )
        if args.out is not None:
            # Complete both files before replacing either prior report.
            with TemporaryDirectory(dir=args.out) as folder:
                staged = Path(folder)
                (staged / "calibration.json").write_bytes(canonical_bytes(report) + b"\n")
                (staged / "calibration.md").write_text(calibration_markdown(report), encoding="utf-8")
                for name in ("calibration.json", "calibration.md"):
                    (staged / name).replace(args.out / name)
        if report["checks"]["sample_size"] and not report["passed"]:
            return {"status": "invalid", "code": "CALIBRATION_FAILED", "report": report}
        return {"status": "ok", "report": report}
    except InvalidArguments:
        return {"status": "invalid", "code": "INVALID_ARGUMENTS"}
    except OSError:
        return {"status": "unavailable", "code": "CALIBRATION_IO_UNAVAILABLE"}
    except (ValueError, TypeError, KeyError):
        return {"status": "invalid", "code": "GRIDIRON_INPUT_INVALID"}


def _weekly_command(argv, kind):
    import re
    from dataclasses import replace
    from datetime import UTC, datetime

    from focus.commands import InvalidArguments, _Parser
    from focus.config import load_settings
    from focus.data.sql import SqlError
    from focus.orchestration import weekly_services, weekly_step
    from focus.runtime import RepositoryUnavailable, build_services
    from focus.workers import WorkerError, enqueue

    try:
        parser = _Parser("gridiron-" + kind)
        if kind == "week":
            select = parser.add_mutually_exclusive_group(required=True)
            select.add_argument("--week")
            select.add_argument("--closed", action="store_true")
            parser.add_argument("--rebuild", action="store_true")
            parser.add_argument("--enqueue", action="store_true")
            parser.add_argument("--as-of")
            parser.add_argument("--idempotency-key")
        elif kind == "replay":
            parser.add_argument("--fixture", required=True)
            parser.add_argument("--revision", type=int)
        else:
            parser.add_argument("--player", required=True)
            parser.add_argument("--request-id", required=True)
        args = parser.parse_args(argv)
        cfg = load_settings()
        role = (
            "retention" if kind == "erase" else "app" if kind == "week" and args.enqueue else "gridiron"
        )
        if cfg.mode != "fixture" or cfg.sql_configured:
            return {"status": "invalid", "code": "FIXTURE_ONLY"}
        if not cfg.role_configured:
            cfg = replace(cfg, role=role)
        if cfg.role != role:
            return {"status": "invalid", "code": "ROLE_MISMATCH"}
        services = build_services(cfg)
        if kind == "erase":
            from focus.data.retention_store import erase_player_evidence

            removed = erase_player_evidence(
                services, args.player, args.request_id, now=services.clock.now()
            )
            return {
                "status": "ok",
                "removed": removed,
                "mode": "fixture",
                "request_id": args.request_id,
            }
        if kind == "replay":
            from focus.gridiron.worker import replay

            if not re.fullmatch("GFX-[0-9a-f]{64}", args.fixture) or (
                args.revision is not None and args.revision < 1
            ):
                raise InvalidArguments
            return replay(
                weekly_services(services, services.clock.now()), args.fixture, args.revision
            ) | {"matches": True}
        if args.week and not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", args.week):
            raise InvalidArguments
        at = datetime.fromisoformat(args.as_of) if args.as_of else services.clock.now()
        if at.utcoffset() is None:
            raise InvalidArguments
        at = at.astimezone(UTC)
        week_id = "closed"
        if args.week is not None:
            from focus.codec import strict_loads
            from focus.gridiron.league import create_league, create_season, week_windows

            source = cfg.app_root / "fixtures/gridiron/demo_league.json"
            spec = strict_loads(source.read_bytes())
            policy = gridiron_policy_projection(services.policies.gridiron)
            if not cfg.gridiron_enabled or not policy.enabled:
                return {
                    "status": "ok",
                    "weeks": [],
                    "not_due": [{"week": args.week, "reason": "GRIDIRON_DISABLED"}],
                }
            league = create_league(None, spec, spec["mode"], cfg, policy=policy)
            season = create_season(league, spec, policy)
            week_id = next(
                (w.id for w in week_windows(season, league.timezone) if w.iso_week == args.week), None
            )
            if not week_id:
                raise ValueError("UNKNOWN_WEEK")
        key = (
            args.idempotency_key
            if args.idempotency_key is not None
            else (f"command|{week_id}|{at.isoformat().replace('+00:00', 'Z')}")
        )
        if (
            not key
            or not key.isascii()
            or not key.isprintable()
            or key.strip() != key
            or len(key) > 128
        ):
            raise InvalidArguments
        if args.enqueue:
            payload = {"as_of": at, "week": args.week, "rebuild": args.rebuild}
            run, replayed = enqueue(
                "gridiron_rebuild_week",
                cfg.scope_key,
                key,
                payload,
                "fixture-gridiron-command",
                services=services,
            )
            return {"status": "ok", "run_id": run.run_id, "created": not replayed, "state": run.status}
        return weekly_step(services, at, key, "COMMAND", only=args.week, rebuild=args.rebuild)
    except InvalidArguments:
        return {"status": "invalid", "code": "INVALID_ARGUMENTS"}
    except (OSError, RepositoryUnavailable):
        return {"status": "unavailable", "code": "GRIDIRON_STORE_UNAVAILABLE"}
    except (WorkerError, SqlError) as error:
        status = (
            "unavailable"
            if error.code in ("REPOSITORY_UNAVAILABLE", "GRIDIRON_LOCK_UNAVAILABLE")
            else "invalid"
        )
        return {"status": status, "code": error.code}
    except (ValueError, TypeError, KeyError, OverflowError) as error:
        token = str(error)
        if not re.fullmatch("GRIDIRON_[A-Z_]{1,54}|UNKNOWN_WEEK", token):
            token = "GRIDIRON_INPUT_INVALID"
        return {"status": "invalid", "code": token}


def gridiron_week(argv):
    return _weekly_command(argv, "week")


def gridiron_replay(argv):
    return _weekly_command(argv, "replay")


def gridiron_erase(argv):
    return _weekly_command(argv, "erase")


def _gridiron_command(argv, *, setup_only):
    """Run the self-contained demonstration with the isolated fixture worker."""
    from dataclasses import replace
    from pathlib import Path

    from focus.codec import strict_loads
    from focus.commands import InvalidArguments, _Parser
    from focus.config import load_settings
    from focus.data.gridiron_inputs import FixtureInputs
    from focus.data.gridiron_setup import save_setup, verify_setup
    from focus.data.sql import SqlError
    from focus.gridiron.evidence import EvidenceReader, collect_week_evidence
    from focus.gridiron.league import build_setup, is_due
    from focus.gridiron.ratings import latest_priors, rate_week
    from focus.runtime import RepositoryUnavailable, build_services

    try:
        parser = _Parser("gridiron-league" if setup_only else "gridiron-evidence")
        if setup_only:
            parser.add_argument("--setup", required=True, type=Path)
        else:
            parser.add_argument("--week", required=True)
            parser.add_argument("--dry-run", action="store_true", required=True)
            parser.add_argument("--corrected", action="store_true")
        args = parser.parse_args(argv)
        cfg = load_settings()
        if cfg.mode != "fixture" or cfg.sql_configured:
            return {"status": "invalid", "code": "FIXTURE_ONLY"}
        if not cfg.role_configured:
            cfg = replace(cfg, role="gridiron")
        if cfg.role != "gridiron":
            return {"status": "invalid", "code": "ROLE_MISMATCH"}
        if not cfg.gridiron_enabled:
            return {"status": "invalid", "code": "GRIDIRON_DISABLED"}
        source = cfg.app_root / "fixtures/gridiron/demo_league.json"
        if setup_only and args.setup.resolve() != source.resolve():
            return {"status": "invalid", "code": "DEMO_SETUP_REQUIRED"}
        spec = strict_loads(source.read_bytes())
        services = build_services(cfg)
        policy = gridiron_policy_projection(services.policies.gridiron)
        inputs = FixtureInputs.from_directory(
            cfg.scope_key, source.parent / "demo_history", corrected=not setup_only and args.corrected
        )
        # Public, disposable demonstration key only. No operational identity provider.
        key = b"TEST-GRIDIRON-IDENTITY"
        setup = build_setup(spec, cfg, policy, identity_key=key, authorities=inputs)
        info = {
            "mode": "fixture",
            "league_mode": setup.league.mode,
            "policy_status": "DEMONSTRATION",
            "league": setup.league.code,
            "season": setup.season.code,
            "authority": "GAME_ONLY",
        }
        if setup_only:
            state = save_setup(services, setup)
            return {
                "status": "ok",
                "result": state,
                **info,
                "weeks": len(setup.weeks),
                "franchises": len(setup.franchises),
                "players": len(setup.players),
                "enrollments": len(setup.enrollments),
                "roster": len(setup.roster),
            }
        if args.week not in {w.iso_week for w in setup.weeks}:
            return {"status": "invalid", "code": "UNKNOWN_WEEK"}
        verify_setup(services, setup)
        repo = EvidenceReader(
            inputs,
            cfg,
            services.policies.grading,
            setup.franchises,
            setup.players,
            setup.enrollments,
            setup.roster,
        )
        through = inputs.evaluate_watermark(cfg.scope_key)
        history = []
        for week in setup.weeks:
            if through is None:
                return {"status": "invalid", "code": "EVALUATE_PENDING"}
            issue = is_due(week, through, through, len(history) == week.number - 1, policy)
            if issue:
                return {"status": "invalid", "code": issue}
            ev = collect_week_evidence(repo, setup.league, setup.season, week, policy, identity_key=key)
            run = rate_week(ev, latest_priors(history), policy)
            if run.outcome == "REJECTED":
                return {"status": "invalid", "code": run.reason, "feeds": run.feeds}
            if week.iso_week == args.week:
                return {
                    "status": "ok",
                    "dry_run": True,
                    **info,
                    "week": week.iso_week,
                    "teams": {f.id: f.focus_team for f in setup.franchises},
                    "corrected_source": args.corrected,
                    "run": run,
                }
            history.append(run)
        raise InvalidArguments
    except InvalidArguments:
        return {"status": "invalid", "code": "INVALID_ARGUMENTS"}
    except (SqlError, OSError, RepositoryUnavailable):
        return {"status": "unavailable", "code": "GRIDIRON_STORE_UNAVAILABLE"}
    except (ValueError, TypeError, KeyError):
        return {"status": "invalid", "code": "GRIDIRON_INPUT_INVALID"}


def gridiron_league(argv):
    return _gridiron_command(argv, setup_only=True)


def gridiron_evidence(argv):
    return _gridiron_command(argv, setup_only=False)


def _run(command: str, argv: list[str]) -> dict:
    if command in {"--help", "-h"} and not argv:
        return {"status": "ok", "commands": sorted(COMMANDS)}
    if command not in COMMANDS:
        return {"status": "invalid", "code": "UNKNOWN_COMMAND", "commands": sorted(COMMANDS)}
    module, name = COMMANDS[command].split(":")
    try:
        handler = getattr(importlib.import_module(module), name)
    except (AttributeError, ImportError):
        return {"status": "unavailable", "code": "COMMAND_UNAVAILABLE"}
    return handler(argv)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = args.pop(0) if args else ""
    envelope = {"schema_version": 1, "command": command if command in COMMANDS else ""}
    try:
        result = _run(command, args)
    except ImportError:
        result = {"status": "unavailable", "code": "COMMAND_UNAVAILABLE"}
    except Exception:  # noqa: BLE001 - isolate failures at the CLI boundary
        # A handler failure must never send settings or a traceback to the caller.
        result = {"status": "error", "code": "COMMAND_FAILED"}
    if command == "mcp-stdio" and result is None:
        # JSON-RPC owns stdout for the complete lifetime of this transport.
        return 0
    try:
        code = _EXIT[result["status"]]
        payload = canonical_bytes({**result, **envelope})
    except (KeyError, TypeError, ValueError):
        code = 2
        payload = canonical_bytes({**envelope, "status": "invalid", "code": "INVALID_RESULT"})
    print(payload.decode("utf-8"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
