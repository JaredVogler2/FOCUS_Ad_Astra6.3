"""Reproduce the synthetic CLI receipts and independent recovery trials. Never accept external data."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import strict_loads
from tests.integration.test_publication_service import (
    BOUNDARIES,
    isolated,
    prepare,
    recover_at,
    schedule,
    second,
    state,
)


def invoke(root, role, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("FOCUS_", "VCAP_"))}
    env.update(FOCUS_ROLE=role, FOCUS_MODE="fixture", FOCUS_RUNTIME_DIR=str(root))
    result = subprocess.run(
        [sys.executable, "-m", "focus.cli", *args],
        capture_output=True,
        env=env,
        timeout=90,
        check=False,
    )
    receipt = strict_loads(result.stdout)
    if (result.returncode or receipt["status"] != "ok") and (
        args[0] != "dispatch-check" or result.returncode != 1 or receipt["status"] != "blocked"
    ):
        raise RuntimeError((role, args, receipt.get("code")))
    return receipt


def cli(root):
    app, snap = prepare(root, fresh=True)
    plans = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        candidate, _, _ = schedule(app, snap, purpose)
        args = ("--candidate", candidate)
        prepared = invoke(root, "app", "prepare-publication", *args)

        def publish(role, phase, args=args):
            return invoke(root, role, "publish", *args, "--until", phase, "--mode", "fixture")

        readback = publish("stager", "readback")
        accepted = publish("signer", "accepted")
        assert prepared["content_sha"] == readback["content_sha"] == accepted["content_sha"]
        assert readback["stage_id"] == accepted["stage_id"]
        assert accepted["current"] and accepted["head_version"] == 1
        assert (accepted["goals"] > 0) == (purpose == "EXECUTABLE")
        assert (accepted["delivery"] is not None) == (purpose == "FORECAST")
        proofs = {}
        for field in ("validation_id", "detached_validation_id", "readback_validation_id"):
            assert readback[field] == accepted[field]
            proof = app.repositories.plans.validation(snap.scope, accepted[field])
            assert proof.content_sha == prepared["content_sha"]
            assert proof.valid and not proof.required_skips and not proof.violations
            proofs[proof.kind] = {
                "coverage": {k: v.status for k, v in proof.coverage.items()},
                "violations": len(proof.violations),
                "required_skips": proof.required_skips,
                "version": proof.validator_version,
            }
        plan = accepted["plan_id"]
        projection = invoke(root, "app", "project", "--plan", plan)
        assert projection["verified"] and projection["manifest_sha"] == accepted["manifest_sha"]
        rebuilt = invoke(root, "signer", "project", "--plan", plan, "--rebuild")
        assert rebuilt == projection
        assert publish("stager", "readback") == readback
        assert publish("signer", "accepted")["plan_id"] == plan
        plans[purpose] = {
            "bytes": prepared["bytes"],
            "accepted": accepted,
            "all_three_receipts_clean": True,
            "proofs": proofs,
            "rebuilt_matches": True,
            "retry_same_plan": True,
            "projection": projection,
        }
        if purpose == "EXECUTABLE":
            rows = state(app)["models"][plan]["rows"]["PlanAssignment"]
            assignment = min(rows, key=lambda row: (row["StartUtc"], row["AssignmentId"]))[
                "AssignmentId"
            ]
            plans[purpose]["dispatch"] = invoke(
                root, "app", "dispatch-check", "--plan", plan, "--assignment", assignment
            )
            assert plans[purpose]["dispatch"]["allowed"]
    heads = invoke(root, "app", "project", "--current-plans")["plans"]
    assert len(heads) == 2 and all(p["verified"] for p in heads)
    return {
        "synthetic": True,
        "planning_sha": snap.policy.semantic_sha,
        "grading_sha": app.policies.grading.semantic_sha,
        "source_manifest_sha": snap.source_manifest_sha,
        "source": snap.source_run_id,
        "snapshot": snap.id,
        "results": plans,
    }


def recovery(root):
    original = second(root / "base")
    cases = [recover_at(isolated(original, root / phase), phase) for phase in BOUNDARIES]
    assert len({row["recovered_plan"] for row in cases}) == 1
    return {"synthetic": True, "same_first_cut": True, "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trial", choices=["cli", "recovery"])
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        print(
            json.dumps((cli if args.trial == "cli" else recovery)(Path(tmp)), indent=2, sort_keys=True)
        )
