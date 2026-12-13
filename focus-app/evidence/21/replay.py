"""Replay a single synthetic plan with independent observation pulls. Run from focus-app."""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.observation_store import Observations
from focus.performance.context import registry_with_history
from focus.performance.disruption import approved_units
from focus.performance.lifecycle import credit_completions, unit_facts
from focus.runtime import build_services

SCOPE = "SITE=DEMO;PROGRAM=787"
SHIFT = "DEMO:2026-10-26:S1"
MIDDLE = "2026-10-26T13:00:00Z"
AT = "2026-10-26T20:00:00Z"
NEXT = "2026-10-26T20:05:00Z"


def whole(value):
    # These example rows have integral effort. Never round a changed fixture.
    assert value == int(value)
    return int(value)


def observation(env):
    svc = build_services(load_settings(env))
    at = datetime.fromisoformat(AT)
    reg, h = registry_with_history(svc, at)
    credits = credit_completions(reg, h.events, as_of=at)
    teams = []
    for g in sorted(reg.goals.values(), key=lambda x: x.team):
        if g.shift_id != SHIFT or not reg.is_of_record(g):
            continue
        facts = unit_facts(reg, g, credits)
        approved = approved_units(g, h.decisions, h.claims, facts, as_of=at)
        claims = [c for c in h.claims if c.goal_id == g.id]
        added = reg.amendments.get(g.id, ())
        earned = [f for f in facts if f.status == "EARNED"]
        teams.append(
            {
                "team": g.team,
                "original_units": len(g.units),
                "original_minutes": whole(g.b0),
                "added_units": len(added),
                "added_minutes": whole(sum(u.standard_person_minutes for u in added)),
                "earned_units": len(earned),
                "earned_minutes": whole(sum(f.standard_person_minutes for f in earned)),
                "excused_units": len(approved),
                "excused_minutes": whole(
                    sum(f.standard_person_minutes for f in facts if f.unit_id in approved)
                ),
                "missed_units": sum(f.status == "MISSED" for f in facts),
                "pending_units": sum(f.status == "PENDING" for f in facts),
                "submitted_claims": sum(c.status == "SUBMITTED" for c in claims),
                "proposed_claims": sum(c.status == "PROPOSED" for c in claims),
            }
        )
    db = Observations(svc.repositories.plans.store)
    version, run = db.head(SCOPE)
    assert run.as_of == at
    return {
        "as_of": AT,
        "shift": SHIFT,
        "teams": teams,
        "feeds": len(run.receipts),
        "rows": sum(r.rows_seen for r in run.receipts),
        "admitted": sum(r.admitted + r.duplicates for r in run.receipts),
        "new_rows": sum(r.admitted for r in run.receipts),
        "duplicates": sum(r.duplicates for r in run.receipts),
        "quarantined": len(run.quarantine),
        "violations": len(h.violations),
        "decisions": len(h.decisions),
    }


def replay(directory):
    env = {"FOCUS_RUNTIME_DIR": directory, "FOCUS_ROLE": "evaluator", "FOCUS_MODE": "fixture"}

    def run(*args, role="evaluator"):
        result = subprocess.run(
            [sys.executable, "-m", "focus.cli", *args],
            env={**env, "FOCUS_ROLE": role},
            capture_output=True,
        )
        data = strict_loads(result.stdout)
        if result.returncode or data.get("status") in ("error", "invalid", "unavailable"):
            raise RuntimeError(args, result.returncode, data.get("code"))
        return data

    def collect(at):
        return run("collect-observations", "--scope", SCOPE, "--as-of", at, "--mode", "fixture")

    run("demo-bootstrap", "--scenario", "manufacturing_demo", role="web")
    first = "first-shift"
    run("pipeline", "--key", first, "--role", "all", "--max-moves", "0", "--solver", "off", role="web")
    plan = run("pipeline", "--key", first, "--status", role="web")
    frozen = (
        "plan-of-record",
        "--scope",
        SCOPE,
        "--shift-id",
        SHIFT,
        "--team",
        "PROD-A",
        "--as-of",
        AT,
    )
    original = run(*frozen)
    assert original["plan_id"] == plan["executable_plan_id"] and original["frozen_units"] == 4
    early = collect(MIDDLE)
    assert sum(r["admitted"] for r in early["feeds"].values()) == 9
    step = run(
        "pipeline", "--key", "observations", "--role", "evaluator", "--part", "evaluate", "--cutoff", AT
    )
    assert step["completed"] == ["collect_observations", "evaluate"]
    current = collect(AT)
    assert current == collect(AT)
    assert list((v["source_key"], v["code"]) for v in current["quarantine"]) == [
        ("INVALID-REPORT", "REPORTED_NOT_VERIFIED")
    ]
    review = run("review-queue", "--scope", SCOPE, "--as-of", AT)
    assert review["counts"] == {"blockers": 0, "claims": 6}
    archive = observation(env)
    totals = [
        (
            t["team"],
            t["original_minutes"],
            t["added_minutes"],
            t["earned_minutes"],
            t["excused_minutes"],
        )
        for t in archive["teams"]
    ]
    assert totals == [("PROD-A", 550, 180, 240, 240), ("PROD-B", 408, 0, 2, 0), ("QA", 110, 0, 0, 0)]
    assert (
        archive["violations"],
        archive["rows"],
        archive["new_rows"],
        archive["duplicates"],
        archive["quarantined"],
    ) == (1, 15, 5, 9, 1)
    repeat = collect(NEXT)
    assert sum(r["duplicates"] for r in repeat["feeds"].values()) == 14
    assert run(*frozen) == original
    assert run("pipeline", "--key", first, "--status", role="web") == plan
    return {
        "observation": archive,
        "review": review,
        "receipt": {
            "original": original,
            "early": early,
            "after": current,
            "repeat": repeat,
            "unchanged_frozen_plan": True,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    with TemporaryDirectory() as work:
        result = replay(work)
    out.mkdir(parents=True, exist_ok=True)
    for name, record in result.items():
        (out / (name + ".json")).write_text(json.dumps(record, indent=2) + "\n")
    print("Verified three observation cuts on one frozen synthetic plan.")
