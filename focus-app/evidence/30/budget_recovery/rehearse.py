"""Kill a dedicated demo measurement after one durable solve. Compare all resumed decisions."""

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

BASE = "995cec88dd5127d4898a3bdc6a957c16dda87f01"
OPTIONS = [
    "--fleets",
    "demo,scale_5",
    "--purposes",
    "EXECUTABLE,FORECAST",
    "--budgets",
    "30,60",
    "--moves",
    "3,10",
    "--repairs",
    "0,2",
    "--workers",
    "1",
]
FIELDS = (
    "snapshot_id",
    "decision_digest",
    "inventory_complete",
    "jobs",
    "assignments",
    "moves",
    "repair_attempts",
    "accepted_moves",
    "validated_candidates",
    "rejected_candidates",
    "stop_reason",
    "repeatable",
    "check_counts",
    "controllable_known_cents",
    "unavoidable_known_cents",
    "cost_unknown_lines",
    "completion_unknown_lines",
    "late_minutes",
    "conditional_lines",
    "travel_wait_minutes",
    "ot_minutes",
    "deferred_phases",
)


def require(ok):
    if not ok:
        raise ValueError("RECOVERY_PROOF_MISMATCH")


def key(row):
    return tuple(
        row[k] for k in ("fleet", "seed", "purpose", "budget_seconds", "max_moves", "max_repairs")
    )


def verify(raw, reference, first):
    require(
        raw["commit"] == reference["commit"] == BASE and not raw["dirty"] and not reference["dirty"]
    )
    require(raw["policy_hash"] == reference["policy_hash"] and raw["hardware"] == reference["hardware"])
    require(raw["source_sha"] == reference["source_sha"])
    require(raw["runs"][0] == first)
    state = raw["checkpoint"]
    require(state["completed_cells"] == state["required_cells"] == 32)
    require(
        [(s["from"], s["through"], s["state"]) for s in state["sessions"]]
        == [(0, 1, "INTERRUPTED"), (1, 32, "COMPLETE")]
    )
    require([len(c["acquisition_replay_ms"]) for c in raw["fleets"]] == [2, 1])
    rows = {key(r): r for r in reference["runs"]}
    require(len(raw["runs"]) == len({key(r) for r in raw["runs"]}) == len(rows) == 32)
    for row in raw["runs"]:
        before = rows[key(row)]
        require(all(row[k] == before[k] for k in FIELDS))
        for r in (row, before):
            proof = r["validation"]
            require(r["inventory_complete"] and r["valid"] and not r["global_optimality_proven"])
            require(proof["valid"] and proof["kind"] == "FINAL" and not proof["violations"])
            require(r["required_skips"] == r["violations"] == proof["required_skips"] == 0)
            require(proof["candidate_id"] == r["candidate_id"] and proof["id"] == r["validation_id"])
            require(
                len(proof["coverage"]) == 15
                and all(
                    c["required"] and c["status"] in {"CHECKED", "VACUOUS"}
                    for c in proof["coverage"].values()
                )
            )
            require(
                r["repeatable"] and r["moves"] == r["max_moves"] and r["stop_reason"] == "MOVE_LIMIT"
            )
    return {
        "commit": BASE,
        "synthetic": True,
        "paired_cells": 32,
        "checks": 64,
        "preserved_first_sha": hashlib.sha256(json.dumps(first, sort_keys=True).encode()).hexdigest(),
        "fields": FIELDS,
        "sessions": state["sessions"],
        "policy_change": False,
    }


def run(root, out):
    require(subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip() == BASE)
    require(not subprocess.check_output(["git", "status", "--porcelain"], cwd=root))
    out.mkdir(mode=0o700)
    path = out / "cells.sqlite"
    report = out / "resumed.json"
    control = out / "fresh.json"
    base = [sys.executable, "-B", "tools/search_budget_study.py", *OPTIONS]
    cmd = base + ["--checkpoint", str(path), "--out", str(report)]
    env = {k: v for k, v in os.environ.items() if not k.startswith("FOCUS_")}
    env.update(PYTHONHASHSEED="42", PYTHONPATH=str(root))
    opts = {"cwd": root, "env": env, "text": True, "stdout": subprocess.DEVNULL}
    # This subprocess has no children and uses only a disposable synthetic fixture.
    with subprocess.Popen(cmd, stderr=subprocess.PIPE, **opts) as child:
        for line in child.stderr:
            if line.strip() == "DEC-34 result 1/32":
                child.kill()
                break
        require(child.wait() == -9 and not report.exists())
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        events = [json.loads(row[0]) for row in db.execute("SELECT data FROM events ORDER BY seq")]
    require([e["kind"] for e in events] == ["start", "cut", "result"])
    first = events[-1]["row"]
    (out / "first.json").write_text(json.dumps(first, sort_keys=True) + "\n")
    wrong = cmd.copy()
    wrong += ["--rates", "flat"]
    denied = subprocess.run(wrong, check=False, stderr=subprocess.PIPE, **opts)
    require(
        denied.returncode == 2 and "STUDY_CHECKPOINT_MISMATCH" in denied.stderr and not report.exists()
    )
    subprocess.run(cmd, check=True, **opts)
    subprocess.run(base + ["--out", str(control)], check=True, **opts)
    proof = verify(json.loads(report.read_bytes()), json.loads(control.read_bytes()), first)
    proof.update(abrupt_exit=-9, altered_rates_exit=denied.returncode)
    print(json.dumps(proof, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    run(args.checkout.resolve(), args.out.resolve())
