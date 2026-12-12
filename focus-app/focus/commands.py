"""Configuration, execution register and policy inspection. No database access."""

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
        "heads": None,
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


@_guard
def serve(argv):
    from focus.web.app import create_app
    from focus.web.app import serve as listen

    parser = _Parser("serve")
    parser.add_argument("--bind")
    parser.add_argument("--port", type=int)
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
    app = create_app(settings)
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
