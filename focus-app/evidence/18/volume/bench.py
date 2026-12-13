"""Measure one high-volume synthetic cut through an independent FINAL recheck."""

import json
import platform
from collections import Counter
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.engine.max.optimizer import orchestrator, slots
from focus.engine.model import EngineContext
from focus.simulation.position_trial import TRIAL_STATIONS, _economics, load_position_cut
from focus.simulation.production_workload import WorkloadProfile
from focus.validation import plan as validator

OPTIONS = {"budget_seconds": 180, "max_moves": 0, "max_repairs": 0, "solver_enabled": False}


def peak():
    return getrusage(RUSAGE_SELF).ru_maxrss


def check(receipt, candidate, required):
    if (
        not receipt.valid
        or receipt.violations
        or receipt.required_skips
        or receipt.candidate_id != candidate.id
        or receipt.plan_sha != candidate.sha
        or set(receipt.coverage) != set(required)
        or any(
            not c.required or c.status == "SKIPPED" or (c.status == "VACUOUS" and not c.reason)
            for c in receipt.coverage.values()
        )
    ):
        raise ValueError("INVALID_VALIDATION", receipt)


def grouped(reasons):
    """Keep the blocker categories, omitting high-cardinality predecessor identifiers."""
    groups = Counter()
    for detail, count in reasons.items():
        code, _, _ = detail.partition(":")
        groups[code] += count
    return groups


def measure():
    if platform.system() != "Linux" or slots._REUSE_LIMIT <= 0:
        raise RuntimeError("Requires Linux ru_maxrss and production slot reuse")
    if len(validator.REQUIRED_CHECKS) != 15 or len(validator.GATE_CHECKS) != 14:
        raise RuntimeError("Unexpected validation groups")
    profile = WorkloadProfile(
        baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
    )
    load_ms = {}
    peaks = {}
    cpu = process_time_ns()
    start = perf_counter_ns()
    with TemporaryDirectory() as root:
        snap = load_position_cut(Path(root), 1, profile=profile, timings=load_ms)
    cut = perf_counter_ns()
    peaks["after_cut"] = peak()
    ctx = EngineContext.from_snapshot(snap, "EXECUTABLE")
    built = perf_counter_ns()
    peaks["after_context"] = peak()
    receipts = []
    shared = None

    def observe(snapshot, policy, candidate, **kwargs):
        nonlocal shared
        result = validator.validate(snapshot, policy, candidate, **kwargs)
        if shared is None:
            shared = kwargs["inp"]
        if shared is None or kwargs["inp"] is not shared:
            raise RuntimeError("Validation index was not reused within this solve")
        check(
            result,
            candidate,
            validator.GATE_CHECKS if result.kind == "PATH" else validator.REQUIRED_CHECKS,
        )
        receipts.append(
            {
                "kind": result.kind,
                "path": candidate.receipt.get("path"),
                "id": result.id,
                "required": len(result.coverage),
                "status": Counter(c.status for c in result.coverage.values()),
                "violations": len(result.violations),
                "required_skips": result.required_skips,
            }
        )
        return result

    with patch.object(orchestrator, "validate", new=observe):
        run, plan, original = orchestrator.solve(ctx, **OPTIONS)
    solved = perf_counter_ns()
    peaks["after_solve"] = peak()
    if (
        run.validated != 2
        or run.validator_rejections
        or [r["kind"] for r in receipts] != ["PATH", "PATH", "FINAL"]
    ):
        raise RuntimeError("Unexpected solve paths")
    if len(plan.dispositions) != 7500 or len(plan.aircraft_outcomes) != 1:
        raise RuntimeError("Incomplete inventory")
    diagnostics = {}
    before = perf_counter_ns()
    final = validator.validate(
        snap, snap.policy, plan, kind="FINAL", purpose="EXECUTABLE", diagnostics=diagnostics
    )
    end = perf_counter_ns()
    cpu_ns = process_time_ns() - cpu
    peaks["after_fresh_final"] = peak()
    check(final, plan, validator.REQUIRED_CHECKS)
    encoded = canonical_bytes(final)
    if encoded != canonical_bytes(original):
        raise ValueError("NONDETERMINISTIC_FINAL")
    if final.snapshot_sha != snap.content_sha or final.policy_sha != snap.policy.semantic_sha:
        raise ValueError("LINEAGE_MISMATCH")
    return {
        "scope": "SYNTHETIC_D38_ONE_AIRCRAFT_EXECUTABLE_NO_PUBLICATION",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "profile": profile.parameters(),
        "station_ids": TRIAL_STATIONS,
        "source_run_id": snap.source_run_id,
        "snapshot_id": snap.id,
        "snapshot_bytes": len(snap.payload.raw),
        "cutoff": snap.cutoff,
        "policy_sha": snap.policy.semantic_sha,
        "census": dict(snap.counts),
        "phases": Counter(p.kind for p in snap.sections["phases"]),
        "edges": Counter(e.type for e in snap.sections["graph"].edges),
        "slot_reuse_entries_per_table": slots._REUSE_LIMIT,
        "solve_options": OPTIONS,
        "solve_receipts": receipts,
        "solve_reused_validation_input": True,
        "decision_digest": plan.receipt["decision_digest"],
        "candidate_id": plan.id,
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "named_people": len({s.person for a in plan.assignments for s in a.crew}),
        "job_dispositions": Counter(d["disposition"] for d in plan.dispositions),
        "deferred_reasons": grouped(
            Counter(d["reason"] for d in plan.dispositions if d["disposition"] == "DEFERRED")
        ),
        "economics": _economics(snap, plan),
        "stop_reason": run.stop_reason,
        "load_ms": load_ms,
        "process_peak_rss_kib": peaks,
        "wall_ns": {
            "cut": cut - start,
            "context": built - cut,
            "solve_including_cached_final": solved - built,
            "fresh_final": end - before,
            "fixture_start_through_fresh_final": end - start,
        },
        "cpu_ns_fixture_start_through_fresh_final": cpu_ns,
        "cached_final_ms": run.final_ms,
        "fresh_final_steps_ns": diagnostics,
        "fresh_final_other_ns": end - before - sum(diagnostics.values()),
        "canonical_receipts_identical": True,
        "receipt_sha256": sha256(encoded).hexdigest(),
        "fresh_final_receipt": final,
    }


if __name__ == "__main__":
    result = json.loads(canonical_bytes(measure()))
    Path(__file__).with_name("volume.json").write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n"
    )
