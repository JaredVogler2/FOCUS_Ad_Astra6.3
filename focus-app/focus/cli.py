"""Lazy CLI. Every invocation emits one versioned JSON result."""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass, fields

from focus.codec import canonical_bytes

COMMANDS: dict[str, str] = {
    "status": "focus.commands:status",
    "collect-observations": "focus.performance.cli:collect",
    "review-queue": "focus.performance.cli:review",
    "evaluate": "focus.performance.cli:evaluate",
    "recognition": "focus.analytics.recognition_cli:recognition",
    "performance-ledger": "focus.performance.cli:ledger",
    "performance-details": "focus.performance.cli:details",
    "plan-of-record": "focus.performance.cli:plan",
    "pipeline": "focus.orchestration:cli_pipeline",
    "worker": "focus.workers:cli_worker",
    "retention": "focus.retention:cli_retention",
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
    "benchmark": "focus.engine.benchmark:benchmark",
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
