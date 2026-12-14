"""Compare the 142c065 ready reserve on a single admitted cut."""

import gc
import json
import os
import resource
import sys
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, content_sha256
from focus.data.fullscale_fixture import FleetSpec, build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine import frontier, model
from focus.engine.benchmark import _hardware, _peak_rss_kib
from focus.engine.max.optimizer import greedy, sweep_trial
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..crew_next.compare import state
from ..horizon.parallel import verify

BASE = {"frontier.py": "61f92cdac334120595cfadaf7bbf105b8ab67f5f07829a165e8ed2e5de4af305"}
ARMS = ("before", "after")
SPEC = {
    "aircraft": 50,
    "team_count": 30,
    "baseline_tasks": 128,
    "rework_tasks": 80,
    "open_rework_percent": 30,
    "horizon_days": 90,
    "release_lead_days": 30,
    "etrac_dates": "complete",
    "cs722_profile": True,
    "rework_weights": (1, 1, 4, 4),
    "seed": 2601027,
}


def fingerprint(path):
    return sha256(path.read_bytes()).hexdigest()


def reference(folder):
    path = folder / "frontier.py"
    assert fingerprint(path) == BASE[path.name]
    spec = spec_from_file_location("previous_frontier", path)
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.ReadyReserve


@contextmanager
def arm_context(reserve, kernel):
    with patch.object(model, "ReadyReserve", reserve), sweep_trial.enabled(kernel) as trial:
        yield trial
    assert trial.calls["rust"] > 0 and not trial.receipt()["fallbacks"]


def profile(ctx, decoder):
    stats = Counter()
    ready = ctx._ready
    adjust = ready._adjust
    holders = ready._holders

    def observed(*args):
        stats["adjustments"] += 1
        return adjust(*args)

    def checked(*args):
        stats["proof_reads"] += 1
        return holders(*args)

    with patch.object(ready, "_adjust", observed), patch.object(ready, "_holders", checked):
        result = decoder.run()
    return result, stats


def decoder_study(snapshot, versions, kernel):
    samples, counts, expected = [], {}, None
    for arm in ARMS + (ARMS + ARMS[::-1]) * 3:
        with arm_context(versions[arm], kernel) as trial:
            ctx = EngineContext.build(snapshot, snapshot.policy, "FORECAST")
            decoder = greedy.Decoder(ctx, PriorityState().priority(ctx))
            gc.collect()
            if arm not in counts:
                result, counts[arm] = profile(ctx, decoder)
            else:
                cpu, wall = process_time_ns(), monotonic_ns()
                result = decoder.run()
                samples.append(
                    {"arm": arm, "cpu_ns": process_time_ns() - cpu, "wall_ns": monotonic_ns() - wall}
                )
            assert not result.deferred and not result.ledger.problems
            actual = state(result)
            if expected is None:
                expected = actual
                usage = trial.receipt()
            assert expected == actual and usage == trial.receipt()
            del result, actual, decoder, ctx
    assert counts["before"]["proof_reads"] == counts["after"]["proof_reads"]
    assert counts["before"]["adjustments"] > counts["after"]["adjustments"]
    medians = {
        arm: {k: median(s[k] for s in samples if s["arm"] == arm) for k in ("cpu_ns", "wall_ns")}
        for arm in ARMS
    }
    print("placements", counts, medians, file=sys.stderr, flush=True)
    return {
        "samples": samples,
        "medians": medians,
        "counts": counts,
        "attempts": expected["attempts"],
        "bookings": len(expected["bookings"]),
        "state_sha": content_sha256(expected, stream=True),
        "usage": usage,
    }


def paired(snapshot, versions, kernel, purpose):
    runs, samples = {}, []
    for arm in ARMS if purpose == "EXECUTABLE" else ARMS[::-1]:
        with arm_context(versions[arm], kernel) as trial:
            gc.collect()
            cpu, wall = process_time_ns(), monotonic_ns()
            ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
            run, plan, proof = solve(
                ctx,
                clock=lambda: 0,
                solver_enabled=False,
                max_moves=0,
                max_repairs=0,
                seed=SPEC["seed"],
            )
            sample = {"arm": arm, "cpu_ns": process_time_ns() - cpu, "wall_ns": monotonic_ns() - wall}
            facts = verify(snapshot, purpose, run, plan, proof)
            runs[arm] = {"facts": json.loads(canonical_bytes(facts)), "usage": trial.receipt()}
            print(purpose, sample, file=sys.stderr, flush=True)
            samples.append(sample)
            del run, plan, proof, ctx
    assert runs["before"] == runs["after"]
    return {"samples": samples, "matched": runs["after"]}


def main():
    if not __debug__ or os.getenv("PYTHONHASHSEED") != "42":
        raise ValueError("Enable assertions and use PYTHONHASHSEED=42")
    limit = 1320 << 20
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    versions = {"before": reference(Path(sys.argv[1])), "after": frontier.ReadyReserve}
    after = {p: fingerprint(Path(frontier.__file__).parent / p) for p in BASE}
    kernel = _trial_kernel()
    assert kernel is not None
    with TemporaryDirectory() as root:
        snapshot = build_snapshot(_read_and_admit(build_fleet(FleetSpec(**SPEC)), Path(root)))
        assert snapshot.namespace == "FIXTURE" and len(snapshot.census.lines) == 50
        report = {
            "synthetic": True,
            "base": "142c065",
            "before": BASE,
            "after": after,
            "driver_sha": fingerprint(Path(__file__)),
            "snapshot": snapshot.id,
            "policy": snapshot.policy.semantic_sha,
            "spec": SPEC,
            "fleet": fleet_counts(snapshot),
            "decoder": decoder_study(snapshot, versions, kernel),
            "solves": {p: paired(snapshot, versions, kernel, p) for p in ("EXECUTABLE", "FORECAST")},
            "peak_rss_kib": _peak_rss_kib(),
            "hardware": _hardware(),
            "address_limit": limit,
            "hashseed": 42,
        }
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
