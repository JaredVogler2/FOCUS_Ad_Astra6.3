"""Immutable deployment settings. This is the only application module that reads the environment."""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import InitVar, dataclass, field, fields
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from focus.codec import strict_loads

Platform = Literal["local", "posit_connect", "tanzu"]
ROLES = (
    "web",
    "source",
    "app",
    "stager",
    "signer",
    "evaluator",
    "gridiron",
    "retention",
    "dispatcher",
    "rates",
    "installer",
)
SUPPORT_GRANTS = frozenset({"IE", "ME", "QA", "fulfillment", "supply_chain"})
GRANTS = frozenset(
    {
        "reader",
        "team_lead",
        "mechanic",
        *SUPPORT_GRANTS,
        "excusal_decider",
        "scenario_planner",
        "manager",
        "source_worker",
        "signer",
        "installer",
    }
)
OBSOLETE_SETTINGS = frozenset({"FOCUS_DISPLAY_CACHE_MB", "FOCUS_TWIN_FULL_LOAD", "FOCUS_AUTO_SIGN"})
PLATFORM_KEYS = frozenset(
    {
        "PORT",
        "VCAP_APPLICATION",
        "VCAP_SERVICES",
        "RSTUDIO_PRODUCT",
        "CONNECT_CONTENT_GUID",
        "CONNECT_SERVER",
        "CI_PIPELINE_ID",
        "CI_COMMIT_SHA",
        "CI_COMMIT_REF_PROTECTED",
        "GITHUB_SHA",
        "GITHUB_REF_PROTECTED",
    }
)


class SettingsError(ValueError):
    """Safe to report. Never attach the input value to the error."""

    def __init__(self, code: str, name: str):
        self.code = code
        self.name = name
        super().__init__(f"{code} ({name})")


@dataclass(frozen=True, repr=False, eq=False)
class Secret(str):
    """The string payload is always masked, including for stdlib JSON and logging.

    Keep the actual value out of dataclass fields so dataclasses.asdict cannot expose it.
    """

    __slots__ = ("_value",)
    _value: InitVar[str]

    def __new__(cls, _value: str) -> Self:
        obj = str.__new__(cls, "***")
        object.__setattr__(obj, "_value", _value)
        return obj

    def __repr__(self) -> str:
        return "***"

    def __reduce_ex__(self, protocol: int):
        raise TypeError("Secrets cannot be pickled")

    def reveal(self) -> str:
        return self._value


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class Settings:
    mode: str
    env: str | None
    role: str
    app_root: Path
    bind: str
    port: int
    log_level: str
    log_format: str
    policy_id: str
    grading_policy_id: str
    gridiron_policy_id: str
    scenario_id: str
    runtime_dir: Path
    scope_key: str
    site: str
    program: str
    sql_driver: str
    sql_odbc_driver: str
    sql_host: str | None
    sql_port: int
    sql_database: str
    sql_auth: str
    sql_user: str | None
    sql_password: Secret | None
    sql_encrypt: bool
    sql_trust_server_certificate: bool
    sql_login_timeout_seconds: int
    sql_read_timeout_seconds: int
    sql_placement: str
    source_timezone_map_json: Mapping[str, str]
    # None delegates to the active planning policy for the requested purpose.
    worker_budget_seconds: int | None
    inprocess_worker: bool
    solver_enabled: bool
    native_core: bool
    llm_provider: str
    bcai_endpoint: str | None
    bcai_credential_ref: Secret | None
    session_secret: Secret
    sign_key_id: str | None
    sign_key_ref: Secret | None
    gridiron_identity_key_ref: Secret | None
    identity_provider: str
    trusted_user_header: str
    trusted_groups_header: str | None
    trusted_proxy_secret_ref: Secret | None
    grants_json: Mapping[str, Any]
    secure_cookies: bool
    proxy_fix: int
    max_content_length: int
    sql_service_name: str
    secrets_service_name: str
    mcp_enabled: bool
    gridiron_enabled: bool
    live_verify: str
    auto_accept: bool
    auto_plan_churn: bool
    pipeline_key: str | None
    pipeline_part: str
    stage_command: str | None
    stage_receipt: Path
    sim_db: Path
    lab_private_dir: Path | None

    # Derived state. These fields cannot be set directly from the environment.
    platform: Platform
    session_secret_ephemeral: bool
    trusted_proxy_secret: Secret | None
    signing_secret: Secret | None
    bcai_credential: Secret | None
    ignored_keys: tuple[str, ...]
    obsolete_keys: tuple[str, ...]
    ci_code_ref: str | None
    ci_ref_protected: bool
    role_configured: bool = field(default=True, compare=False)

    def __post_init__(self):
        # Fixture orchestrators derive per-worker settings with dataclasses.replace.
        # Never carry signer material into a worker that did not request it.
        if self.role != "signer" and self.signing_secret is not None:
            object.__setattr__(self, "signing_secret", None)
        if self.role != "app" or self.mode != "fixture" or self.llm_provider != "bcai":
            object.__setattr__(self, "bcai_credential", None)

    @property
    def ignored(self) -> tuple[str, ...]:
        return self.ignored_keys

    @property
    def sql_configured(self) -> bool:
        return bool(self.sql_host and (self.sql_auth != "sql" or (self.sql_user and self.sql_password)))

    def __repr__(self) -> str:
        return f"Settings({public_view(self)!r})"


_DERIVED = {
    "platform",
    "session_secret_ephemeral",
    "trusted_proxy_secret",
    "signing_secret",
    "bcai_credential",
    "ignored_keys",
    "obsolete_keys",
    "ci_code_ref",
    "ci_ref_protected",
    "role_configured",
}
ALLOWED_SETTINGS = frozenset(
    f"FOCUS_{field.name.upper()}" for field in fields(Settings) if field.name not in _DERIVED
)


def public_view(settings: Settings) -> dict[str, Any]:
    """Explicit projection. New settings stay private until deliberately added here."""
    return {
        "mode": settings.mode,
        "role": settings.role,
        "platform": settings.platform,
        "bind": settings.bind,
        "port": settings.port,
        "policy_id": settings.policy_id,
        "scope_key": settings.scope_key,
        "sql_configured": settings.sql_configured,
        "sql_driver": settings.sql_driver,
        "sql_placement": settings.sql_placement,
        "identity_provider": settings.identity_provider,
        "secure_cookies": settings.secure_cookies,
        "inprocess_worker": settings.inprocess_worker,
        "mcp_enabled": settings.mcp_enabled,
        "gridiron_enabled": settings.gridiron_enabled,
        "solver_enabled": settings.solver_enabled,
        "native_core": settings.native_core,
        "session_secret": "ephemeral" if settings.session_secret_ephemeral else "configured",
        "sign_key": "configured" if settings.sign_key_ref else "absent",
        "ignored_keys": list(settings.ignored_keys),
        "obsolete_keys": list(settings.obsolete_keys),
    }


def detect_platform(environ: Mapping[str, str]) -> Platform:
    if environ.get("VCAP_APPLICATION"):
        return "tanzu"
    if environ.get("RSTUDIO_PRODUCT") == "CONNECT" or environ.get("CONNECT_CONTENT_GUID"):
        return "posit_connect"
    return "local"


def _ci_provenance(environ: Mapping[str, str]) -> tuple[str | None, bool]:
    """Trust only paired commit and protection facts from a single CI environment.

    CI administrators must protect runner configuration and the provider variables.
    A branch name, verification mode or caller-provided FOCUS setting is insufficient.
    """
    pairs = [
        (environ.get(sha), environ.get(protected))
        for sha, protected in (
            ("CI_COMMIT_SHA", "CI_COMMIT_REF_PROTECTED"),
            ("GITHUB_SHA", "GITHUB_REF_PROTECTED"),
        )
        if sha in environ or protected in environ
    ]
    if len(pairs) != 1:
        return None, False
    commit, flag = pairs[0]
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", commit):
        return None, False
    if not commit.strip("0"):
        return None, False
    return commit, flag == "true"


def _object(value: str, name: str) -> dict[str, Any]:
    try:
        result = strict_loads(value)
    except (ValueError, RecursionError):
        raise SettingsError("BAD_JSON", name) from None
    if not isinstance(result, dict):
        raise SettingsError("BAD_JSON", name)
    return result


def _zones(raw: str, *, defer_zone_check: bool = False) -> Mapping[str, str]:
    name = "FOCUS_SOURCE_TIMEZONE_MAP_JSON"
    zones = _object(raw, name)
    for dataset, zone in zones.items():
        if not dataset.strip() or not isinstance(zone, str):
            raise SettingsError("BAD_CHOICE", name)
        if defer_zone_check:
            continue
        try:
            ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError, OSError):
            raise SettingsError("BAD_CHOICE", name) from None
    return MappingProxyType(zones)


def _grants(raw: str) -> Mapping[str, Any]:
    name = "FOCUS_GRANTS_JSON"
    data = _object(raw, name)
    error = SettingsError("BAD_GRANTS", name)

    def valid_list(items: Any) -> bool:
        return isinstance(items, list) and all(isinstance(x, str) and x.strip() for x in items)

    def grant_list(items: Any) -> tuple[str, ...]:
        if not valid_list(items) or not GRANTS.issuperset(items):
            raise error
        return tuple(items)

    if data.keys() - {"subjects", "groups", "default", "scopes"}:
        raise error
    result: dict[str, Any] = {"default": grant_list(data.get("default", []))}
    for section in ("subjects", "groups", "scopes"):
        entries = data.get(section, {})
        if not isinstance(entries, dict) or not all(key.strip() for key in entries):
            raise error
        if section != "scopes":
            result[section] = MappingProxyType(
                {key: grant_list(value) for key, value in entries.items()}
            )
            continue
        scopes = {}
        for key, scope in entries.items():
            if not isinstance(scope, dict) or scope.keys() - {"teams", "person"}:
                raise error
            if "teams" in scope and scope["teams"] != "*":
                if not valid_list(scope["teams"]):
                    raise error
                scope["teams"] = tuple(scope["teams"])
            if "person" in scope and (
                not isinstance(scope["person"], str) or not scope["person"].strip()
            ):
                raise error
            scopes[key] = MappingProxyType(scope)
        result[section] = MappingProxyType(scopes)
    return MappingProxyType(result)


def _services(raw: str) -> dict[str, dict[str, Any]]:
    """Index Cloud Foundry bindings by instance name, never by service label or position."""
    result = {}
    for instances in _object(raw, "VCAP_SERVICES").values():
        if not isinstance(instances, list):
            raise SettingsError("BAD_JSON", "VCAP_SERVICES")
        for instance in instances:
            if not isinstance(instance, dict) or not isinstance(instance.get("name"), str):
                raise SettingsError("BAD_JSON", "VCAP_SERVICES")
            name = instance["name"]
            credentials = instance.get("credentials", {})
            if name in result or not isinstance(credentials, dict):
                raise SettingsError("BAD_JSON", "VCAP_SERVICES")
            result[name] = credentials
    return result


def _apply_tanzu(raw: dict[str, str], services: dict[str, dict[str, Any]], port: str | None) -> None:
    """Explicit FOCUS_* values take precedence over platform defaults."""
    sql = services.get(raw.get("SQL_SERVICE_NAME", "focus-sql"), {})
    private = services.get(raw.get("SECRETS_SERVICE_NAME", "focus-secrets"), {})
    defaults = {
        "PORT": port,
        "SQL_HOST": sql.get("host"),
        "SQL_PORT": sql.get("port"),
        "SQL_DATABASE": sql.get("database"),
        "SQL_USER": sql.get("username", sql.get("user")),
        "SQL_PASSWORD": sql.get("password"),
        "SESSION_SECRET": private.get("session_secret"),
    }
    for key, value in defaults.items():
        if key in raw or value is None:
            continue
        if key == "SQL_PORT" and type(value) is int:
            value = str(value)
        if not isinstance(value, str):
            raise SettingsError("BAD_JSON", "VCAP_SERVICES")
        raw[key] = value


def _referenced_secret(
    ref: Secret | None, environ: Mapping[str, str], services: dict[str, dict[str, Any]]
) -> Secret | None:
    if ref is None:
        return None
    scheme, path = ref.reveal().split(":", 1)
    if scheme == "env":
        # A reference must never expand the allowlist or read an ignored setting.
        value = None if path.startswith("FOCUS_") else environ.get(path)
    else:
        service, field = path.split("/")
        value = services.get(service, {}).get(field)
    return Secret(value) if isinstance(value, str) and value.strip() else None


@cache
def _ephemeral_secret() -> Secret:
    return Secret(secrets.token_hex(32))


def benchmark_hash_seed() -> str | None:
    """Declared Python startup seed for offline replay provenance only."""
    seed = os.environ.get("PYTHONHASHSEED")
    if seed in (None, "", "random"):
        return seed
    numeric = seed.lstrip("0") or "0"
    if not re.fullmatch(r"[0-9]+", seed) or len(numeric) > 10 or int(numeric) > 2**32 - 1:
        raise ValueError("INVALID_BENCHMARK_HASH_SEED")
    return seed


def disposable_benchmark_environment() -> dict[str, str]:
    """Forward only harness settings to the isolated installer, never live settings."""
    names = (
        "SQLCMD",
        "FOCUS_CONTRACT_SQL",
        "FOCUS_VERIFY_PASSWORD",
        "FOCUS_VERIFY_DB",
        "FOCUS_VERIFY_PORT",
    )
    return {name: os.environ[name] for name in names if name in os.environ}


def load_settings(
    environ: Mapping[str, str] | None = None, *, defer_zone_check: bool = False
) -> Settings:
    """Parse a single snapshot. Passing an empty mapping fully isolates fixture tests."""
    source = os.environ if environ is None else environ
    platform = detect_platform(source)
    names = {key for key in source if key.startswith("FOCUS_")}
    raw = {key[6:]: source[key] for key in names & ALLOWED_SETTINGS}
    services = {}
    if platform == "tanzu":
        services = _services(source.get("VCAP_SERVICES", "{}"))
        _apply_tanzu(raw, services, source.get("PORT"))
    for name, value in raw.items():
        if not isinstance(value, str) or re.search(r"[\x00\ud800-\udfff]", value):
            raise SettingsError("BAD_CHOICE", f"FOCUS_{name}")

    def choice(name: str, default: str, allowed: tuple[str, ...]) -> str:
        value = raw.get(name, default)
        if value not in allowed:
            raise SettingsError("BAD_CHOICE", f"FOCUS_{name}")
        return value

    def flag(name: str, default: bool = False) -> bool:
        if name not in raw:
            return default
        value = raw[name].lower()
        if value not in ("true", "false", "1", "0"):
            raise SettingsError("BAD_CHOICE", f"FOCUS_{name}")
        return value in ("true", "1")

    def integer(name: str, default: int, minimum: int, maximum: int | None = None) -> int:
        if name not in raw:
            return default
        text = raw[name]
        if not re.fullmatch(r"-?[0-9]+", text):
            raise SettingsError("BAD_INTEGER", f"FOCUS_{name}")
        try:
            value = int(text)
        except ValueError:
            raise SettingsError("BAD_INTEGER", f"FOCUS_{name}") from None
        if value < minimum or (maximum is not None and value > maximum):
            raise SettingsError("OUT_OF_RANGE", f"FOCUS_{name}")
        return value

    def reference(name: str) -> Secret | None:
        value = raw.get(name)
        if value is None:
            return None
        if not re.fullmatch(r"env:[a-zA-Z_][a-zA-Z0-9_]*|vcap:[\w.-]+/[\w.-]+", value):
            raise SettingsError("BAD_REFERENCE", f"FOCUS_{name}")
        return Secret(value)

    def identifier(name: str, default: str) -> str:
        value = raw.get(name, default)
        if not re.fullmatch("[A-Za-z0-9_-]+", value):
            raise SettingsError("BAD_CHOICE", f"FOCUS_{name}")
        return value

    def bundle(name: str, default: str) -> str:
        key = identifier(name, default)
        try:
            if (root / "fixtures" / "policies" / f"{key}.json").is_file():
                return key
        except OSError:
            pass
        raise SettingsError("BAD_REFERENCE", f"FOCUS_{name}")

    root = Path(raw["APP_ROOT"]) if "APP_ROOT" in raw else Path(__file__).parent.parent
    try:
        if not raw.get("APP_ROOT", ".").strip() or not root.is_dir():
            raise NotADirectoryError
        root = root.resolve(strict=True)
    except (OSError, RuntimeError):
        raise SettingsError("APP_ROOT_MISSING", "FOCUS_APP_ROOT") from None
    mode = choice("MODE", "fixture", ("fixture", "live"))
    fixture = mode == "fixture"
    local = platform == "local"
    identity_default = {
        "tanzu": "trusted_header",
        "posit_connect": "posit_connect",
        "local": "fixture" if fixture else "none",
    }
    provider = choice(
        "IDENTITY_PROVIDER",
        identity_default[platform],
        ("fixture", "none", "posit_connect", "trusted_header"),
    )
    if provider == "fixture" and not fixture:
        raise SettingsError("FIXTURE_IDENTITY_IN_LIVE", "FOCUS_IDENTITY_PROVIDER")
    if provider == "posit_connect" and platform != "posit_connect":
        raise SettingsError("IDENTITY_PROVIDER_PLATFORM_MISMATCH", "FOCUS_IDENTITY_PROVIDER")
    user_header = raw.get("TRUSTED_USER_HEADER", "X-Forwarded-User")
    groups_header = raw.get("TRUSTED_GROUPS_HEADER")
    for name, header in (
        ("TRUSTED_USER_HEADER", user_header),
        ("TRUSTED_GROUPS_HEADER", groups_header),
    ):
        if header is not None and not re.fullmatch("[A-Za-z0-9-]+", header):
            raise SettingsError("TRUSTED_HEADER_MISSING", f"FOCUS_{name}")
    proxy_ref = reference("TRUSTED_PROXY_SECRET_REF")
    proxy_secret = None
    if provider == "trusted_header" and proxy_ref is not None:
        proxy_secret = _referenced_secret(proxy_ref, source, services)
        if proxy_secret is None:
            raise SettingsError("BAD_REFERENCE", "FOCUS_TRUSTED_PROXY_SECRET_REF")
    llm = choice("LLM_PROVIDER", "none", ("none", "mock", "recorded", "bcai"))
    if not fixture and llm in ("mock", "recorded"):
        raise SettingsError("BAD_CHOICE", "FOCUS_LLM_PROVIDER")
    endpoint = raw.get("BCAI_ENDPOINT")
    if endpoint is not None:
        try:
            url = urlsplit(endpoint)
            if (
                url.scheme != "https"
                or not url.hostname
                or url.username is not None
                or url.port == 0
                or url.fragment
                or url.query
                or "\\" in endpoint
                or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in endpoint)
            ):
                raise ValueError
        except ValueError:
            raise SettingsError("BCAI_ENDPOINT_NOT_TLS", "FOCUS_BCAI_ENDPOINT") from None

    session = raw.get("SESSION_SECRET")
    if session is not None and (not session.strip() or len(session.encode("utf-8")) < 32):
        raise SettingsError("OUT_OF_RANGE", "FOCUS_SESSION_SECRET")
    encrypt = flag("SQL_ENCRYPT", True)
    if not fixture and not encrypt:
        raise SettingsError("BAD_CHOICE", "FOCUS_SQL_ENCRYPT")
    trust_cert = flag("SQL_TRUST_SERVER_CERTIFICATE")
    if trust_cert and not fixture:
        raise SettingsError("BAD_CHOICE", "FOCUS_SQL_TRUST_SERVER_CERTIFICATE")
    role = choice("ROLE", "web", ROLES)
    bcai_ref = reference("BCAI_CREDENTIAL_REF")
    # Only a fixture app worker can exercise the loopback TLS adapter under OD-18.
    bcai_credential = (
        _referenced_secret(bcai_ref, source, services)
        if role == "app" and fixture and llm == "bcai"
        else None
    )
    signing_ref = reference("SIGN_KEY_REF")
    # Only a signer may resolve this reference. Missing material fails at key
    # use, leaving the configuration-only preflight independent of custody.
    signing_secret = _referenced_secret(signing_ref, source, services) if role == "signer" else None
    auto_accept = flag("AUTO_ACCEPT")
    auto_plan_churn = flag("AUTO_PLAN_CHURN")
    if auto_accept and role != "signer":
        raise SettingsError("BAD_CHOICE", "FOCUS_AUTO_ACCEPT")
    if auto_plan_churn and role != "evaluator":
        raise SettingsError("BAD_CHOICE", "FOCUS_AUTO_PLAN_CHURN")
    for name in ("BIND", "SQL_DATABASE", "SCOPE_KEY", "SITE", "PROGRAM", "RUNTIME_DIR", "SIM_DB"):
        if name in raw and not raw[name].strip():
            raise SettingsError("BAD_CHOICE", f"FOCUS_{name}")
    pipeline_id = source.get("CI_PIPELINE_ID")
    code_ref, protected = _ci_provenance(source)
    return Settings(
        platform=platform,
        ci_code_ref=code_ref,
        ci_ref_protected=protected,
        ignored_keys=tuple(sorted(names - ALLOWED_SETTINGS - OBSOLETE_SETTINGS)),
        obsolete_keys=tuple(sorted(names & OBSOLETE_SETTINGS)),
        mode=mode,
        env=choice("ENV", "", ("test", "ci")) if "ENV" in raw else None,
        role=role,
        role_configured="ROLE" in raw,
        app_root=root,
        bind=raw.get("BIND", "0.0.0.0" if platform == "tanzu" else "127.0.0.1"),
        port=integer("PORT", 5055, 1, 65535),
        log_level=choice("LOG_LEVEL", "INFO", ("DEBUG", "INFO", "WARNING", "ERROR")),
        log_format=choice("LOG_FORMAT", "json", ("json",)),
        policy_id=bundle("POLICY_ID", "rebuild-v1"),
        grading_policy_id=bundle("GRADING_POLICY_ID", "grading-demo-v2"),
        gridiron_policy_id=bundle("GRIDIRON_POLICY_ID", "gridiron-v1"),
        scenario_id=identifier("SCENARIO_ID", "manufacturing_demo"),
        runtime_dir=Path(raw.get("RUNTIME_DIR", root / "fixtures/runtime")),
        scope_key=raw.get("SCOPE_KEY", "SITE=DEMO;PROGRAM=787"),
        site=raw.get("SITE", "DEMO"),
        program=raw.get("PROGRAM", "787"),
        sql_driver=choice("SQL_DRIVER", "pymssql", ("pymssql", "pyodbc")),
        sql_odbc_driver=raw.get("SQL_ODBC_DRIVER", "ODBC Driver 18 for SQL Server"),
        sql_host=raw.get("SQL_HOST"),
        sql_port=integer("SQL_PORT", 1433, 1, 65535),
        sql_database=raw.get("SQL_DATABASE", "SHARED"),
        sql_auth=choice("SQL_AUTH", "sql", ("sql", "integrated", "entra")),
        sql_user=raw.get("SQL_USER"),
        sql_password=Secret(raw["SQL_PASSWORD"]) if raw.get("SQL_PASSWORD") else None,
        sql_encrypt=encrypt,
        sql_trust_server_certificate=trust_cert,
        sql_login_timeout_seconds=integer("SQL_LOGIN_TIMEOUT_SECONDS", 15, 1, 600),
        sql_read_timeout_seconds=integer("SQL_READ_TIMEOUT_SECONDS", 60, 1, 3600),
        sql_placement=choice("SQL_PLACEMENT", "schemas", ("schemas", "webapp_prefix")),
        source_timezone_map_json=_zones(
            raw.get("SOURCE_TIMEZONE_MAP_JSON", "{}" if fixture else '{"*":"UTC"}'),
            defer_zone_check=defer_zone_check,
        ),
        worker_budget_seconds=integer("WORKER_BUDGET_SECONDS", 0, 1)
        if "WORKER_BUDGET_SECONDS" in raw
        else None,
        inprocess_worker=flag("INPROCESS_WORKER", fixture),
        solver_enabled=flag("SOLVER_ENABLED"),
        native_core=flag("NATIVE_CORE"),
        llm_provider=llm,
        bcai_endpoint=endpoint,
        bcai_credential_ref=bcai_ref,
        bcai_credential=bcai_credential,
        session_secret=Secret(session) if session is not None else _ephemeral_secret(),
        session_secret_ephemeral=session is None,
        sign_key_id=raw.get("SIGN_KEY_ID"),
        sign_key_ref=signing_ref,
        signing_secret=signing_secret,
        gridiron_identity_key_ref=reference("GRIDIRON_IDENTITY_KEY_REF"),
        identity_provider=provider,
        trusted_user_header=user_header,
        trusted_groups_header=groups_header,
        trusted_proxy_secret_ref=proxy_ref,
        trusted_proxy_secret=proxy_secret,
        grants_json=_grants(raw.get("GRANTS_JSON", "{}")),
        secure_cookies=flag("SECURE_COOKIES", not local),
        proxy_fix=integer("PROXY_FIX", int(not local), 0, 5),
        max_content_length=integer("MAX_CONTENT_LENGTH", 1048576, 1024, 16777216),
        sql_service_name=raw.get("SQL_SERVICE_NAME", "focus-sql"),
        secrets_service_name=raw.get("SECRETS_SERVICE_NAME", "focus-secrets"),
        mcp_enabled=flag("MCP_ENABLED"),
        gridiron_enabled=flag("GRIDIRON_ENABLED", True),
        live_verify=choice("LIVE_VERIFY", "merged", ("merged", "full")),
        auto_accept=auto_accept,
        auto_plan_churn=auto_plan_churn,
        pipeline_key=raw.get("PIPELINE_KEY", f"ci-{pipeline_id}" if pipeline_id else None),
        pipeline_part=choice("PIPELINE_PART", "plan", ("plan", "evaluate")),
        stage_command=raw.get("STAGE_COMMAND"),
        stage_receipt=Path(raw.get("STAGE_RECEIPT", "ci-receipts/stage.json")),
        sim_db=Path(raw.get("SIM_DB", root / "runtime/sim/fleet.db")),
        lab_private_dir=Path(raw["LAB_PRIVATE_DIR"]) if raw.get("LAB_PRIVATE_DIR") else None,
    )
