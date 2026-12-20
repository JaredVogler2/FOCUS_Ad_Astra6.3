"""Reopen every offline decision and rerun FINAL outside the scheduling worker."""

import argparse
import sys
from datetime import datetime
from pathlib import Path

from focus.codec import canonical_bytes, content_sha256
from focus.engine.commitments import defended_tasks
from focus.engine.model import EngineContext
from focus.timebase import to_minute
from focus.validation.decode import decode_candidate
from focus.validation.plan import REQUIRED_CHECKS, validate

from .compare import clock, compare
from .controls import audit, sample, verify
from .sources import HOLDOUT, PRIMARY, require, restore
from .study import admitted, order, read
from .worker import TRIAL


def prove(path, row, snap, prior, summary):
    raw = (path / row["slot"] / (row["name"] + "-candidate.json")).read_bytes()
    plan = decode_candidate(raw, candidate_id=row["candidate_id"])
    require(
        plan.snapshot_id == snap.id
        and plan.purpose == row["purpose"]
        and plan.receipt["incumbent_id"] == (prior.id if prior else None)
        and plan.receipt["policy_sha"] == snap.policy.semantic_sha,
        "WRONG_LINEAGE",
    )
    result = validate(
        snap,
        snap.policy,
        plan,
        purpose=plan.purpose,
        kind="FINAL",
        required=REQUIRED_CHECKS,
        incumbent=prior,
    )
    require(
        result.valid
        and result.kind == "FINAL"
        and not result.violations
        and not result.required_skips
        and result.plan_sha == plan.sha
        and result.candidate_id == plan.id
        and result.snapshot_sha == snap.content_sha
        and result.policy_sha == snap.policy.semantic_sha
        and result.id == row["readback_validation_id"] == row["validation_id"]
        and result.check_counts == summary["checks"]
        and canonical_bytes(result.coverage) == canonical_bytes(summary["coverage"])
        and canonical_bytes(summary["changes"])
        == canonical_bytes(
            [
                [a.phase.id, a.segment, a.start, a.end, a.shift_id, [r.person.id for r in a.crew]]
                for a in plan.assignments
            ]
        ),
        "INDEPENDENT_FINAL_MISMATCH",
    )
    return result.id


def verdict(data):
    cut = data["cut"]
    control, trial = data["methods"]["control"], data["methods"]["ratio"]
    verify(control, cut, "FOCUS-rich-MAX")
    verify(trial, cut, TRIAL)
    ref = content_sha256(cut)
    rows = data["samples"]
    expected = []
    for phase in ("noise", "pairs", "replay"):
        for slot, arm, seed, opts in order(phase):
            for name in ("warmup", "sample") if "--warm" in opts else ("sample",):
                expected.append((slot, name, arm, str(seed), 1 if "--serial" in opts else 3))
    actual = []
    for row in rows:
        summary = data["methods"][row["arm"]]
        require(
            row["case"] == cut["case"]
            and row["purpose"] == cut["purpose"]
            and row["ref"] == ref
            and row["synthetic"] is True
            and row["complete"] is True
            and row["summary_sha"] == content_sha256(summary)
            and type(row["elapsed_ns"]) is int
            and row["elapsed_ns"] > 0
            and row["validation_id"] == row["readback_validation_id"] == row["independent_final"],
            "REPLAY_MISMATCH",
        )
        actual.append((row["slot"], row["name"], row["arm"], row["hashseed"], row["speculation"]))
    require(actual == expected, "MISSING_OR_REORDERED_SAMPLE")
    by_id = {r["slot"]: r["elapsed_ns"] for r in rows if r["name"] == "sample"}
    noise = [(by_id[f"noise-{i}a"], by_id[f"noise-{i}b"]) for i in range(1, 4)]
    pairs = [(by_id[f"pair-{i}-control"], by_id[f"pair-{i}-ratio"]) for i in range(1, 6)]
    economics = compare(control, trial, to_minute(datetime.fromisoformat(cut["input"]["cutoff"])))
    timing = clock(noise, pairs)
    require(timing["noise"] == data["noise"], "NOISE_CHANGED")
    return {
        "economics": economics,
        "timing": timing,
        "screen_pass": bool(timing["pass"] and economics["no_worse"]),
        "control_peak_mib": max(r["peak_rss_mb"] for r in rows if r["arm"] == "control"),
        "trial_peak_mib": max(r["peak_rss_mb"] for r in rows if r["arm"] == "ratio"),
    }


def evaluate(root, cases=PRIMARY):
    recorded = audit(root, cases=cases)
    report = {
        "profile": recorded["profile"],
        "cells": {},
        "decision": "RETAIN_INCUMBENT",
        "integrated": {"lead": None, "manager": None},
    }
    for label, cell in recorded["controls"].items():
        path = root / label
        ref = read(path / "ref.json")
        cut, snap, services = restore(path / "source", ref)
        prior = defended_tasks(services, EngineContext.from_snapshot(snap, cut["purpose"])).plan
        methods = {"control": cell["definition"]}
        rows = []
        for phase in ("noise", "pairs", "replay"):
            require(admitted(path, ref, phase), "PHASE_INCOMPLETE")
            for slot, arm, _, options in order(phase):
                for name in ("warmup", "sample") if "--warm" in options else ("sample",):
                    row, definition = sample(path, slot, arm, ref, name=name)
                    require(
                        methods.setdefault(arm, definition) == definition, "DECISION_OR_TRACE_CHANGED"
                    )
                    row["independent_final"] = prove(path, row, snap, prior, definition)
                    rows.append(row)
        data = {"cut": cut, "noise": cell["noise"], "methods": methods, "samples": rows}
        data["result"] = verdict(data)
        report["cells"][label] = data
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    sys.stdout.buffer.write(
        canonical_bytes(evaluate(args.root, HOLDOUT if args.holdout else PRIMARY)) + b"\n"
    )
