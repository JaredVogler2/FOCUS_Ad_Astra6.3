"""A146 exact trial of the optional interval sweep. Synthetic fixed clock, no publication."""

from __future__ import annotations

import gc
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

import focus_native

from focus.codec import canonical_bytes, content_sha256
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import PROTOCOL
from focus.simulation.benchmark import load_production_cut
from focus.simulation.benchmark_receipts import provenance
from focus.simulation.scheduler_benchmark import load_cut
from focus.validation.plan import REQUIRED_CHECKS
from tests.native.test_sweep import SweepTrial
from tests.unit.test_engine_context import snapshot as demo

SEED = 2601027


def report(**kwargs):
    print(canonical_bytes(kwargs).decode(), flush=True)


def compare(name, snapshot, purpose, moves):
    # Wall time never changes a candidate hash or determines the last search
    # move in this isolated differential test. Independent timings stay outside it.
    expected = None
    elapsed = []
    trial = SweepTrial(focus_native)
    for use in (False, True):
        start = perf_counter_ns()
        with patch.object(slots, "_possible", trial.possible if use else slots._possible):
            ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
            run, plan, proof = solve(
                ctx, clock=lambda: 0, seed=SEED, max_moves=moves, solver_enabled=False
            )
        elapsed.append((perf_counter_ns() - start) // 1_000_000)
        assert proof.valid and proof.required_skips == 0 and not proof.violations
        assert proof.kind == "FINAL" and proof.plan_sha == plan.sha
        assert all(
            proof.coverage[group].required and proof.coverage[group].status in ("CHECKED", "VACUOUS")
            for group in REQUIRED_CHECKS
        )
        assert run.moves == moves and not run.validator_rejections
        assert len(plan.dispositions) == len(snapshot.census.jobs)
        # Compare complete candidate bytes, every retained independent path proof,
        # the accepted move sequence, and the final validation receipt.
        actual = canonical_bytes((plan, proof, run.accepted_moves, tuple(run.retained)))
        if use:
            assert actual == expected, (name, purpose, "PLAN_PARITY_FAILURE")
            assert trial.calls["rust"] > 0, (name, purpose, "NO_RUST_CALLS")
            report(
                case=name,
                purpose=purpose,
                snapshot_id=snapshot.id,
                policy=snapshot.policy_id,
                jobs=len(plan.dispositions),
                assignments=len(plan.assignments),
                moves=run.moves,
                accepted=run.accepted_moves,
                checked=run.validated,
                paths=len(run.retained),
                plan_id=plan.id,
                proof_id=proof.id,
                checks=proof.check_counts,
                required_skips=proof.required_skips,
                violations=len(proof.violations),
                decision_sha=plan.receipt["decision_digest"],
                outcomes_sha=content_sha256(plan.aircraft_outcomes),
                payload_bytes=len(actual),
                payload_sha=sha256(actual).hexdigest(),
                equal=True,
                calls=trial.calls,
                elapsed_python_trial_ms=elapsed,
            )
        else:
            expected = actual
        del run, plan, proof, ctx, actual
        gc.collect()


def main():
    assert focus_native.PROTOCOL == PROTOCOL == 3
    report(
        **provenance(),
        synthetic=True,
        trial="Rust candidate starts only, fixed search clock, Python ledger, no publication",
        script_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        binary_sha=sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
        seed=SEED,
    )
    for name, moves in (("demo", 20), ("template12", 0), ("production1", 0)):
        with TemporaryDirectory() as temp:
            path = Path(temp)
            if name == "demo":
                snapshot = demo.__wrapped__(SimpleNamespace(mktemp=lambda base: path / base))
            elif name == "template12":
                snapshot = load_cut(path, 12, SEED)
            else:
                snapshot = load_production_cut(path, 1, SEED, timings={})
            for purpose in ("EXECUTABLE", "FORECAST"):
                compare(name, snapshot, purpose, moves)
            del snapshot
            gc.collect()


if __name__ == "__main__":
    main()
