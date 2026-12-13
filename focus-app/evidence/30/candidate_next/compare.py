"""Paired synthetic solves on a single dated, full-density line. No database or network."""

import gc
import json
import os
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from focus import plan_wire
from focus.codec import canonical_chunks
from focus.contracts.planning import CandidatePlan
from focus.data.fullscale_fixture import build_staggered_fixture
from focus.data.snapshot_builder import build_snapshot
from focus.engine import projections
from focus.engine.benchmark import _hardware, _peak_rss_kib
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext
from focus.simulation.benchmark_receipts import fleet_counts
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS
from tests.unit.test_fullscale_fixture import _read_and_admit

SEED = 2601027


def double_hash(**unsigned):
    # The previous producer first computed the wire SHA, then the constructor
    # recomputed it independently on normalized fields.
    digest = plan_wire.payload_hash(unsigned)
    return CandidatePlan(id="CND-" + digest, sha=digest, **unsigned)


def reproject(ctx, run, created_at, incumbent_id, *, _winner=None):
    # The original final producer repeated all work on the winning evaluation.
    return projections.build_candidate(ctx, run, created_at, incumbent_id)


def checked(candidate, proof, required):
    if (
        not proof.valid
        or proof.violations
        or proof.required_skips
        or proof.plan_sha != candidate.sha
        or proof.candidate_id != candidate.id
        or not all(
            proof.coverage[k].required and proof.coverage[k].status in ("CHECKED", "VACUOUS")
            for k in required
        )
    ):
        raise RuntimeError("Incomplete or invalid proof")


def sample(snapshot, purpose, control):
    gc.collect()
    with ExitStack() as stack:
        if control:
            stack.enter_context(patch.object(CandidatePlan, "_seal", staticmethod(double_hash)))
            stack.enter_context(patch.object(orchestrator, "build_candidate", reproject))
        cpu, wall = process_time_ns(), monotonic_ns()
        ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
        run, candidate, proof = orchestrator.solve(
            ctx,
            clock=lambda: 0,
            seed=SEED,
            max_moves=0,
            solver_enabled=False,
        )
        timing = {
            "control": control,
            "cpu_ms": (process_time_ns() - cpu) // 1_000_000,
            "elapsed_ms": (monotonic_ns() - wall) // 1_000_000,
            "assembly_ms": run.assembly_ms,
            "final_validation_ms": run.final_ms,
        }
    if (
        run.validator_rejections
        or run.validated != 2
        or len(candidate.dispositions) != len(snapshot.census.jobs)
    ):
        raise RuntimeError("Unexpected validation history or inventory")
    if (
        proof.kind != "FINAL"
        or projections.decision_digest(candidate) != candidate.receipt["decision_digest"]
    ):
        raise RuntimeError("Final decision mismatch")
    checked(candidate, proof, REQUIRED_CHECKS)
    for retained, path in run.retained:
        if path.kind != "PATH":
            raise RuntimeError("Expected PATH gate")
        checked(retained, path, GATE_CHECKS)
    digest = sha256()
    for chunk in canonical_chunks((candidate, proof, run.accepted_moves, tuple(run.retained))):
        digest.update(chunk)
    return timing, {
        "assignments": len(candidate.assignments),
        "duties": len(candidate.duties),
        "dispositions": len(candidate.dispositions),
        "validated_paths": run.validated,
        "retained": len(run.retained),
        "decision": candidate.receipt["decision_digest"],
        "candidate_sha": candidate.sha,
        "record_sha": digest.hexdigest(),
        "violations": len(proof.violations),
        "required_skips": proof.required_skips,
        "checks": dict(proof.check_counts),
    }


def main():
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    sources = [
        "focus/contracts/planning.py",
        "focus/engine/projections.py",
        "focus/engine/max/optimizer/orchestrator.py",
        "focus/engine/max/optimizer/greedy.py",
        "focus/engine/max/optimizer/slots.py",
        "focus/validation/plan.py",
        "focus/plan_wire.py",
        "evidence/30/candidate_next/compare.py",
    ]
    report = {
        "hardware": _hardware(),
        "source_sha256": {f: sha256(Path(f).read_bytes()).hexdigest() for f in sources},
        "synthetic": True,
        "seed": SEED,
        "max_moves": 0,
        "solver": False,
        "measurements": [],
    }
    with TemporaryDirectory() as temp:
        fleet = build_staggered_fixture(1, seed=SEED, etrac_dates="complete")
        snapshot = build_snapshot(_read_and_admit(fleet, Path(temp)))
    report.update(
        snapshot=snapshot.id, policy_sha=snapshot.policy.semantic_sha, fleet=fleet_counts(snapshot)
    )
    # Force small samples through the real large-fleet framing and strict wire limits.
    with patch.object(plan_wire, "MIN_JOBS", 1):
        report["encoding"] = plan_wire.CANDIDATE
        for purpose in ("FORECAST", "EXECUTABLE"):
            series = {"purpose": purpose, "pairs": []}
            for order in ((True, False), (False, True)):
                pair = []
                for control in order:
                    timing, record = sample(snapshot, purpose, control)
                    if series.setdefault("record", record) != record:
                        raise RuntimeError("Unequal decisions, records or proofs")
                    pair.append(timing)
                series["pairs"].append(pair)
            report["measurements"].append(series)
    report["peak_rss_kib"] = _peak_rss_kib()
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
