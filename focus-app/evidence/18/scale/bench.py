"""Run one Stage 18 template size per process. See README for reproduction."""

import argparse
import json
import platform
from collections import Counter
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.simulation.budget_study import PURPOSES, Fleet, study_cut
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS, validate

OPTIONS = {"max_moves": 0, "max_repairs": 0, "solver_enabled": False}


def peak_kib():
    return getrusage(RUSAGE_SELF).ru_maxrss


def measure(snap, purpose):
    paths = []
    shared = None

    def observe(snapshot, policy, candidate, **kwargs):
        nonlocal shared
        result = validate(snapshot, policy, candidate, **kwargs)
        if shared is None:
            shared = kwargs["inp"]
        if shared is None or kwargs["inp"] is not shared:
            raise ValueError("INPUT_NOT_REUSED")
        if result.kind == "PATH":
            if (
                not result.valid
                or result.required_skips
                or result.violations
                or result.candidate_id != candidate.id
                or set(result.coverage) != set(GATE_CHECKS)
                or any(not c.required or c.status != "CHECKED" for c in result.coverage.values())
            ):
                raise ValueError("INVALID_PATH", result)
            paths.append(
                {
                    "name": candidate.receipt["path"],
                    "candidate_id": candidate.id,
                    "validation_id": result.id,
                    "checked": len(result.coverage),
                    "violations": len(result.violations),
                    "required_skips": result.required_skips,
                }
            )
        return result

    with patch("focus.engine.max.optimizer.orchestrator.validate", new=observe):
        start = perf_counter_ns()
        ctx = EngineContext.from_snapshot(snap, purpose)
        built = perf_counter_ns()
        run, plan, original = solve(ctx, **OPTIONS)
        solved = perf_counter_ns()
    if len(paths) != run.validated or run.validated != 2 or run.validator_rejections:
        raise ValueError("UNEXPECTED_PATHS", paths, run.validator_rejections)

    rss = peak_kib()
    # No shared ValidationInput here. Include rebuilding all independent indexes.
    diagnostics = {}
    before = perf_counter_ns()
    replay = validate(snap, snap.policy, plan, kind="FINAL", purpose=purpose, diagnostics=diagnostics)
    elapsed = perf_counter_ns() - before
    replay_rss = peak_kib()
    encoded = canonical_bytes(replay)
    equal = encoded == canonical_bytes(original)
    if (
        not equal
        or replay.kind != "FINAL"
        or not replay.valid
        or replay.required_skips
        or replay.violations
        or replay.plan_sha != plan.sha
        or replay.candidate_id != plan.id
        or replay.snapshot_sha != snap.content_sha
        or replay.policy_sha != snap.policy.semantic_sha
        or set(replay.coverage) != set(REQUIRED_CHECKS)
        or any(
            not c.required or c.status == "SKIPPED" or (c.status == "VACUOUS" and not c.reason)
            for c in replay.coverage.values()
        )
        or len(plan.dispositions) != len(snap.census.jobs)
        or len(plan.aircraft_outcomes) != len(snap.census.lines)
        or plan.purpose != purpose
        or plan.snapshot_id != snap.id
    ):
        raise ValueError("UNVERIFIED_RESULT", equal, original, replay)
    completion = Counter(
        "known" if v.finish_minute is not None else "unknown" for v in run.best.completions.values()
    )
    if sum(completion.values()) != len(snap.census.lines):
        raise ValueError("INCOMPLETE_AIRCRAFT_OUTCOMES")
    return {
        "purpose": purpose,
        "candidate_id": plan.id,
        "validation_id": replay.id,
        "validator_version": replay.validator_version,
        "canonical_receipt_identical": equal,
        "canonical_receipt_sha256": sha256(encoded).hexdigest(),
        "context_ns": built - start,
        "solve_including_final_ns": solved - built,
        "solver_final_with_cached_input_ms": run.final_ms,
        "independent_final_ns": elapsed,
        "independent_final_steps_ns": diagnostics,
        "independent_final_other_ns": elapsed - sum(diagnostics.values()),
        "process_peak_after_solve_kib": rss,
        "process_peak_after_independent_final_kib": replay_rss,
        "assignments": len(plan.assignments),
        "duty_rows": len(plan.duties),
        "named_people": len({seat.person for a in plan.assignments for seat in a.crew}),
        "dispositions": Counter(d["disposition"] for d in plan.dispositions),
        "aircraft_completions": completion,
        "path_validations": run.validated,
        "path_receipts": paths,
        "input_reused_for_solve": True,
        "path_rejections": len(run.validator_rejections),
        "valid": replay.valid,
        "violations": len(replay.violations),
        "required_skips": replay.required_skips,
        "check_counts": dict(replay.check_counts),
        "check_status": {k: v.status for k, v in replay.coverage.items()},
        "check_notes": {k: v.reason for k, v in replay.coverage.items() if v.reason},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("aircraft", type=int, choices=(51, 100, 150))
    args = parser.parse_args()
    if platform.system() != "Linux":
        raise RuntimeError("Linux ru_maxrss reports KiB. Run in Linux for comparable memory.")
    if len(REQUIRED_CHECKS) != 15 or len(GATE_CHECKS) != 14:
        raise ValueError("REQUIRED_CHECKS_CHANGED")
    fleet = Fleet(f"scale_{args.aircraft}")
    start = perf_counter_ns()
    snap = study_cut(fleet, "owner")
    acquired = perf_counter_ns()
    cut_peak = peak_kib()
    trials = []
    for purpose in PURPOSES:
        row = measure(snap, purpose)
        trials.append(row)
        print(f"{fleet.name} {purpose} {row['independent_final_ns'] / 1e9:.3f} s FINAL", flush=True)
    evidence = {
        "subject": "Synthetic template validation, no publication or dispatch",
        "fleet": fleet.name,
        "seed": fleet.seed,
        "rates": "owner",
        "solve_options": OPTIONS,
        "required_checks": {"FINAL": REQUIRED_CHECKS, "PATH": GATE_CHECKS},
        "aircraft": len(snap.census.lines),
        "jobs": len(snap.census.jobs),
        "phases": len(snap.sections["phases"]),
        "edges": len(snap.sections["graph"].edges),
        "source_run_id": snap.source_run_id,
        "snapshot_id": snap.id,
        "policy_sha": snap.policy.semantic_sha,
        "cutoff": snap.cutoff.isoformat(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "fixture_acquire_admit_replay_ns": acquired - start,
        "process_peak_after_cut_kib": cut_peak,
        "process_peak_kib": peak_kib(),
        "trials": trials,
    }
    path = Path(__file__).with_name(f"{fleet.name}.json")
    path.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
