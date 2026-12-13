"""Configuration, execution register, scoped runtime summaries and policy inspection."""

from __future__ import annotations

import argparse
import ipaddress
from collections import Counter
from functools import wraps

from focus import execution
from focus.config import ROLES, SettingsError, load_settings, public_view
from focus.policy import Policy, PolicyError, load_policy, load_policy_set
from focus.web.api import command_budget_allowed


class InvalidArguments(ValueError):
    pass


class _Parser(argparse.ArgumentParser):
    def __init__(self, name):
        super().__init__(prog=f"focus {name}", allow_abbrev=False, add_help=False)

    def error(self, message):
        raise InvalidArguments()


def _guard(fn):
    @wraps(fn)
    def handle(argv):
        try:
            return fn(argv)
        except InvalidArguments:
            return {"status": "invalid", "code": "INVALID_ARGUMENTS"}
        except SettingsError as exc:
            return {
                "status": "invalid",
                "code": "SETTINGS_INVALID",
                "reason": exc.code,
                "name": exc.name,
            }
        except PolicyError as exc:
            return {"status": "invalid", "code": exc.code}

    return handle


def _summary(bundle: Policy) -> dict:
    return {
        "policy_key": bundle.policy_key,
        "revision": bundle.revision,
        "purpose": bundle.purpose,
        "mode": bundle.mode,
        "scope": bundle.scope,
        "policy_id": bundle.policy_id,
        "content_sha": bundle.content_sha,
        "semantic_sha": bundle.semantic_sha,
        "authority_counts": dict(Counter(v.authority for v in bundle.values.values())),
        "open_decisions": [d.id for d in bundle.open_decisions],
    }


def _configured():
    settings = load_settings()
    policies = load_policy_set(settings)
    if not command_budget_allowed(settings.worker_budget_seconds, policies.planning):
        raise SettingsError("OUT_OF_RANGE", "FOCUS_WORKER_BUDGET_SECONDS")
    return settings, policies


def _runtime_status(settings):
    """Report the latest committed public facts without repairing or advancing a run."""
    from focus.codec import strict_loads
    from focus.data.fixture_access import fixture_store
    from focus.data.runtime_store import Pipelines, RuntimeRepositories
    from focus.data.sql import SqlError
    from focus.runtime import RepositoryUnavailable

    try:
        store = fixture_store(settings)
        if store is None:
            raise RepositoryUnavailable
        scope = settings.scope_key
        # SQL logins with only step permissions must not acquire extra grants
        # to display the public service heads.
        heads = None
        if not settings.sql_configured or settings.role in {"web", "app", "evaluator", "installer"}:
            current = RuntimeRepositories(store).heads(scope)

            def plan(row):
                if row is None:
                    return None
                return {
                    "plan_id": row.plan_id,
                    "version": row.version,
                    "accepted_at_utc": row.accepted_at,
                }

            heads = {
                "source": None
                if current.source is None
                else {
                    "source_run_id": current.source.run_id,
                    "version": current.source.version,
                    "cutoff_utc": current.source.cutoff_utc,
                },
                "executable": plan(current.executable),
                "forecast": plan(current.forecast),
            }
        repo = Pipelines(store)
        latest = (
            None
            if settings.sql_configured and settings.role in {"dispatcher", "rates"}
            else repo.latest(scope)
        )
        summary = None
        if latest is not None:
            pid = latest.pipeline_id
            part = strict_loads(latest.payload).get("part")
            summary = {
                "pipeline_id": pid,
                "part": part if part in ("plan", "evaluate") else None,
                "state": None,
                "version": None,
                "window": None,
                "engineering": None,
                "readiness_gaps": None,
            }
            report = repo.status(scope, pid)
            if report is not None:
                if report["scope"] != scope or report["pipeline_id"] != pid:
                    raise RepositoryUnavailable
                summary.update(state=report["state"], version=report["version"])
                if report.get("stale"):
                    summary["stale"] = True
                if part == "plan":
                    summary["window"] = {
                        k: report["window"].get(k)
                        for k in (
                            "budget_minutes",
                            "data_cut_utc",
                            "plan_and_dashboard_ready_utc",
                            "target_shift_start_utc",
                            "minutes",
                            "within_budget",
                            "late",
                            "warn",
                            "page",
                        )
                    }
                    summary["engineering"] = {
                        k: report["engineering"].get(k)
                        for k in (
                            "target_seconds",
                            "first_pull_utc",
                            "authorized_display_utc",
                            "elapsed_seconds",
                            "within_target",
                            "display_by_shift_start",
                            "reason",
                        )
                    }
                    if report.get("source_run_id"):
                        summary["readiness_gaps"] = report["readiness_gaps"]
        return {"heads": heads, "latest_pipeline": summary}
    except (KeyError, TypeError, ValueError, AttributeError, OSError, RepositoryUnavailable, SqlError):
        # The execution register is still useful. Never print raw store exceptions.
        return {
            "heads": None,
            "latest_pipeline": None,
            "status": "unavailable",
            "code": "STORE_UNAVAILABLE",
        }


@_guard
def status(argv):
    parser = _Parser("status")
    parser.add_argument("--init", action="store_true")
    args = parser.parse_args(argv)
    settings, policies = _configured()
    try:
        register = execution.status(settings.app_root, init=args.init)
    except ValueError:
        return {"status": "invalid", "code": "INVALID_REGISTER"}
    except OSError:
        return {"status": "unavailable", "code": "REGISTER_UNAVAILABLE"}
    return {
        "status": "ok",
        **register,
        "settings": public_view(settings),
        **_runtime_status(settings),
        "policies": {
            key: _summary(getattr(policies, key)) for key in ("planning", "grading", "gridiron")
        },
    }


@_guard
def policy(argv):
    parser = _Parser("policy")
    parser.add_argument("action", choices=["show", "verify", "diff"])
    parser.add_argument("--policy", required=True)
    parser.add_argument("--against")
    args = parser.parse_args(argv)
    if (args.action == "diff") != (args.against is not None):
        raise InvalidArguments()
    settings = load_settings()
    bundle = load_policy(settings.app_root, args.policy)
    result = {"status": "ok", "action": args.action, **_summary(bundle)}
    if args.action == "show":
        result["document"] = bundle.content_document
        result["live_gaps"] = bundle.live_gaps()
    if args.action == "diff":
        other = load_policy(settings.app_root, args.against)
        result["against"] = _summary(other)
        result["semantic_changed"] = bundle.semantic_sha != other.semantic_sha
        result["content_changed"] = bundle.content_sha != other.content_sha
        result["changes"] = {
            key: {"before": other.values.get(key), "after": bundle.values.get(key)}
            for key in sorted(bundle.values.keys() | other.values.keys())
            if bundle.values.get(key) != other.values.get(key)
        }
    return result


@_guard
def preflight(argv):
    parser = _Parser("preflight")
    parser.add_argument("--role", choices=ROLES, default="web")
    parser.add_argument("--probe-sql", action="store_true")
    args = parser.parse_args(argv)
    from focus.preflight import preflight as inspect_role

    return inspect_role(args.role, probe_sql=args.probe_sql).as_dict()


def demo_clock(settings, closed):
    if not closed:
        return None
    if (
        settings.mode != "fixture"
        or settings.sql_host
        or settings.scenario_id != "manufacturing_demo"
        or settings.scope_key != "SITE=DEMO;PROGRAM=787"
    ):
        raise InvalidArguments()
    from focus.clock import CLOSED_DEMO_CLOCK

    return CLOSED_DEMO_CLOCK


@_guard
def serve(argv):
    from focus.web.app import create_app
    from focus.web.app import serve as listen

    parser = _Parser("serve")
    parser.add_argument("--bind")
    parser.add_argument("--port", type=int)
    parser.add_argument("--closed-demo", action="store_true")
    args = parser.parse_args(argv)
    settings = load_settings()
    bind = settings.bind if args.bind is None else args.bind
    port = settings.port if args.port is None else args.port
    try:
        if bind != "localhost":
            ipaddress.ip_address(bind)
    except ValueError:
        raise InvalidArguments() from None
    if not 1 <= port <= 65535:
        raise InvalidArguments()
    app = create_app(settings, clock=demo_clock(settings, args.closed_demo))
    try:
        listen(app, bind=bind, port=port)
    except OSError:
        return {"status": "error", "code": "LISTENER_UNAVAILABLE"}
    return {"status": "served"}


def _mcp_options(command, argv):
    from focus.runtime import build_services
    from focus.web.security import DEMO_PERSONAS

    parser = _Parser(command)
    parser.add_argument("--persona", choices=list(DEMO_PERSONAS))
    args = parser.parse_args(argv)
    services = build_services()
    if args.persona and (
        services.settings.mode != "fixture" or services.settings.identity_provider != "fixture"
    ):
        raise InvalidArguments()
    return services, args.persona


@_guard
def mcp_catalog(argv):
    from focus.mcp.catalog import catalog
    from focus.web.operations import REGISTRY

    _mcp_options("mcp-catalog", argv)
    return {"status": "ok", **catalog(REGISTRY)}


@_guard
def mcp_stdio(argv):
    from focus.mcp.stdio import run

    services, persona = _mcp_options("mcp-stdio", argv)
    if run(services, persona) != 0:
        raise InvalidArguments()
