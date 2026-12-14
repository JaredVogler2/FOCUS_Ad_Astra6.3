"""A/B the timing of transfer calculations in the synthetic start sweep."""

import gc
import json
import os
import resource
import subprocess
import sys
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from types import CodeType, FunctionType
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine.benchmark import _hardware, _peak_rss_kib
from focus.engine.max.optimizer import slots, sweep_trial
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..crew_next.compare import state
from ..horizon.parallel import verify
from ..rank_next.compare import SPEC

BASE = "50484ad7337ff02cf6401aa162d19afdee7bece3"
ROOT = Path(__file__).resolve().parents[3]
FILE = "focus/engine/max/optimizer/slots.py"
LIMIT = 1 << 30
ORDER = ("before", "after", "after", "before")


def controls():
    """Change only the start-range generator. Both arms use today's planner and ledger."""
    source = subprocess.check_output(["git", "show", f"{BASE}:focus-app/{FILE}"], cwd=ROOT)
    module = compile(source, "baseline_slots", "exec")
    (free,) = (c for c in module.co_consts if isinstance(c, CodeType) and c.co_name == "_free")
    return {"before": FunctionType(free, vars(slots)), "after": slots._free}, {
        "base": BASE,
        "before_sha256": sha256(source).hexdigest(),
        "after_sha256": sha256((ROOT / FILE).read_bytes()).hexdigest(),
        "driver_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }


def profile(ctx, kernel, free):
    """Compare every emitted gap and count transfer probes outside the timer."""
    counts, trace = Counter(), sha256()
    transfer = slots.transfer_interval

    def measured(*args):
        counts["transfers"] += 1
        return transfer(*args)

    def observed(ledger, person, shift, phase, first, stop):
        ranges = tuple(free(ledger, person, shift, phase, first, stop))
        counts["walks"] += 1
        counts["gaps"] += len(ranges)
        trace.update(repr((person, shift.id, phase.id, first, stop, ranges)).encode() + b"\n")
        return ranges

    with (
        patch.object(slots, "_free", observed),
        patch.object(slots, "transfer_interval", measured),
        sweep_trial.enabled(kernel) as trial,
    ):
        result = Decoder(ctx, PriorityState().priority(ctx)).run()
    assert not result.deferred and not result.ledger.problems
    native = trial.receipt()
    assert native["used"] == "native" and native["fallbacks"] == 0
    return state(result), {**counts, "trace_sha256": trace.hexdigest(), "native": native}


def replay(snapshot, kernel, arms):
    ctx = EngineContext.build(snapshot, snapshot.policy, "FORECAST")
    control, profiles, samples = None, {}, []
    for arm, free in arms.items():
        facts, profiles[arm] = profile(ctx, kernel, free)
        if control is None:
            control = facts
        assert facts == control
        del facts
    before, after = profiles.values()
    assert before["transfers"] > after["transfers"]
    assert before == {**after, "transfers": before["transfers"]}
    for arm in ORDER * 3:
        decoder = Decoder(ctx, PriorityState().priority(ctx))
        gc.collect()
        with patch.object(slots, "_free", arms[arm]), sweep_trial.enabled(kernel) as trial:
            cpu, wall = process_time_ns(), perf_counter_ns()
            result = decoder.run()
            sample = {
                "arm": arm,
                "cpu_ns": process_time_ns() - cpu,
                "wall_ns": perf_counter_ns() - wall,
            }
        assert state(result) == control and trial.receipt() == profiles[arm]["native"]
        samples.append(sample)
        print(sample, file=sys.stderr, flush=True)
        del result, decoder
    return {
        "state_sha256": content_sha256(control, stream=True),
        "placements": len(control["placements"]),
        "profile": profiles,
        "samples": samples,
        "median_ns": {
            arm: {
                key: int(median(s[key] for s in samples if s["arm"] == arm))
                for key in ("cpu_ns", "wall_ns")
            }
            for arm in arms
        },
    }


def paired(snapshot, kernel, arms, seed):
    """Verify both independent PATH gates, economic winners and complete FINAL checks."""
    plans = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        results = {}
        for arm, free in arms.items():
            gc.collect()
            ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
            with patch.object(slots, "_free", free), sweep_trial.enabled(kernel) as trial:
                run, plan, proof = solve(
                    ctx, clock=lambda: 0, max_moves=0, max_repairs=0, solver_enabled=False, seed=seed
                )
            native = trial.receipt()
            assert native["used"] == "native" and native["fallbacks"] == 0
            results[arm] = {
                "plan": verify(snapshot, purpose, run, plan, proof),
                "native": native,
                "economic_weights": content_sha256(tuple(run.weights[k] for k in sorted(run.weights))),
            }
            print(purpose, arm, "checked", file=sys.stderr, flush=True)
            del ctx, run, plan, proof
        assert results["before"] == results["after"]
        plans[purpose] = results["after"]
    return plans


def main():
    assert __debug__ and os.environ["PYTHONHASHSEED"] == "42"
    assert len(os.sched_getaffinity(0)) == 1
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    gc.set_threshold(70000, 10, 10)
    kernel = _trial_kernel()
    assert kernel is not None
    arms, source = controls()
    cases = {}
    specs = {
        "dense": dict(SPEC, aircraft=3, team_count=1, baseline_tasks=1250, rework_tasks=750),
        "staggered": dict(
            SPEC,
            aircraft=50,
            team_count=3,
            baseline_tasks=32,
            rework_tasks=20,
            horizon_days=90,
            release_lead_days=30,
            open_rework_percent=30,
            seed=2601028,
        ),
    }
    for label, spec in specs.items():
        with TemporaryDirectory() as tmp:
            snapshot = build_snapshot(_read_and_admit(build_fleet(FleetSpec(**spec)), Path(tmp)))
        assert snapshot.namespace == "FIXTURE"
        cases[label] = {
            "spec": spec,
            "fleet": fleet_counts(snapshot),
            "snapshot": snapshot.id,
            "policy_sha256": snapshot.policy.semantic_sha,
        }
        if label == "dense":
            cases[label]["forecast"] = replay(snapshot, kernel, arms)
        else:
            cases[label]["checked"] = paired(snapshot, kernel, arms, spec["seed"])
        del snapshot
        gc.collect()
    return {
        "synthetic": True,
        "hashseed": 42,
        "address_space_limit": LIMIT,
        "hardware": _hardware(),
        "source": source,
        "cases": cases,
        "peak_rss_kib": _peak_rss_kib(),
    }


if __name__ == "__main__":
    print(json.dumps(json.loads(canonical_bytes(main())), indent=2, sort_keys=True))
