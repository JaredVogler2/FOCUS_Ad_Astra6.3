"""Compare integrated slot reuse with the unmodified search on one synthetic D-38 cut."""

import platform
import resource
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256
from focus.engine.max.optimizer import greedy, orchestrator, slots
from focus.engine.model import EngineContext
from focus.simulation.position_trial import load_position_cut
from focus.simulation.production_workload import WorkloadProfile


def run_case(snapshot, limit):
    ctx = EngineContext.from_snapshot(snapshot)
    original = greedy.Decoder.run
    passes, decoder_ms = [], []

    def measured(decoder):
        start = perf_counter_ns()
        result = original(decoder)
        decoder_ms.append((perf_counter_ns() - start) // 1_000_000)
        fingerprint = content_sha256(
            [
                result.placements,
                result.deferred,
                result.satisfied,
                result.milestones,
                result.waits,
                result.ledger.all_items(),
                result.commitment_results,
                result.attempts,
            ]
        )
        passes.append({"digest": fingerprint, "attempts": result.attempts})
        return result

    # Zero selects the original filter functions and bypasses all memo tables.
    with patch.object(slots, "_REUSE_LIMIT", limit), patch.object(greedy.Decoder, "run", measured):
        start = perf_counter_ns()
        cpu = process_time_ns()
        run, plan, receipt = orchestrator.solve(
            ctx, budget_seconds=180, max_moves=0, max_repairs=0, solver_enabled=False
        )
        solve_ms = (perf_counter_ns() - start) // 1_000_000
        cpu_ms = (process_time_ns() - cpu) // 1_000_000

    assert len(passes) == 2 and not run.validator_rejections
    assert receipt.valid and not receipt.required_skips and not receipt.violations
    assert len(plan.dispositions) == 7500
    decisions = {
        "passes": passes,
        "decision_digest": plan.receipt["decision_digest"],
        "inventory": plan.receipt["disposition_counts"],
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "checks": receipt.check_counts,
        "valid": receipt.valid,
        "required_skips": receipt.required_skips,
        "violations": len(receipt.violations),
        "stop": run.stop_reason,
    }
    return {
        "entries_per_table": limit,
        "decode_ms": decoder_ms,
        "solve_ms": solve_ms,
        "solve_cpu_ms": cpu_ms,
        "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "decisions": decisions,
    }


def main():
    timings = {}
    profile = WorkloadProfile(
        baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
    )
    modules = {
        module.__name__: sha256(Path(module.__file__).read_bytes()).hexdigest()
        for module in (slots, greedy, orchestrator)
    }
    with TemporaryDirectory() as root:
        snapshot = load_position_cut(Path(root), 1, profile=profile, timings=timings)
    variants = [run_case(snapshot, limit) for limit in (0, slots._REUSE_LIMIT)]
    assert variants[0]["decisions"] == variants[1]["decisions"]
    print(
        canonical_bytes(
            {
                "scope": "SYNTHETIC_D38_ONE_AIRCRAFT_EXECUTABLE_NO_PUBLICATION",
                "python": platform.python_version(),
                "module_sha256": modules,
                "profile": profile.parameters(),
                "snapshot": snapshot.id,
                "policy_sha": snapshot.policy.content_sha,
                "load_ms": timings,
                "cases": variants,
            }
        ).decode()
    )


if __name__ == "__main__":
    main()
