"""Deployment settings, including the stage 01 and 03 configuration rulings."""

import ast
import json
import logging
import re
import shlex
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path

import pytest

from focus.codec import canonical_bytes
from focus.config import (
    ALLOWED_SETTINGS,
    OBSOLETE_SETTINGS,
    ROLES,
    Secret,
    SettingsError,
    detect_platform,
    load_settings,
    public_view,
)
from focus.policy import load_policy_set

ROOT = Path(__file__).resolve().parents[2]


def test_only_allowlisted_names_read():
    class Guarded(dict):
        def __getitem__(self, key):
            assert key in ALLOWED_SETTINGS
            return super().__getitem__(key)

    settings = load_settings(Guarded(FOCUS_UNKNOWN="1", FOCUS_PORT="9148", UNRELATED="value"))
    assert settings.port == 9148
    assert settings.ignored == ("FOCUS_UNKNOWN",)


def test_settings_allowlist_is_the_only_env_reader():
    offenders = []
    paths = [ROOT / "app.py", *(ROOT / "focus").rglob("*.py")]
    for path in paths:
        if path == ROOT / "focus/config.py":
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Attribute)
                and node.attr in {"environ", "getenv", "environb", "getenvb"}
                or isinstance(node, ast.ImportFrom)
                and node.module == "os"
                and any(a.name in {"environ", "getenv", "environb", "getenvb", "*"} for a in node.names)
                or isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name)
                and node.value.id == "environ"
            ):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders


def test_allowlist_matches_registry_and_approved_additions():
    page = (ROOT / "docs/reference/03_POLICY_REGISTRY.md").read_text(encoding="utf-8")
    table = page.split("## 7. Deployment settings")[1].split("Removed from the first build")[0]
    registry = set(re.findall(r"FOCUS_[A-Z_]+", table))
    assert ALLOWED_SETTINGS == registry | {
        "FOCUS_SQL_PORT",
        "FOCUS_SQL_ODBC_DRIVER",
        "FOCUS_TRUSTED_PROXY_SECRET_REF",
        "FOCUS_GRIDIRON_ENABLED",  # P01-13
        "FOCUS_ENV",  # P05-10
        "FOCUS_LAB_PRIVATE_DIR",  # R16-06
        "FOCUS_AUTO_PLAN_CHURN",  # X-DEC-05
    }
    assert not ALLOWED_SETTINGS & OBSOLETE_SETTINGS


def test_example_is_a_complete_secret_free_fixture():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    names = re.findall(r"^(?:# )?(FOCUS_[A-Z_]+)=", example, flags=re.MULTILINE)
    assert sorted(names) == sorted(ALLOWED_SETTINGS)
    active = dict(item.split("=", 1) for item in shlex.split(example, comments=True))
    settings = load_settings(active)
    assert settings == load_settings({})
    for name in names:
        if name.endswith(("_REF", "_SECRET", "_PASSWORD")):
            assert f"# {name}=\n" in example
            assert name not in active


def test_unknown_and_obsolete_settings_reported():
    settings = load_settings(
        {
            "FOCUS_TWIN_FULL_LOAD": "true",
            "FOCUS_FOO": "1",
            "FOCUS_DISPLAY_CACHE_MB": "42",
            "FOCUS_AUTO_SIGN": "true",
            "FOCUS_WORKER_MAX_BUDGET_SECONDS": "1",
        }
    )
    assert settings.ignored_keys == ("FOCUS_FOO", "FOCUS_WORKER_MAX_BUDGET_SECONDS")
    assert settings.obsolete_keys == (
        "FOCUS_AUTO_SIGN",
        "FOCUS_DISPLAY_CACHE_MB",
        "FOCUS_TWIN_FULL_LOAD",
    )
    assert not settings.auto_accept
    assert settings.worker_budget_seconds is None


def test_fixture_defaults_and_environment_isolation(monkeypatch):
    monkeypatch.setenv("FOCUS_ROLE", "source")
    assert load_settings().role == "source"
    cfg = load_settings({})
    assert (cfg.mode, cfg.role, cfg.platform, cfg.identity_provider) == (
        "fixture",
        "web",
        "local",
        "fixture",
    )
    assert cfg.app_root == ROOT
    assert cfg.runtime_dir == ROOT / "fixtures/runtime"
    assert cfg.sim_db == ROOT / "runtime/sim/fleet.db"
    assert cfg.scope_key == "SITE=DEMO;PROGRAM=787"
    assert (cfg.bind, cfg.port, cfg.proxy_fix, cfg.secure_cookies) == ("127.0.0.1", 5055, 0, False)
    assert (cfg.pipeline_key, cfg.pipeline_part) == (None, "plan")
    assert not cfg.sql_configured and cfg.sql_driver == "pymssql" and cfg.sql_encrypt
    assert cfg.session_secret_ephemeral and len(cfg.session_secret.reveal().encode()) >= 32
    assert public_view(cfg)["session_secret"] == "ephemeral"
    assert public_view(cfg)["sign_key"] == "absent"
    assert cfg.inprocess_worker and not cfg.source_timezone_map_json
    assert not cfg.auto_accept and not cfg.auto_plan_churn
    assert not cfg.solver_enabled and not cfg.native_core


def test_roles_and_platform_choices():
    assert set(ROLES) == {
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
    }
    for role in ROLES:
        assert load_settings({"FOCUS_ROLE": role}).role == role
    cfg = load_settings(
        {
            "FOCUS_MODE": "live",
            "FOCUS_WORKER_BUDGET_SECONDS": "601",
            "CI_PIPELINE_ID": "1234",
            "FOCUS_SQL_AUTH": "entra",
            "FOCUS_SQL_DRIVER": "pyodbc",
            "FOCUS_PIPELINE_PART": "evaluate",
        }
    )
    assert cfg.identity_provider == "none"
    assert cfg.worker_budget_seconds == 601
    assert (cfg.pipeline_key, cfg.pipeline_part) == ("ci-1234", "evaluate")
    assert cfg.source_timezone_map_json == {"*": "UTC"}
    assert not cfg.inprocess_worker
    assert cfg.sql_driver == "pyodbc" and cfg.sql_auth == "entra"


def test_automation_switches_are_restricted_to_their_worker():
    assert load_settings({"FOCUS_ROLE": "signer", "FOCUS_AUTO_ACCEPT": "true"}).auto_accept
    assert load_settings({"FOCUS_ROLE": "evaluator", "FOCUS_AUTO_PLAN_CHURN": "true"}).auto_plan_churn
    for name in ("FOCUS_AUTO_ACCEPT", "FOCUS_AUTO_PLAN_CHURN"):
        with pytest.raises(SettingsError, match=name):
            load_settings({name: "true"})


def test_deployment_settings_do_not_change_policy_hashes():
    baseline = load_policy_set(load_settings({}))
    alternate = load_policy_set(
        load_settings(
            {
                "FOCUS_ROLE": "app",
                "FOCUS_SQL_DRIVER": "pyodbc",
                "FOCUS_WORKER_BUDGET_SECONDS": "71",
                "FOCUS_GRIDIRON_ENABLED": "false",
                "FOCUS_SOLVER_ENABLED": "true",
            }
        )
    )
    for key in ("planning", "grading", "gridiron"):
        original = getattr(baseline, key)
        changed = getattr(alternate, key)
        assert original.semantic_sha == changed.semantic_sha
        assert original.content_sha == changed.content_sha


def test_secrets_never_rendered(caplog):
    inputs = {
        "FOCUS_SQL_PASSWORD": "private-db",
        "FOCUS_SESSION_SECRET": "private-session-" * 3,
        "FOCUS_SIGN_KEY_REF": "env:PRIVATE_SIGN",
        "FOCUS_BCAI_CREDENTIAL_REF": "env:PRIVATE_CREDENTIAL",
        "FOCUS_GRIDIRON_IDENTITY_KEY_REF": "vcap:private-league/key",
        "FOCUS_TRUSTED_PROXY_SECRET_REF": "env:PRIVATE_PROXY",
    }
    private = {
        "FOCUS_SQL_USER": "private-user",
        "FOCUS_SQL_HOST": "private-host",
        "FOCUS_STAGE_COMMAND": "private-command",
        "FOCUS_GRANTS_JSON": '{"subjects":{"private-person":["reader"]}}',
        "FOCUS_UNKNOWN": "private-ignored",
        "PRIVATE_PROXY": "private-proxy-value",
    }
    cfg = load_settings({**inputs, **private, "FOCUS_IDENTITY_PROVIDER": "trusted_header"})
    view = public_view(cfg)
    assert view["session_secret"] == view["sign_key"] == "configured"
    assert view["sql_configured"]
    assert cfg.trusted_proxy_secret.reveal() == private["PRIVATE_PROXY"]
    logger = logging.getLogger(__name__)
    logger.warning("configuration %r %s", cfg, cfg.trusted_proxy_secret)
    for key, value in inputs.items():
        wrapped = getattr(cfg, key.removeprefix("FOCUS_").lower())
        assert isinstance(wrapped, Secret) and wrapped.reveal() == value
        assert str(wrapped) == repr(wrapped) == "***"
        assert json.dumps(wrapped) == '"***"'
        assert canonical_bytes(wrapped) == b'"***"'
        assert not asdict(wrapped)
        logger.warning("sensitive %s %r", wrapped, wrapped)
    for text in (caplog.text, repr(cfg), str(cfg), str(view), json.dumps(view)):
        assert "private" not in text.casefold()


def test_settings_and_nested_values_are_immutable():
    cfg = load_settings(
        {
            "FOCUS_SOURCE_TIMEZONE_MAP_JSON": '{"test":"America/New_York"}',
            "FOCUS_GRANTS_JSON": json.dumps(
                {
                    "default": ["reader"],
                    "subjects": {"demo": ["mechanic"]},
                    "groups": {"staff": ["team_lead"]},
                    "scopes": {"demo": {"person": "DEMO-A1-01", "teams": ["A"]}},
                }
            ),
        }
    )
    assert cfg.grants_json["groups"]["staff"] == ("team_lead",)
    assert cfg.grants_json["scopes"]["demo"]["teams"] == ("A",)
    with pytest.raises(FrozenInstanceError):
        cfg.port = 5057
    with pytest.raises(FrozenInstanceError):
        cfg.session_secret._value = "replacement"
    with pytest.raises(TypeError):
        cfg.grants_json["scopes"]["demo"]["teams"] = "*"
    with pytest.raises(TypeError):
        cfg.source_timezone_map_json["test"] = "UTC"


def test_connect_identity_requires_connect_platform():
    with pytest.raises(SettingsError, match="IDENTITY_PROVIDER_PLATFORM_MISMATCH"):
        load_settings({"FOCUS_IDENTITY_PROVIDER": "posit_connect", "CONNECT_SERVER": "alone"})
    for env in ({"RSTUDIO_PRODUCT": "CONNECT"}, {"CONNECT_CONTENT_GUID": "guid"}):
        cfg = load_settings(env)
        assert cfg.platform == cfg.identity_provider == "posit_connect"
        assert cfg.secure_cookies and cfg.proxy_fix == 1


def test_tanzu_binding_selection_and_explicit_overrides():
    env = {
        "VCAP_APPLICATION": "{}",
        "PORT": "9090",
        "VCAP_SERVICES": json.dumps(
            {
                "user-provided": [
                    {
                        "name": "app-sql",
                        "credentials": {
                            "host": "sql.internal",
                            "port": 1422,
                            "database": "demo",
                            "username": "demo-user",
                            "password": "demo-password",
                        },
                    },
                    {
                        "name": "app-secrets",
                        "credentials": {"session_secret": "s" * 32, "proxy": "proxy-value"},
                    },
                ]
            }
        ),
        "FOCUS_SECRETS_SERVICE_NAME": "app-secrets",
        "FOCUS_SQL_SERVICE_NAME": "app-sql",
        "FOCUS_TRUSTED_PROXY_SECRET_REF": "vcap:app-secrets/proxy",
    }
    cfg = load_settings(env)
    assert detect_platform(env) == cfg.platform == "tanzu"
    assert (cfg.identity_provider, cfg.bind, cfg.port) == ("trusted_header", "0.0.0.0", 9090)
    assert cfg.secure_cookies and not cfg.session_secret_ephemeral
    assert cfg.session_secret.reveal() == "s" * 32
    assert cfg.trusted_proxy_secret.reveal() == "proxy-value"
    assert cfg.sql_configured and cfg.sql_password.reveal() == "demo-password"
    assert (cfg.sql_host, cfg.sql_port, cfg.sql_database) == ("sql.internal", 1422, "demo")
    other = load_settings({**env, "FOCUS_PORT": "7979", "FOCUS_SQL_HOST": "override.internal"})
    assert (other.port, other.sql_host) == (7979, "override.internal")


@pytest.mark.parametrize(
    ("name", "value", "code"),
    [
        ("FOCUS_MODE", "production", "BAD_CHOICE"),
        ("FOCUS_ROLE", "worker", "BAD_CHOICE"),
        ("FOCUS_SCENARIO_ID", "../escape", "BAD_CHOICE"),
        ("FOCUS_POLICY_ID", "../../rebuild-v1", "BAD_CHOICE"),
        ("FOCUS_POLICY_ID", "missing", "BAD_REFERENCE"),
        ("FOCUS_POLICY_ID", "x" * 500, "BAD_REFERENCE"),
        ("FOCUS_APP_ROOT", str(ROOT / "missing-root"), "APP_ROOT_MISSING"),
        ("FOCUS_APP_ROOT", "x" * 500, "APP_ROOT_MISSING"),
        ("FOCUS_PIPELINE_PART", "all", "BAD_CHOICE"),
        ("FOCUS_PORT", "9.5", "BAD_INTEGER"),
        ("FOCUS_PORT", "65536", "OUT_OF_RANGE"),
        ("FOCUS_WORKER_BUDGET_SECONDS", "0", "OUT_OF_RANGE"),
        ("FOCUS_WORKER_BUDGET_SECONDS", "0.5", "BAD_INTEGER"),
        ("FOCUS_SQL_PORT", "0", "OUT_OF_RANGE"),
        ("FOCUS_SQL_LOGIN_TIMEOUT_SECONDS", "601", "OUT_OF_RANGE"),
        ("FOCUS_SQL_READ_TIMEOUT_SECONDS", "3601", "OUT_OF_RANGE"),
        ("FOCUS_MAX_CONTENT_LENGTH", "1023", "OUT_OF_RANGE"),
        ("FOCUS_PROXY_FIX", "6", "OUT_OF_RANGE"),
        ("FOCUS_AUTO_ACCEPT", "sometimes", "BAD_CHOICE"),
        ("FOCUS_SESSION_SECRET", "short-private", "OUT_OF_RANGE"),
        ("FOCUS_SESSION_SECRET", " " * 32, "OUT_OF_RANGE"),
        ("FOCUS_SESSION_SECRET", "\udcff", "BAD_CHOICE"),
        ("FOCUS_BCAI_ENDPOINT", "http://example.invalid", "BCAI_ENDPOINT_NOT_TLS"),
        ("FOCUS_BCAI_ENDPOINT", "https://example.invalid:invalid", "BCAI_ENDPOINT_NOT_TLS"),
        ("FOCUS_BCAI_CREDENTIAL_REF", "secret-literal", "BAD_REFERENCE"),
        ("FOCUS_SIGN_KEY_REF", "env:", "BAD_REFERENCE"),
        ("FOCUS_GRIDIRON_IDENTITY_KEY_REF", "vcap:broken", "BAD_REFERENCE"),
        ("FOCUS_GRANTS_JSON", '{"subjects":{},"subjects":{}}', "BAD_JSON"),
        ("FOCUS_GRANTS_JSON", '{"default":[NaN]}', "BAD_JSON"),
        ("FOCUS_GRANTS_JSON", '["reader"]', "BAD_JSON"),
        ("FOCUS_GRANTS_JSON", '{"default":["admin"]}', "BAD_GRANTS"),
        ("FOCUS_GRANTS_JSON", '{"roles":[]}', "BAD_GRANTS"),
        ("FOCUS_GRANTS_JSON", '{"groups":{"team":"reader"}}', "BAD_GRANTS"),
        ("FOCUS_GRANTS_JSON", '{"scopes":{"user":{"teams":"abc"}}}', "BAD_GRANTS"),
        ("FOCUS_SOURCE_TIMEZONE_MAP_JSON", '{"*":"Invalid/Zone"}', "BAD_CHOICE"),
    ],
)
def test_settings_errors_report_name_without_value(name, value, code):
    with pytest.raises(SettingsError) as failure:
        load_settings({name: value})
    assert failure.value.name == name
    assert failure.value.code == code
    assert str(failure.value) == f"{code} ({name})"


@pytest.mark.parametrize(
    ("env", "code"),
    [
        ({"FOCUS_MODE": "live", "FOCUS_IDENTITY_PROVIDER": "fixture"}, "FIXTURE_IDENTITY_IN_LIVE"),
        ({"FOCUS_MODE": "live", "FOCUS_LLM_PROVIDER": "mock"}, "BAD_CHOICE"),
        ({"FOCUS_MODE": "live", "FOCUS_SQL_ENCRYPT": "false"}, "BAD_CHOICE"),
        ({"FOCUS_MODE": "live", "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true"}, "BAD_CHOICE"),
        (
            {"FOCUS_IDENTITY_PROVIDER": "trusted_header", "FOCUS_TRUSTED_USER_HEADER": ""},
            "TRUSTED_HEADER_MISSING",
        ),
        (
            {
                "FOCUS_IDENTITY_PROVIDER": "trusted_header",
                "FOCUS_TRUSTED_PROXY_SECRET_REF": "env:MISSING",
            },
            "BAD_REFERENCE",
        ),
        ({"VCAP_APPLICATION": "{}", "VCAP_SERVICES": "[]"}, "BAD_JSON"),
    ],
)
def test_invalid_combinations_fail_closed(env, code):
    with pytest.raises(SettingsError, match=code):
        load_settings(env)
