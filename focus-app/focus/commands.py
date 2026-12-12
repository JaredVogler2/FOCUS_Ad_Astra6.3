"""Configuration, execution register and policy inspection. No database access."""

from __future__ import annotations

import argparse
import sys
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
    settings, policies = _configured()
    supported = sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
    checks = [
        {
            "check": "interpreter",
            "status": "PASS" if supported else "FAIL",
            "version": sys.version.split()[0],
        },
        {"check": "settings", "status": "PASS"},
        {
            "check": "ignored",
            "status": "WARN" if settings.ignored or settings.obsolete_keys else "PASS",
            "ignored": settings.ignored,
            "obsolete": settings.obsolete_keys,
        },
        {"check": "session_secret", "status": "WARN" if settings.session_secret_ephemeral else "PASS"},
        {
            "check": "policies",
            "status": "PASS",
            "live_decisions_pending": [g.code for g in policies.live_gaps()],
        },
    ]
    result = {
        "status": "ok",
        "role": args.role,
        "mode": settings.mode,
        "checks": checks,
        "scope": "configuration",
        "sql_driver": settings.sql_driver,
        "live_verified": False,
    }
    if not supported:
        result.update(status="error", code="INTERPRETER_UNSUPPORTED")
    elif args.probe_sql:
        result.update(status="unavailable", code="SQL_PROBE_UNAVAILABLE")
    elif settings.mode == "live":
        result.update(status="blocked", code="LIVE_CHECKS_PENDING")
    return result
