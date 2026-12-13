"""Isolate the necessary-condition start generator. See README.md for invocation."""

import gc
import json
import os
import resource
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import median
from types import FunctionType
from unittest.mock import patch

from focus.config import load_settings
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from focus.simulation.benchmark_receipts import provenance

cases = import_module("evidence.30.saturated.compare")
geometry = import_module("evidence.30.free_geometry.compare")
plans = import_module("evidence.30.saturated.plans")
BASE = "a37794787c3723b256adccc943a757b2da1b085b"
FILES = (
    *geometry.FILES,
    "evidence/30/saturated/plans.py",
    "evidence/30/placement/compare.py",
    "evidence/30/solve_next/compare.py",
)


def compare(pair, factory, *params):
    """Alternate order. Timed repetitions always start with a new ledger and cache."""
    result = {}
    for i in range(7):
        for label, method in pair[:: 1 if i % 2 == 0 else -1]:
            with patch.object(slots, "_possible", method):
                sample = factory(*params)
                gc.collect()
                if not i:
                    decision, calls = geometry.profiled(sample)
                    result[label] = {"free_calls": calls, "cpu_us": [], "elapsed_us": []}
                    if "crew_trace_sha" in decision:
                        trace = decision.pop("crew_trace_sha")
                        if result.setdefault("crew_trace_sha", trace) != trace:
                            raise RuntimeError("Crew probe mismatch")
                else:
                    (cpu, wall), decision = sample()
                    result[label]["cpu_us"].append(cpu // 1000)
                    result[label]["elapsed_us"].append(wall // 1000)
            if result.setdefault("decision", decision) != decision:
                raise RuntimeError("Start, crew or ledger mismatch")
    for label, _ in pair:
        for clock in ("cpu_us", "elapsed_us"):
            result[label]["median_" + clock] = median(result[label][clock])
    return result


def main():
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (1024 << 20, 1024 << 20))
    with patch.object(cases, "BASE", BASE):
        old, digest = cases.baseline()
    # Both sweeps must recognize the same _SlotReuse type for saturated crews.
    previous = FunctionType(old._possible.__code__, vars(slots), argdefs=old._possible.__defaults__)
    pair = (("previous", previous), ("mask", slots._possible))
    policy = load_policy_set(load_settings({})).planning
    data = {
        **provenance(),
        "scope": "Synthetic SlotSearch and two shared-team Python plans only",
        "base": BASE,
        "control_slots_sha": digest,
        "policy_sha": policy.semantic_sha,
        "source_sha256": {f: sha256(Path(f).read_bytes()).hexdigest() for f in FILES},
        "changing_seed": geometry.SEED,
        "fixed": [],
        "plan_seed": plans.fixture.SEED,
        "max_moves": 0,
        "solver": False,
    }
    for size, cap, active, packed in (
        (10, 8, 0, 0),
        (30, 25, 0, 0),
        (10, 8, 8, 0),
        (10, 8, 8, 6),
        (10, 8, 8, 8),
    ):
        with patch.multiple(cases, PEOPLE=tuple(f"P{i:02d}" for i in range(size)), CAP=cap):
            data["fixed"].append(
                {
                    "people": size,
                    "cap": cap,
                    "active": active,
                    "packed": packed,
                    **compare(pair, geometry.fixed, policy, active, packed),
                }
            )
    data["changing"] = [compare(pair, geometry.changing, policy, n) for n in (50, 200, 1000)]
    snapshot = plans.fixture.cut()
    data["snapshot"] = snapshot.id
    data["plans"] = [
        plans.compare(snapshot, "EXECUTABLE", pair),
        plans.compare(snapshot, "FORECAST", pair[::-1]),
    ]
    data["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(data, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
