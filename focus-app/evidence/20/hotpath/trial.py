"""Compare whole-window qualification filtering against the original decoder."""

from __future__ import annotations

import argparse
import gc
import json
import os
import resource
from dataclasses import replace
from pathlib import Path
from sys import getsizeof, stderr
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
from focus.validation.plan import REQUIRED_CHECKS, validate


def reference(self, person, bundle, window, start, end):
    """A whole-window proof covers subintervals. A denial never rules out a shorter booking."""
    a, b = window
    if type(start) is not int or type(end) is not int or not a <= start < end <= b:
        return self.qualifies(person, bundle, start, end)
    key = person, bundle, a, b
    if key in self._qualified:
        return True
    if self.qualifies(person, bundle, a, b):
        if len(self._qualified) >= 32768:
            self._qualified.clear()
        self._qualified.add(key)
        return True
    return False if (start, end) == window else self.qualifies(person, bundle, start, end)


def load(root):
    cfg = replace(load_settings({}), role="app")
    assert cfg.mode == "fixture"
    policies = load_policy_set(cfg)
    metadata, journal = (
        ("run.json", "data") if (root / "run.json").exists() else ("receipt.json", "journal")
    )
    receipt = json.loads((root / metadata).read_text())
    store = FixtureStore(root / journal)
    snap = Snapshots(store).replay_scoped(
        receipt["scope"], receipt["snapshot_id"], Sources(store), settings=cfg, policies=policies
    )
    assert snap.source_run_id == receipt["run_id"]
    assert snap.counts["CensusJobs"] == 7500 and snap.counts["CensusAircraft"] == 1
    return snap, policies


def run(snap, policies, variant):
    ctx = EngineContext.from_snapshot(snap, "EXECUTABLE")
    impl = EngineContext.qualifies_within
    if variant == "reference":
        ctx._qualified = set()
        impl = reference
    timings = []
    original = orchestrator.MaxOptimizer.decode

    def measured(opt, *args, **kwargs):
        t = process_time_ns()
        result = original(opt, *args, **kwargs)
        elapsed = process_time_ns() - t
        counters = opt.ctx.eligibility._decision.cache_info()
        timings.append(
            {
                "cpu_ms": elapsed // 1_000_000,
                "proofs": len(opt.ctx._qualified),
                "proof_container_bytes": getsizeof(opt.ctx._qualified)
                + sum(map(getsizeof, opt.ctx._qualified)),
                "decision_cache_misses": counters.misses,
                "decision_cache_hits": counters.hits,
                "placed": len(result.placements),
                "deferred": len(result.deferred),
                "attempts": result.attempts,
            }
        )
        return result

    with (
        patch.object(EngineContext, "qualifies_within", impl),
        patch.object(orchestrator.MaxOptimizer, "decode", measured),
    ):
        w = perf_counter_ns()
        c = process_time_ns()
        # Fixed logical clock binds identical candidate receipts while real timings
        # come from external counters. No cancellations, moves or solver probes.
        run, plan, check = orchestrator.solve(
            ctx,
            max_moves=0,
            max_repairs=0,
            solver_enabled=False,
            clock=lambda: 0,
            grading_policy=policies.grading,
        )
        cpu = process_time_ns() - c
        wall = perf_counter_ns() - w
    assert check.valid and check.kind == "FINAL" and not check.required_skips and not check.violations
    assert all(check.coverage[k].status in ("CHECKED", "VACUOUS") for k in REQUIRED_CHECKS)
    assert all(
        r.valid and r.kind == "PATH" and not r.violations and not r.required_skips
        for _, r in run.retained
    )
    assert len(plan.dispositions) == 7500
    assert len(timings) == 2
    assert run.validated == 2 and not run.validator_rejections
    fresh = validate(
        snap, ctx.policy, plan, purpose="EXECUTABLE", kind="FINAL", required=REQUIRED_CHECKS
    )
    assert fresh == check
    assert orchestrator.decision_digest(plan) == plan.receipt["decision_digest"]
    return {
        "method": variant,
        "solve_cpu_ms": cpu // 1_000_000,
        "solve_wall_ms": wall // 1_000_000,
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "decode": timings,
        "candidate": plan.id,
        "decision": plan.receipt["decision_digest"],
        "retained": [p.id for p, _ in run.retained],
        "final": check.id,
        "assignments": len(plan.assignments),
        "duties": len(plan.duties),
        "inventory": dict(plan.receipt["disposition_counts"]),
        "fresh_validation_equal": fresh == check,
        "people": len({s.person for a in plan.assignments for s in a.crew}),
        "validated": run.validated,
        "rejections": len(run.validator_rejections),
        "checks": len(REQUIRED_CHECKS),
        "violations": len(check.violations),
        "required_skips": check.required_skips,
        "coverage": dict(sorted((k, v.status) for k, v in check.coverage.items())),
    }


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    resource.setrlimit(resource.RLIMIT_AS, (990_000_000, 990_000_000))
    os.nice(15)
    cores = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cores[len(cores) // 2]})
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("variants", nargs="+", choices=("filtered", "reference"))
    args = ap.parse_args()
    snap, policies = load(args.root)
    result = {"snapshot": snap.id, "source_sha": snap.source_manifest_sha, "variants": []}
    signature = None
    for method in args.variants:
        gc.collect()
        row = run(snap, policies, method)
        facts = {
            k: v
            for k, v in row.items()
            if k not in {"method", "solve_cpu_ms", "solve_wall_ms", "peak_kib", "decode"}
        }
        facts["passes"] = [(d["placed"], d["deferred"], d["attempts"]) for d in row["decode"]]
        assert signature is None or facts == signature, "PLANNING_PARITY_FAILURE"
        signature = facts
        result["variants"].append(row)
        print(method, row["solve_cpu_ms"], "CPU ms", file=stderr, flush=True)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
