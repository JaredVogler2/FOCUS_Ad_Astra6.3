"""Independent scratch demo for the twin, scenario and explanation integration tests."""

import json
import os
import subprocess
import sys
from pathlib import Path

from focus.commands import demo_clock
from focus.config import load_settings
from focus.web.app import create_app


def _environment(path: Path):
    return {"FOCUS_MODE": "fixture", "FOCUS_RUNTIME_DIR": str(path), "FOCUS_ROLE": "web"}


def app(path: Path):
    settings = load_settings(_environment(path))
    return create_app(settings, clock=demo_clock(settings, True))


def cli(path: Path, *args, provider="none"):
    env = {key: value for key, value in os.environ.items() if not key.startswith("FOCUS_")}
    env.update(_environment(path))
    if args[0] != "demo-run":
        env["FOCUS_ROLE"] = "evaluator" if args[0] == "twin" else "app"
    env["FOCUS_LLM_PROVIDER"] = provider
    result = subprocess.run(
        [sys.executable, "-m", "focus.cli", *args],
        env=env,
        capture_output=True,
        timeout=180,
        check=False,
    )
    data = json.loads(result.stdout)
    assert result.returncode == 0 and data["status"] == "ok", data
    return data


def prepare(path: Path):
    demo = cli(path, "demo-run")
    client = app(path).test_client()
    assert client.post("/auth/demo-login", data={"persona": "lead-prod-a"}).status_code == 303
    lead = client.get("/api/v1/team-lead?team=PROD-A&date=2026-10-26&shift=1").json["data"]
    assert lead["plan_id"] == demo["executable_plan_id"] and len(lead["actions"]) >= 2
    return {
        **{key: demo[key] for key in ("source_run_id", "executable_plan_id", "forecast_plan_id")},
        "team": lead["team"],
        "shift_id": lead["shift_id"],
        "candidate_ids": [action["assignment_id"] for action in lead["actions"][:2]],
    }
