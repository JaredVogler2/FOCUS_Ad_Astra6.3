"""Measure six untimed-setup production-shaped decoder pairs with isolated sweep calls."""

import gc
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

import focus_native

from focus.codec import content_sha256
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.max.optimizer.neighborhoods import PriorityState
from focus.engine.model import EngineContext
from focus.simulation.benchmark import load_production_cut
from focus.simulation.benchmark_receipts import provenance
from tests.native.test_sweep import SweepTrial


def measure(snapshot, purpose):
    cases = []
    expected = None
    for pair in range(3):
        for use in (0, 1) if pair % 2 == 0 else (1, 0):
            trial = SweepTrial(focus_native)
            calls = Counter()
            method = trial.possible if use else slots._possible

            def timed(*args, method=method, calls=calls, **kwargs):
                # Time iteration only. Avoid including crew selection while
                # suspended at a yielded start.
                calls["invoked"] += 1
                iterator = method(*args, **kwargs)
                while True:
                    before = process_time_ns()
                    value = next(iterator, None)
                    calls["generator_cpu_ns"] += process_time_ns() - before
                    if value is None:
                        return
                    calls["starts"] += 1
                    yield value

            ctx = EngineContext.from_snapshot(snapshot, purpose)
            decoder = Decoder(ctx, PriorityState().priority(ctx))
            gc.collect()
            with patch.object(slots, "_possible", timed):
                wall = monotonic_ns()
                start = process_time_ns()
                result = decoder.run()
                cpu_ms = (process_time_ns() - start) // 1000000
                wall_ms = (monotonic_ns() - wall) // 1000000
            proof = content_sha256(
                (
                    result.placements,
                    result.deferred,
                    result.satisfied,
                    result.milestones,
                    result.waits,
                    result.commitment_results,
                    result.ledger.all_items(),
                    result.ledger.bookings(),
                ),
                stream=True,
            )
            if expected is None:
                expected = proof
            assert expected == proof and (not use or trial.calls["rust"] > 0)
            cases.append(
                {
                    "pair": pair,
                    "rust": bool(use),
                    "cpu_ms": cpu_ms,
                    "elapsed_ms": wall_ms,
                    "trial": trial.calls,
                    "calls": calls,
                    "placed": len(result.placements),
                    "deferred": len(result.deferred),
                }
            )
            del ctx, decoder, result
    return {
        "purpose": purpose,
        "rows": cases,
        "identity": expected,
        "median_ms": {
            label: {
                "cpu": median(row["cpu_ms"] for row in cases if row["rust"] == use),
                "elapsed": median(row["elapsed_ms"] for row in cases if row["rust"] == use),
                "generator_cpu": median(
                    row["calls"]["generator_cpu_ns"] // 1000000 for row in cases if row["rust"] == use
                ),
            }
            for use, label in enumerate(("python", "trial"))
        },
    }


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        cut = load_production_cut(Path(folder), 1, 2601027, timings={})
    print(
        json.dumps(
            {
                "synthetic": True,
                "scope": "Six neutral decoder pairs, single aircraft, no redispatch, gates or publication",
                "snapshot": cut.id,
                "policy": cut.policy.policy_id,
                "seed": 2601027,
                "script_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
                "binary_sha": sha256(Path(focus_native.focus_native.__file__).read_bytes()).hexdigest(),
                **provenance(),
                "purposes": [measure(cut, p) for p in ("EXECUTABLE", "FORECAST")],
            },
            sort_keys=True,
            indent=2,
        )
    )
