"""Stage 03 configuration checks, including diagnostics when live policies are absent."""

import json
import sys

import pytest

from focus.config import ROLES, SettingsError, load_settings
from focus.policy import load_policy_set
from focus.preflight import preflight


def checks(result):
    return {row["name"]: row for row in result.checks}


@pytest.mark.parametrize("role", ROLES)
def test_fixture_preflight_all_roles(role, tmp_path):
    runtime = tmp_path / "runtime" / "scenario"
    settings = load_settings({"FOCUS_ROLE": role, "FOCUS_RUNTIME_DIR": str(runtime)})
    result = preflight(role, settings=settings)
    assert result.status == "ok"
    assert not result.failed
    assert not (tmp_path / "runtime").exists()
    report = result.as_dict()
    assert report["live_verified"] is False
    assert report["role"] == role
    assert report["sql_driver"] == settings.sql_driver
    rows = checks(result)
    assert rows["session_secret"]["status"] == "WARN"
    assert rows["policy"]["policy_id"] == load_policy_set(settings).planning.policy_id
    assert ("app" in rows) == (role == "web")
    assert "identity" not in rows


def test_preflight_roles():
    live = {"FOCUS_MODE": "live", "FOCUS_INPROCESS_WORKER": "true"}
    result = preflight("web", settings=load_settings(live))
    assert result.status == "invalid"
    assert result.code == "POLICY_MODE_MISMATCH"
    assert {"session_secret", "inprocess_worker", "identity", "storage", "policy"} <= set(result.failed)
    assert "gridiron" not in result.failed  # P03-17. No personal league is present.
    signer = load_settings({**live, "FOCUS_ROLE": "signer"})
    assert "signing" in preflight("signer", settings=signer).failed
    misplaced = load_settings({"FOCUS_SIGN_KEY_REF": "env:FIXTURE_SIGNER"})
    assert checks(preflight("web", settings=misplaced))["signing"]["status"] == "WARN"


def test_live_configuration_checks_are_independent_of_sql_and_live_policy_availability():
    private = "should_never_be_in_a_preflight_report"
    settings = load_settings(
        {
            "FOCUS_MODE": "live",
            "FOCUS_ROLE": "signer",
            "FOCUS_SIGN_KEY_ID": private,
            "FOCUS_SIGN_KEY_REF": f"env:{private}",
            "FOCUS_SESSION_SECRET": private,
            "FOCUS_SQL_HOST": "example.invalid",
            "FOCUS_SQL_USER": private,
            "FOCUS_SQL_PASSWORD": private,
            "FOCUS_IDENTITY_PROVIDER": "trusted_header",
        }
    )
    result = preflight("signer", settings=settings)
    assert result.failed == ("policy",)
    assert private not in repr(result) + json.dumps(result.as_dict())


def test_unknown_and_obsolete_settings_reported():
    settings = load_settings({"FOCUS_FOO": "hidden", "FOCUS_TWIN_FULL_LOAD": "hidden"})
    result = preflight("web", settings=settings)
    rows = checks(result)
    assert rows["settings.ignored"]["ignored"] == ["FOCUS_FOO"]
    assert rows["settings.obsolete"]["obsolete"] == ["FOCUS_TWIN_FULL_LOAD"]
    assert rows["settings.ignored"]["status"] == rows["settings.obsolete"]["status"] == "WARN"
    assert "hidden" not in json.dumps(result.as_dict())


def test_hosted_cookie_and_mcp_warnings_and_explanation_credentials():
    values = {
        "RSTUDIO_PRODUCT": "CONNECT",
        "FOCUS_SECURE_COOKIES": "false",
        "FOCUS_MCP_ENABLED": "true",
        "FOCUS_LLM_PROVIDER": "bcai",
        "FOCUS_BCAI_ENDPOINT": "https://example.invalid/sensitive",
        "FOCUS_GRIDIRON_IDENTITY_KEY_REF": "env:HIDDEN_TOKEN",
    }
    result = preflight("web", settings=load_settings(values))
    assert result.failed == ("explanations",)
    assert result.status == "error"
    for name in ("cookies", "mcp", "gridiron"):
        assert checks(result)[name]["status"] == "WARN"
    resolved = preflight(
        "web", settings=load_settings({**values, "FOCUS_BCAI_CREDENTIAL_REF": "env:HIDDEN_TOKEN"})
    )
    assert resolved.status == "ok"
    assert "sensitive" not in repr(resolved) and "HIDDEN_TOKEN" not in repr(resolved)


def test_runtime_cannot_be_a_file(tmp_path):
    path = tmp_path / "occupied"
    path.write_bytes(b"keep")
    result = preflight("web", settings=load_settings({"FOCUS_RUNTIME_DIR": str(path)}))
    assert result.failed == ("storage",)
    assert path.read_bytes() == b"keep"


@pytest.mark.parametrize(("enabled", "expected"), [("false", 63), ("true", 74)])
def test_preflight_uses_active_app_registry(enabled, expected):
    settings = load_settings({"FOCUS_ROLE": "web", "FOCUS_GRIDIRON_ENABLED": enabled})
    result = checks(preflight("web", settings=settings))["app"]
    assert result["status"] == "PASS"
    assert result["detail"] == f"{expected} API routes, {expected} registered operations"


def test_web_route_drift_is_a_failure(monkeypatch):
    from focus.web import app

    factory = app.create_app

    def drift(**kwargs):
        web = factory(**kwargs)
        web.add_url_rule("/api/v1/extra", "extra", lambda: "")
        return web

    monkeypatch.setattr(app, "create_app", drift)
    result = preflight("web", settings=load_settings({}))
    assert result.failed == ("app",)


def test_sql_probe_never_claims_a_connection():
    result = preflight("installer", probe_sql=True, settings=load_settings({}))
    assert result.status == "unavailable"
    assert result.code == "SQL_PROBE_UNAVAILABLE"
    assert "sql_probe" in result.failed


def test_interpreter_check(monkeypatch):
    monkeypatch.setattr(sys, "version_info", (3, 11, 9))
    result = preflight("installer", settings=load_settings({}))
    assert result.code == "INTERPRETER_UNSUPPORTED" and result.failed == ("interpreter",)


def test_command_budget_follows_active_policy():
    limit = load_policy_set(load_settings({})).planning.int("api.command_budget_max_seconds")
    with pytest.raises(SettingsError) as raised:
        preflight("app", settings=load_settings({"FOCUS_WORKER_BUDGET_SECONDS": str(limit + 1)}))
    assert raised.value.code == "OUT_OF_RANGE"
