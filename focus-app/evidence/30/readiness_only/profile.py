"""Offline profile of both initial decodes. Per-function times are inclusive and nested."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import ExitStack
from functools import wraps
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data.scale_fixture import SEED
from focus.engine.benchmark import _schedule
from focus.engine.max.optimizer import greedy
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from focus.engine.max.optimizer.slots import SlotSearch
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, peak_rss_mb, provenance
from focus.simulation.scheduler_benchmark import load_cut


def profile(snap, purpose, limit):
    stages = []
    current = None
    clock = process_time_ns
    decode = MaxOptimizer.decode
    popped = greedy.heappop
    counter = Counter()
    cpu = Counter()
    heap = sha256()

    def record(function, unit):
        @wraps(function)
        def step(*args, **kwargs):
            if current is None:
                return function(*args, **kwargs)
            start = clock()
            result = function(*args, **kwargs)
            cpu[unit] += clock() - start
            counter[unit] += 1
            return result

        return step

    def pop(*args):
        item = popped(*args)
        if current is not None:
            heap.update((item[-1] + "\n").encode("utf8"))
        return item

    def start(self, *args, **kwargs):
        nonlocal current, heap
        current = len(stages)
        stages.append({"index": current})
        heap = sha256()
        counter.clear()
        cpu.clear()
        result = record(decode, "decode")(self, *args, **kwargs)
        stages[current].update(
            pop_sha=heap.hexdigest(), deferred=len(result.deferred), placements=len(result.placements)
        )
        return result

    gate = MaxOptimizer._gate

    def finish(self, run, ev, path):
        nonlocal current
        result = record(gate, "gate")(self, run, ev, path)
        stages[current].update(
            path=path, cpu_ns=dict(cpu), calls=dict(counter), accepted=result is not None
        )
        current = None
        return result

    with ExitStack() as stack:
        for cls, method, unit in (
            (greedy.Decoder, "_seed", "initial_frontier_including_keys"),
            (greedy.Decoder, "_key", "keys"),
            (SlotSearch, "find", "slot_search"),
            (SlotSearch, "book", "book"),
            (MaxOptimizer, "evaluate", "economic_evaluation"),
        ):
            stack.enter_context(patch.object(cls, method, record(getattr(cls, method), unit)))
        stack.enter_context(patch.object(greedy, "heappop", pop))
        stack.enter_context(patch.object(MaxOptimizer, "decode", start))
        stack.enter_context(patch.object(MaxOptimizer, "_gate", finish))
        plan = _schedule(
            snap, purpose, False, 0, SEED, max_repairs=0, budget_seconds=limit, audit_trace=True
        )
    if not (
        plan["valid"]
        and plan["repeatable"]
        and plan["inventory_complete"]
        and plan["coverage_nonzero"]
        and not plan["violations"]
        and not plan["required_skips"]
        and len(stages) == 2
        and all(s["accepted"] for s in stages)
    ):
        raise ValueError("Unverified baseline")
    return {"plan": plan, "passes": stages}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--aircraft", type=int, default=50)
    args = parser.parse_args()
    started = perf_counter_ns()
    origin = provenance()
    if origin["dirty"]:
        raise ValueError("Clean reference required")
    marks = {}
    with TemporaryDirectory() as tmp:
        snap = load_cut(Path(tmp), args.aircraft, SEED, timings=marks)
    report = dict(
        origin,
        seed=SEED,
        synthetic=True,
        acquisition_ms=marks,
        script_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        config={
            "solver": "off",
            "max_moves": 0,
            "max_repairs": 0,
            "budget_seconds": 120,
            "engine": "python",
        },
        snapshot_sha=snap.content_sha,
        cutoff=snap.cutoff,
        policies={
            p.policy_key: [p.policy_id, p.semantic_sha] for p in (snap.policy, snap.grading_policy)
        },
        inventory=fleet_counts(snap),
        purposes={name: profile(snap, name, 120) for name in PURPOSES},
    )
    report.update(wall_ns=perf_counter_ns() - started, peak_mib=peak_rss_mb())
    with args.output.open("xb") as handle:
        handle.write(canonical_bytes(report) + b"\n")


if __name__ == "__main__":
    main()
