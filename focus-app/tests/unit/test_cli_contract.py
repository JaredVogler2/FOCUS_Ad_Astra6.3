import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import app
from focus import cli
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.policy import load_policy_set

ROOT = Path(__file__).resolve().parents[2]
SENTINEL = "do-not-return-this-test-value"


def run(argv, expected=0, **env):
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("FOCUS_", "VCAP_", "CONNECT_"))}
    proc = subprocess.run(
        [sys.executable, "-m", "focus.cli", *argv.split()],
        cwd=ROOT,
        env={**clean, "FOCUS_SQL_PASSWORD": SENTINEL, **env},
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert proc.returncode == expected, (proc.stdout, proc.stderr)
    assert not proc.stderr and SENTINEL.encode() not in proc.stdout
    payload = strict_loads(proc.stdout)
    assert proc.stdout.rstrip() == canonical_bytes(payload)
    assert len(proc.stdout.splitlines()) == 1
    assert payload["schema_version"] == 1 and payload["status"]
    assert payload["command"] == (argv.split()[0] if argv and argv.split()[0] in cli.COMMANDS else "")
    return payload


@pytest.mark.parametrize(
    ("command", "code", "reason"),
    [
        ("status", 0, None),
        ("preflight --role web", 0, None),
        ("preflight --role invalid", 2, "INVALID_ARGUMENTS"),
        ("preflight --probe-sql", 3, "SQL_PROBE_UNAVAILABLE"),
        ("policy verify --policy rebuild-v1", 0, None),
        ("policy show --policy grading-demo-v1", 0, None),
        ("policy diff --policy gridiron-v1", 2, "INVALID_ARGUMENTS"),
        ("policy diff --policy gridiron-v1 --against rebuild-v1", 0, None),
        ("policy verify --policy ../private", 2, "POLICY_INVALID"),
        ("status --ina", 2, "INVALID_ARGUMENTS"),
        ("status --help", 2, "INVALID_ARGUMENTS"),
        ("", 2, "UNKNOWN_COMMAND"),
        ("bogus", 2, "UNKNOWN_COMMAND"),
    ],
)
def test_one_json_object_and_exit_codes(command, code, reason):
    assert run(command, code).get("code") == reason


def test_status_init_is_idempotent(tmp_path):
    shutil.copytree(ROOT / "fixtures/policies", tmp_path / "fixtures/policies")
    env = {"FOCUS_APP_ROOT": str(tmp_path)}
    folder = tmp_path / "docs/execution"
    run("status", 2, **env)
    run("status --init", 2, FOCUS_PORT="invalid", **env)
    assert not folder.exists()
    first = run("status --init", **env)
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    assert set(before) == {"STATUS.json", "PROGRESS.md"}
    assert first == run("status --init", **env) == run("status", **env)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert first["next_stage"] == "00"
    assert first["settings"]["sql_driver"] == "pymssql"
    assert set(first["policies"]) == {"planning", "grading", "gridiron"}


def test_policy_inspect():
    fixture = load_policy_set(load_settings({})).planning
    show = run("policy show --policy rebuild-v1")
    assert show["policy_id"] == "POL-" + fixture.content_sha
    assert show["semantic_sha"] == fixture.semantic_sha
    assert sum(show["authority_counts"].values()) == len(fixture.values)
    assert len(show["document"]["values"]) == len(fixture.values)
    same = run("policy diff --policy rebuild-v1 --against rebuild-v1")
    assert not same["content_changed"] and not same["semantic_changed"] and not same["changes"]


def test_preflight():
    payload = run("preflight --role installer", FOCUS_UNKNOWN=SENTINEL)
    assert payload["mode"] == "fixture" and not payload["live_verified"]
    checks = {c["check"]: c for c in payload["checks"]}
    assert checks["ignored"]["ignored"] == ["FOCUS_UNKNOWN"]
    assert checks["session_secret"]["status"] == "WARN"
    assert len(checks["policies"]["live_decisions_pending"]) == 24
    assert run("preflight", 2, FOCUS_MODE="live")["status"] == "invalid"
    limit = load_policy_set(load_settings({})).planning.int("api.command_budget_max_seconds")
    assert run("preflight", FOCUS_WORKER_BUDGET_SECONDS=str(limit))["status"] == "ok"
    assert run("preflight", 2, FOCUS_WORKER_BUDGET_SECONDS=str(limit + 1))["reason"] == "OUT_OF_RANGE"


def test_handler_unavailable(monkeypatch, capsys):
    monkeypatch.setitem(cli.COMMANDS, "absent", "focus.no_such_module:command")
    assert cli.main(["absent"]) == 3
    assert json.loads(capsys.readouterr().out)["code"] == "COMMAND_UNAVAILABLE"


def test_interpreter_failure(monkeypatch, capsys):
    monkeypatch.setattr(sys, "version_info", (3, 13, 0))
    assert cli.main(["preflight"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "INTERPRETER_UNSUPPORTED"


def test_wsgi_host_shows_no_data():
    client = app.app.test_client()
    assert client.get("/health/live").json["status"] == "live"
    assert client.get("/health/ready").status_code == 503


def test_cli_host_options_and_catalog():
    assert run("serve --port 0", 2)["code"] == "INVALID_ARGUMENTS"
    assert run("serve --bind not-an-address", 2)["code"] == "INVALID_ARGUMENTS"
    assert run("mcp-catalog --persona missing", 2)["code"] == "INVALID_ARGUMENTS"
    reference = json.loads(
        (Path(__file__).parents[1] / "fixtures/api_operations.json").read_text(encoding="utf-8")
    )
    tools = run("mcp-catalog")["tools"]
    assert len(tools) == 42
    assert {t["name"] for t in tools} == {r["name"] for r in reference if r["method"] == "GET"}
