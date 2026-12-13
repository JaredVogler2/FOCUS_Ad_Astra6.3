"""Prove a frozen plan, receipt-bound evaluation, scoped drilldowns and ledger rebuild."""

import argparse
import json
import subprocess
import sys
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.runtime import build_services
from focus.web.envelope import ApiError
from focus.web.performance_api import get_performance, get_performance_rollup
from focus.web.security import Scope

proof = import_module("evidence.21.replay")


def evaluate(directory):
    env = {"FOCUS_RUNTIME_DIR": str(directory), "FOCUS_MODE": "fixture"}
    plan = proof.replay(str(directory))

    def run(*args, role="evaluator", error=None):
        cmd = [sys.executable, "-m", "focus.cli", *args]
        p = subprocess.run(cmd, check=False, capture_output=True, env={**env, "FOCUS_ROLE": role})
        if not p.stdout:
            raise RuntimeError(p.stderr.decode()[-1000:])
        receipt = strict_loads(p.stdout)
        if error:
            assert p.returncode != 0 and receipt["code"] == error, receipt
        elif p.returncode or receipt.get("status") in ("error", "unavailable", "invalid"):
            raise RuntimeError(args, p.returncode, receipt.get("code"))
        return receipt

    pipeline = run("pipeline", "--key", "observations", "--status", role="web")["evaluation"]
    assert pipeline["appended"] == pipeline["evaluated"] == 3 and pipeline["unknown"] == 1
    assert "plan_quality_alarm" in pipeline
    command = ("evaluate", "--scope", proof.SCOPE, "--closed", "--as-of", proof.AT)
    repeat = run(*command)
    assert repeat["appended"] == 0 and repeat["unchanged"] == 3
    assert run(*command) == repeat
    run(*command, role="web", error="ROLE_MISMATCH")
    run("evaluate", "--closed", "--scope", "OTHER", error="SCOPE_MISMATCH")
    run("evaluate", error="INVALID_ARGUMENTS")
    run("evaluate", "--shift", proof.SHIFT, "--as-of", proof.MIDDLE, error="WINDOW_OPEN")
    one = run("evaluate", "--team", "PROD-A", "--shift", proof.SHIFT, "--as-of", proof.AT)
    assert one["evaluated"] == 1 and one["unchanged"] == 1
    assert one["evaluations"] == repeat["evaluations"][:1]
    assert run("evaluate", "--closed", "--team", "PROD-A", "--as-of", proof.AT) == one
    assert run("evaluate", "--shift", proof.SHIFT, "--as-of", proof.AT) == repeat
    assert [(r["team"], r["status"], r["score"]) for r in repeat["evaluations"]] == [
        ("PROD-A", "demonstration", "49.0"),
        ("PROD-B", "unknown", None),
        ("QA", "demonstration", "0.0"),
    ]
    ledger = (
        "performance-ledger",
        "--scope",
        proof.SCOPE,
        "--from",
        "2026-10-26",
        "--to",
        "2026-10-27",
    )
    a = run(*ledger)
    assert a["reviewed"] == a["unchanged"] == 3 and a["jobs_inserted"] == 0
    assert run(*ledger) == a == run("performance-ledger")
    report = run("performance-details", "--scope", proof.SCOPE, role="retention")
    assert not report["applied"] and report["deleted"] == 0
    freeze = (*ledger, "--freeze-period", "--as-of", "2026-11-01T00:00:00Z")
    frozen = run(*freeze)
    assert frozen["appended"] and not run(*freeze)["appended"]
    assert frozen["frozen"]["status"] == "unknown"
    assert run(*ledger) == a
    svc = build_services(load_settings({**env, "FOCUS_ROLE": "web"}))
    team = Scope(False, frozenset(("PROD-A",)), None, "TEAM")
    building = Scope(True, frozenset(), None, "ALL_TEAMS")
    detail = get_performance(svc, team, shift_id=proof.SHIFT)
    assert len(detail["goals"][0]["units"]) == 5
    params = {"period": "custom", "from": "2026-10-26", "to": "2026-10-27"}
    try:
        get_performance_rollup(svc, team, **params)
    except ApiError as exc:
        assert exc.code == "OUT_OF_SCOPE"
    else:
        raise AssertionError("One team could read the building")
    rollup = get_performance_rollup(svc, building, **params)
    assert rollup["official"]["score"] is None and rollup["partial"]["missing"] == 1
    return {
        "synthetic": True,
        "aircraft": 6,
        "production_shift": proof.SHIFT,
        "original": plan["receipt"]["original"],
        "unchanged_frozen_plan": True,
        "pipeline": pipeline,
        "repeat": repeat,
        "ledger": a,
        "retention_report": report,
        "frozen": frozen["frozen"],
        "building": rollup,
        "one_team_building_access": "OUT_OF_SCOPE",
    }


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        record = evaluate(directory)
    args.out.write_text(json.dumps(strict_loads(canonical_bytes(record)), indent=2) + "\n")
    print("Verified one signed plan, three team evaluations, authorization, replay and ledger.")
