"""One synthetic aircraft with the owner's full upper-bound inventory and the actual scheduler."""

import argparse
import resource
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.simulation.position_trial import load_position_cut
from focus.simulation.production_workload import WorkloadProfile


def run(root, size, baseline, rework, pct, network="interwoven"):
    start = perf_counter_ns()
    timings = {}
    profile = WorkloadProfile(
        baseline_tasks=baseline, rework_tasks=rework, open_rework_percent=pct, network=network
    )
    snap = load_position_cut(root, size, profile=profile, timings=timings)
    acquired = perf_counter_ns()
    ctx = EngineContext.build(snap, snap.policy, "EXECUTABLE")
    init = perf_counter_ns()
    optimizer, plan, receipt = solve(
        ctx, budget_seconds=180, max_moves=0, max_repairs=0, solver_enabled=False
    )
    end = perf_counter_ns()
    assert len(plan.dispositions) == size * (baseline + rework)
    assert len(plan.aircraft_outcomes) == size and receipt.valid and not receipt.required_skips
    assert not receipt.violations and not optimizer.validator_rejections
    assert plan.receipt["objective"]["rate_known"] == size
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    raw = strict_loads(snap.payload.raw)
    return {
        "scope": "SYNTHETIC_POSITION_EXECUTABLE_NO_PUBLICATION",
        "aircraft": size,
        "profile": profile.parameters(),
        "snapshot_id": snap.id,
        "counts": snap.counts,
        "phases": len(ctx.phases),
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "crew": len({c.person for a in plan.assignments for c in a.crew}),
        "disposition_counts": plan.receipt["disposition_counts"],
        "objective": plan.receipt["objective"],
        "blocked_by_reason": Counter(
            (row["reason"] or "").partition(":")[0] for row in plan.dispositions if row["reason"]
        ),
        "decision_digest": plan.receipt["decision_digest"],
        "gaps": snap.gaps_summary,
        "timings_ms": {
            **timings,
            "source": (acquired - start) // 1000000,
            "engine_context": (init - acquired) // 1000000,
            "solve": (end - init) // 1000000,
            "total": (end - start) // 1000000,
            "final": optimizer.final_ms,
            "assembly": optimizer.assembly_ms,
        },
        "snapshot_bytes": len(snap.payload.raw),
        "candidate_bytes": len(canonical_bytes(plan)),
        "section_bytes": {k: len(canonical_bytes(v)) for k, v in raw["sections"].items()},
        "stages": optimizer.stages,
        "stop": optimizer.stop_reason,
        "validation": receipt,
        "peak_rss_kib": peak,
        "peak_rss_kib_including_size_audit": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aircraft", type=int, default=1)
    parser.add_argument("--baseline", type=int, default=4500)
    parser.add_argument("--rework", type=int, default=3000)
    parser.add_argument("--open-percent", type=int, default=30)
    parser.add_argument("--network", choices=("interwoven", "stress"), default="interwoven")
    args = parser.parse_args()
    with TemporaryDirectory() as directory:
        print(
            canonical_bytes(
                run(
                    Path(directory),
                    args.aircraft,
                    args.baseline,
                    args.rework,
                    args.open_percent,
                    args.network,
                )
            ).decode()
        )
