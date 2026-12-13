"""Acquire one dynamic fleet and verify the unchanged executable planning path."""

from __future__ import annotations

import argparse
import gc
import json
import os
import resource
from dataclasses import replace
from pathlib import Path
from sys import stderr
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
from focus.simulation.production_workload import WorkloadProfile
from focus.validation.plan import REQUIRED_CHECKS, validate

from .source import source

HERE = Path(__file__).resolve().parent
CAP = 2_800_000_000


def limits():
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    resource.setrlimit(resource.RLIMIT_AS, (CAP, CAP))
    if os.nice(0) < 15:
        os.nice(15 - os.nice(0))
    cores = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cores[len(cores) // 2]})


class Timings:
    def __init__(self):
        self.samples = {}
        self.reset()

    def reset(self):
        self.cpu = process_time_ns()
        self.wall = perf_counter_ns()

    def mark(self, label):
        result = {
            "wall_ms": (perf_counter_ns() - self.wall) // 1_000_000,
            "cpu_ms": (process_time_ns() - self.cpu) // 1_000_000,
            "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }
        print(label, result, file=stderr, flush=True)
        self.samples[label] = result
        self.reset()


def acquire(root, cfg, policies, profile, options, timer):
    fx = source(
        options["lines"],
        profile,
        policies.planning,
        rotate=options["rotate"],
        mechanics=options["mechanics"],
    )
    tag = "dynamic"
    request = AcquireRequest(
        "fixture",
        cfg.scope_key,
        fx.cutoff,
        content_sha256(("dynamic-v1", options, profile.parameters())),
        scenario=tag,
    )
    names = set(fx.datasets)
    assert len(names) == 45
    expected = {
        (r["LINE_NUMBER"], r["SOI"]): r["REMAINING_ELAPSED_MINUTES"]
        for r in fx.datasets["work_progress"]["rows"]
    }
    store = FixtureStore(root / "journal")
    reader = Sources(store, clock=FixedClock(fx.cutoff))
    snapshots = Snapshots(store)
    with TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp)
        directory = path / "fixtures" / "inputs" / tag
        fx.write(directory)
        input_bytes = sum(p.stat().st_size for p in directory.glob("*.json"))
        del fx
        gc.collect()
        deps = Dependencies(replace(cfg, app_root=path), policies, reader, snapshots)
        timer.mark("generate_and_write_fixture")
        result = acquire_admit(request, deps)
        timer.mark("acquire_admit")
        if result.outcome != "PROMOTED":
            raise ValueError("ACQUISITION_FAILED", result.reject_code, result.reject_detail)
    run = reader.read_run(result.run_id)
    assert (
        run.status == "COMPLETE" and len(run.datasets) == 46 and names <= {d.name for d in run.datasets}
    )
    snap = snapshots.replay_scoped(
        cfg.scope_key, result.snapshot_id, reader, settings=cfg, policies=policies
    )
    timer.mark("scoped_replay")
    assert snap.source_run_id == run.id and snap.id == result.snapshot_id and snap.source_manifest_sha
    print("snapshot", len(snap.payload.raw), snap.counts, snap.gaps_summary, file=stderr, flush=True)
    return (
        snap,
        expected,
        {
            "source_manifest_sha": snap.source_manifest_sha,
            "source_run_id": run.id,
            "snapshot_id": snap.id,
            "source_fixture_bytes": input_bytes,
            "v1_bytes": len(snap.payload.raw),
            "cutoff": snap.cutoff,
            "datasets": len(run.datasets),
            "policy_id": snap.policy_id,
        },
    )


def schedule(snap, policies, profile, expected, timer):
    ctx = EngineContext.from_snapshot(snap, "EXECUTABLE")
    run, plan, check = orchestrator.solve(
        ctx,
        max_moves=0,
        max_repairs=0,
        solver_enabled=False,
        seed=profile.seed,
        grading_policy=policies.grading,
    )
    timer.mark("engine_and_solve")
    assert run.validated and not run.validator_rejections
    assert all(
        c.valid and c.kind == "PATH" and not c.violations and not c.required_skips
        for _, c in run.retained
    )
    assert check.valid and check.kind == "FINAL" and not check.required_skips and not check.violations
    assert plan.purpose == "EXECUTABLE" and check.candidate_id == plan.id and check.plan_sha == plan.sha
    assert all(
        check.coverage[k].required and check.coverage[k].status in ("CHECKED", "VACUOUS")
        for k in REQUIRED_CHECKS
    )
    fresh = validate(
        snap, ctx.policy, plan, purpose="EXECUTABLE", kind="FINAL", required=REQUIRED_CHECKS
    )
    assert fresh == check
    assert orchestrator.decision_digest(plan) == plan.receipt["decision_digest"]
    timer.mark("independent_recheck")
    from .checks import audit

    result = audit(snap, ctx, plan, profile, expected)
    timer.mark("audit")
    return dict(
        candidate_id=plan.id,
        plan_sha=plan.sha,
        decision_digest=plan.receipt["decision_digest"],
        validated=run.validated,
        retained=[p.id for p, _ in run.retained],
        final=check.id,
        coverage={k: {"status": v.status, "reason": v.reason} for k, v in check.coverage.items()},
        violations=len(check.violations),
        required_skips=check.required_skips,
        rechecked=fresh == check,
        **result,
    )


def main():
    limits()
    parser = argparse.ArgumentParser()
    parser.add_argument("--lines", type=int, default=4)
    parser.add_argument("--density", choices=["reduced", "dense"], default="reduced")
    parser.add_argument("--mechanics", type=int, default=8, help="Synthetic roster per team and shift")
    parser.add_argument("--rotate", type=int, default=0, choices=(0, 1))
    args = parser.parse_args()
    b, r = (4500, 3000) if args.density == "dense" else (60, 40)
    if (b + r) * args.lines > 30000:
        parser.error("joined V1 experiment limited to 30000 jobs")
    profile = WorkloadProfile(baseline_tasks=b, rework_tasks=r, open_rework_percent=100)
    cfg = replace(load_settings({}), role="app")
    assert cfg.mode == "fixture"
    policies = load_policy_set(cfg)
    (HERE / "tmp").mkdir(exist_ok=True)
    with TemporaryDirectory(dir=HERE / "tmp") as tmp:
        timer = Timings()
        snap, expected, cut = acquire(Path(tmp), cfg, policies, profile, vars(args), timer)
        result = schedule(snap, policies, profile, expected, timer)
    payload = {
        "synthetic": True,
        "options": vars(args),
        "workload": profile.parameters(),
        "source": cut,
        "result": result,
        "timing": timer.samples,
        "address_space_limit_bytes": CAP,
    }
    print(json.dumps(json.loads(canonical_bytes(payload)), indent=2))


if __name__ == "__main__":
    main()
