"""Compare both complete Python plans against the pre-filter start sweep.

Run from focus-app with PYTHONHASHSEED=42 and the repository history present.
No external inputs, published heads, elapsed-time stopping or solver probes.
"""

import gc
import json
import os
import resource
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_chunks
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.validation.plan import REQUIRED_CHECKS

from .compare import BASE, baseline

fixture = import_module("evidence.30.placement.compare")


def compare(snapshot, purpose, versions):
    samples = []
    expected = None
    for label, sweep in versions:
        gc.collect()
        with patch.object(slots, "_possible", sweep):
            cpu, wall = process_time_ns(), monotonic_ns()
            ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
            run, plan, proof = solve(
                ctx, clock=lambda: 0, seed=fixture.SEED, max_moves=0, solver_enabled=False
            )
            elapsed = {
                "cpu_ms": (process_time_ns() - cpu) / 1e6,
                "elapsed_ms": (monotonic_ns() - wall) / 1e6,
            }
        if not (
            proof.kind == "FINAL"
            and proof.plan_sha == plan.sha
            and proof.valid
            and not proof.required_skips
            and not proof.violations
            and not run.validator_rejections
            and len(plan.dispositions) == len(snapshot.census.jobs)
            and all(
                proof.coverage[k].required and proof.coverage[k].status in ("CHECKED", "VACUOUS")
                for k in REQUIRED_CHECKS
            )
        ):
            raise RuntimeError("Validation or inventory mismatch")
        digest = sha256()
        for chunk in canonical_chunks((plan, proof, run.accepted_moves, tuple(run.retained))):
            digest.update(chunk)
        record = {
            "decision_sha": plan.receipt["decision_digest"],
            "record_sha": digest.hexdigest(),
            "assignments": len(plan.assignments),
            "dispositions": len(plan.dispositions),
            "required_skips": proof.required_skips,
            "violations": len(proof.violations),
            "checks": dict(proof.check_counts),
            "validated": run.validated,
        }
        if expected is not None and record != expected:
            raise RuntimeError("Unequal plans or proofs")
        expected = record
        samples.append({"sweep": label, **elapsed})
        del ctx, run, plan, proof
    return {"purpose": purpose, "equal": True, "record": expected, "samples": samples}


def main():
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (1024 << 20, 1024 << 20))
    old, previous_sha = baseline()
    snapshot = fixture.cut()
    # Only the necessary-condition start generator varies. Use a fresh cache
    # in each solve, and hold every other surface constant across the pair.
    versions = [("previous", old._possible), ("current", slots._possible)]
    report = {
        "base": BASE,
        "before_sha": previous_sha,
        "after_sha": sha256(Path(slots.__file__).read_bytes()).hexdigest(),
        "scope": "Two 7500-job synthetic lines, shared team, Python full solve and FINAL only",
        "snapshot": snapshot.id,
        "seed": fixture.SEED,
        "max_moves": 0,
        "solver": False,
        "plans": [],
    }
    for purpose in ("EXECUTABLE", "FORECAST"):
        report["plans"].append(compare(snapshot, purpose, versions))
        versions.reverse()
    report["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
