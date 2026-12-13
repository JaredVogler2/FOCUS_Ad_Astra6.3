"""Role-specific configuration checks and an optional disposable SQL role probe."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from focus.config import ROLES, Settings, SettingsError, load_settings
from focus.policy import PolicyError
from focus.runtime import Services, build_services
from focus.web.api import command_budget_allowed

_ALIASES = {"settings.ignored": "ignored", "settings.obsolete": "obsolete", "policy": "policies"}
_PIPELINE_ROLES = {
    "source": "focus_source_worker",
    "app": "focus_pipeline_worker",
    "stager": "focus_stager",
    "signer": "focus_signer",
    "evaluator": "focus_evaluator",
    "gridiron": "focus_gridiron_worker",
    "retention": "focus_retention",
}


@dataclass(frozen=True, slots=True)
class PreflightResult:
    status: str
    role: str
    mode: str
    platform: str
    sql_driver: str
    checks: tuple[dict, ...]
    code: str | None = None

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(row["name"] for row in self.checks if row["status"] == "FAIL")

    def as_dict(self) -> dict:
        checked = any(row["name"] == "sql_probe" and row["status"] == "PASS" for row in self.checks)
        return {
            "status": self.status,
            "role": self.role,
            "mode": self.mode,
            "platform": self.platform,
            "sql_driver": self.sql_driver,
            "checks": list(self.checks),
            "failed": list(self.failed),
            "scope": "configuration_and_disposable_role" if checked else "configuration",
            "live_verified": False,
            "note": (
                "Disposable SQL role checked. Migrations and operational readiness remain unverified."
                if checked
                else "Configuration only. SQL role membership, migrations and readiness are unverified."
            ),
            **({"code": self.code} if self.code else {}),
        }


def _writable(path: Path) -> bool:
    """Check the runtime directory or its nearest existing parent without creating it."""
    for folder in (path, *path.parents):
        if folder.exists() or folder.is_symlink():
            return folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)
    return False


def _check_routes(services: Services) -> tuple[bool, str]:
    from focus.web.app import create_app
    from focus.web.operations import REGISTRY

    app = create_app(services=services, registry=REGISTRY)
    expected = sorted((op.method, "/api/v1" + op.path) for op in app.extensions["focus_registry"])
    actual = sorted(
        (method, rule.rule.replace("<", "{").replace(">", "}"))
        for rule in app.url_map.iter_rules()
        if rule.rule.startswith("/api/v1/") and rule.rule != "/api/v1/openapi.json"
        for method in rule.methods - {"HEAD", "OPTIONS"}
    )
    return actual == expected, f"{len(actual)} API routes, {len(expected)} registered operations"


def _probe_pipeline_role(settings: Settings, role: str) -> bool | None:
    """Opt-in read-only check on the same restricted SQL target as the fixture CLI."""
    from focus.data.fixture_access import fixture_store
    from focus.data.sql import SqlError

    if role not in _PIPELINE_ROLES or settings.role != role or not settings.sql_configured:
        return None
    try:
        store = fixture_store(settings)
        if store is None:
            return None
        with store.transaction() as cursor:
            cursor.execute(
                "SELECT DB_NAME(),CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),IS_MEMBER('db_owner')"
            )
            if cursor.fetchone() != ("FOCUS_VERIFY", 16, 0):
                return False
            cursor.execute(
                "SELECT name FROM sys.database_principals WHERE type='R' AND IS_ROLEMEMBER(name)=1"
            )
            memberships = {row[0] for row in cursor.fetchall() if row[0].startswith("focus_")}
            if memberships != {_PIPELINE_ROLES[role]}:
                return False
            proc = store.resolve("focus.usp_ClaimPipelineStep")
            cursor.execute("SELECT HAS_PERMS_BY_NAME(%s,'OBJECT','EXECUTE')", (proc,))
            return cursor.fetchone() == (1,)
    except (OSError, SqlError):
        return None


def preflight(
    role: str, *, probe_sql: bool = False, settings: Settings | None = None
) -> PreflightResult:
    """Check the requested role and preserve the stage 01 check names for CLI consumers."""
    if role not in ROLES:
        raise SettingsError("BAD_CHOICE", "FOCUS_ROLE")
    settings = settings if settings is not None else load_settings()
    live = settings.mode == "live"
    checks: list[dict] = []

    def add(name: str, status: str, detail: str, **fields) -> None:
        checks.append(
            {
                "name": name,
                "check": _ALIASES.get(name, name),
                "status": status,
                "detail": detail,
                **fields,
            }
        )

    supported = sys.implementation.name == "cpython" and sys.version_info[:2] == (3, 12)
    add(
        "interpreter",
        "PASS" if supported else "FAIL",
        "Requires CPython 3.12",
        version=sys.version.split()[0],
    )
    add("settings", "PASS", "Settings parsed")
    mismatch = (role in _PIPELINE_ROLES or settings.role in _PIPELINE_ROLES) and settings.role != role
    if role in _PIPELINE_ROLES or mismatch:
        add(
            "pipeline_role",
            "FAIL" if mismatch else "PASS",
            "FOCUS_ROLE does not match the requested pipeline role"
            if mismatch
            else "Configured process role matches the requested role",
            expected_sql_role=_PIPELINE_ROLES.get(role),
        )
        if live:
            add(
                "protected_ref",
                "PASS" if settings.ci_ref_protected and settings.ci_code_ref else "WARN",
                "Live pipeline actions require protected CI provenance",
            )
    if role == "app":
        solver = settings.solver_enabled
        available = find_spec("ortools") is not None if solver else False
        add(
            "solver",
            "WARN" if solver and not available else "PASS",
            ("OR-Tools package found" if available else "Optional solver package unavailable")
            if solver
            else "Optional solver disabled in settings",
        )
        add(
            "native_protocol",
            "WARN" if settings.native_core else "PASS",
            "Native protocol unverified. Python reference required"
            if settings.native_core
            else "Python reference selected",
        )
    ignored, obsolete = list(settings.ignored_keys), list(settings.obsolete_keys)
    add(
        "settings.ignored",
        "WARN" if ignored else "PASS",
        f"{len(ignored)} ignored",
        ignored=ignored,
        obsolete=obsolete,
    )
    add(
        "settings.obsolete",
        "WARN" if obsolete else "PASS",
        f"{len(obsolete)} obsolete",
        obsolete=obsolete,
    )
    add("platform", "PASS", settings.platform)
    if live:
        trusted = settings.identity_provider == "trusted_header" or (
            settings.identity_provider == "posit_connect" and settings.platform == "posit_connect"
        )
        add("identity", "PASS" if trusted else "FAIL", settings.identity_provider)
    if settings.session_secret_ephemeral:
        add("session_secret", "FAIL" if live else "WARN", "Ephemeral session secret")
    else:
        add("session_secret", "PASS", "Persistent session secret configured")
    insecure = settings.platform != "local" and not settings.secure_cookies
    add(
        "cookies", "WARN" if insecure else "PASS", "Secure" if settings.secure_cookies else "Not secure"
    )
    add(
        "inprocess_worker",
        "FAIL" if live and settings.inprocess_worker else "PASS",
        "Enabled" if settings.inprocess_worker else "Disabled",
    )
    if role == "signer" and live and not (settings.sign_key_id and settings.sign_key_ref):
        add("signing", "FAIL", "Signer needs a key ID and reference")
    elif role != "signer" and (settings.sign_key_id or settings.sign_key_ref):
        add("signing", "WARN", "Signing configuration outside the signer")
    else:
        add("signing", "PASS", "No signing configuration conflict")
    # P03-17. Only a LIVE_PERSONAL league requires a person key. Stage 24
    # owns that check against actual league records.
    misplaced = role != "gridiron" and settings.gridiron_identity_key_ref is not None
    add(
        "gridiron",
        "WARN" if misplaced else "PASS",
        "Identity key configured outside the Gridiron worker"
        if misplaced
        else "No misplaced identity key",
    )
    add(
        "mcp",
        "WARN" if settings.mcp_enabled else "PASS",
        "Enabled" if settings.mcp_enabled else "Disabled",
    )
    missing = settings.llm_provider == "bcai" and not (
        settings.bcai_endpoint and settings.bcai_credential_ref
    )
    # OD-18 is unresolved. Reject any explicit live selection, even before
    # live policies or credentials are available. The default remains local.
    unapproved = live and settings.llm_provider == "bcai"
    if unapproved:
        add("explanations", "FAIL", "BCAI_NOT_APPROVED", code="BCAI_NOT_APPROVED")
    elif missing:
        add("explanations", "FAIL", "BCAI needs a TLS endpoint and credential reference")
    else:
        add("explanations", "PASS", settings.llm_provider)

    try:
        services = build_services(settings)
    except PolicyError as exc:
        if exc.code != "POLICY_MODE_MISMATCH":
            raise
        # Keep diagnostics for other live checks when only fixture policies exist.
        services = None
        add("policy", "FAIL", exc.code)
    else:
        policies = services.policies
        planning = policies.planning
        if not command_budget_allowed(settings.worker_budget_seconds, planning):
            raise SettingsError("OUT_OF_RANGE", "FOCUS_WORKER_BUDGET_SECONDS")
        add(
            "policy",
            "PASS",
            f"{planning.policy_key} {planning.semantic_sha[:12]}",
            policy_id=planning.policy_id,
            live_decisions_pending=[gap.code for gap in policies.live_gaps()],
        )

    if live:
        add(
            "storage",
            "PASS" if settings.sql_configured else "FAIL",
            "SQL configured" if settings.sql_configured else "Missing SQL configuration",
        )
    else:
        writable = _writable(settings.runtime_dir)
        add(
            "storage",
            "PASS" if writable else "FAIL",
            "Writable fixture location" if writable else "Fixture location unavailable",
        )
    if role == "web":
        matched, detail = False, "Cannot build with incompatible policies"
        if services is not None:
            try:
                matched, detail = _check_routes(services)
            except (
                AssertionError,
                ImportError,
                LookupError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ):
                detail = "Application could not be constructed"
        add("app", "PASS" if matched else "FAIL", detail)
    probed = None
    if probe_sql:
        probed = _probe_pipeline_role(settings, role)
        add(
            "sql_probe",
            "PASS" if probed else "FAIL",
            "Disposable role membership and step claim permission checked"
            if probed
            else "SQL verification unavailable"
            if probed is None
            else "SQL pipeline role mismatch",
        )

    status, code = "ok", None
    if unapproved:
        status, code = "error", "BCAI_NOT_APPROVED"
    elif services is None:
        status, code = "invalid", "POLICY_MODE_MISMATCH"
    elif not supported:
        status, code = "error", "INTERPRETER_UNSUPPORTED"
    elif mismatch or probed is False:
        status, code = "error", "ROLE_MISMATCH"
    elif probe_sql and probed is None:
        status, code = "unavailable", "SQL_PROBE_UNAVAILABLE"
    elif any(row["status"] == "FAIL" for row in checks):
        status, code = "error", "PREFLIGHT_FAILED"
    return PreflightResult(
        status, role, settings.mode, settings.platform, settings.sql_driver, tuple(checks), code
    )
