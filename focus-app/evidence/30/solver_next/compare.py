"""Compare the 34efed7 slot search and native sweep adapter on a single admitted cut."""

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
from focus.engine.benchmark import _hardware, _peak_rss_kib
from focus.engine.max.optimizer import greedy, slots, sweep_trial
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import fleet_counts
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..crew_next.compare import state
from ..horizon.parallel import verify

BASE = {
    "slots.py": "6415d94283a0a17a3b15d39683ec3f86bbce74443ae44bc7888ac2cdae00d288",
    "sweep_trial.py": "07e8e6da9d8f10e42791576e63cff0f7a3a2f30f610b091aafdfdeae3fdba7f4",
}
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
    modules = []
    for file, expected in BASE.items():
        path = folder / file
        assert fingerprint(path) == expected
        spec = spec_from_file_location("original_" + path.stem, path)
        module = module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        modules.append(module)
    return modules[0], modules[1]._Trial.attempt


@contextmanager
def arm_context(pair, kernel):
    module, sweep = pair
    with (
        patch.object(greedy, "SlotSearch", module.SlotSearch),
        patch.object(sweep_trial._Trial, "attempt", sweep),
        sweep_trial.enabled(kernel) as trial,
    ):
        yield trial
    assert trial.calls["rust"] > 0 and not trial.receipt()["fallbacks"]


def profile(ctx, decoder):
    stats = Counter()
    eligibility = ctx.eligibility
    intervals = eligibility.bundle_intervals
    attempt = sweep_trial.current.get()
    sweep = attempt._sweep

    def counts(*args):
        stats["bundle_intervals"] += 1
        return intervals(*args)

    def submitted(bounds, windows, members):
        stats["sweeps"] += 1
        stats["members"] += len(members)
        return sweep(bounds, windows, members)

    with (
        patch.object(eligibility, "bundle_intervals", counts),
        patch.object(attempt, "_sweep", submitted),
    ):
        result = decoder.run()
    return result, stats


def decoder_study(snapshot, versions, kernel):
    samples, counts, expected = [], {}, None
    for arm in ARMS + (ARMS + ARMS[::-1]) * 2:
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
    assert counts["before"]["sweeps"] == counts["after"]["sweeps"]
    for field in ("members", "bundle_intervals"):
        assert counts["before"][field] > counts["after"][field]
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
    versions = {"before": reference(Path(sys.argv[1])), "after": (slots, sweep_trial._Trial.attempt)}
    after = {p: fingerprint(Path(slots.__file__).parent / p) for p in BASE}
    kernel = _trial_kernel()
    assert kernel is not None
    with TemporaryDirectory() as root:
        snapshot = build_snapshot(_read_and_admit(build_fleet(FleetSpec(**SPEC)), Path(root)))
        assert snapshot.namespace == "FIXTURE" and len(snapshot.census.lines) == 50
        report = {
            "synthetic": True,
            "base": "34efed7",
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
