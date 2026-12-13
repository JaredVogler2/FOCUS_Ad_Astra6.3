"""Compare temporary decoder caches on one synthetic aircraft. Never use in a service."""

import resource
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter, process_time
from unittest.mock import patch

from focus.codec import content_sha256
from focus.engine.max.optimizer import slots
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.simulation.position_trial import load_position_cut
from focus.simulation.production_workload import WorkloadProfile

real_decode = Decoder.run
real_last = slots._last_fit
real_free = slots._free


def compare(snap, n):
    ctx = EngineContext.from_snapshot(snap)
    dates = ctx.eligibility.bundle_intervals
    boxes = {}
    stats = Counter()

    # Share within one fixed snapshot and purpose, clear before the next trial.
    def box(k, call, name):
        try:
            v = boxes[k]
            stats[name + " hit"] += 1
            return v
        except KeyError:
            if len(boxes) >= 65536:
                boxes.clear()
            v = call()
            boxes[k] = v
            stats[name + " miss"] += 1
            return v

    def spans(person, bundle, window):
        key = ("qualification", person, bundle.census, bundle.groups, window)
        return box(key, lambda: dates(person, bundle, window), "qualification")

    def last(shift, first, last, phase, bounds):
        key = (
            "fit",
            shift.id,
            first,
            last,
            phase.elapsed_minutes,
            max(first, bounds.end),
            bounds.latest,
        )
        return box(key, lambda: real_last(shift, first, last, phase, bounds), "fit")

    def free(ledger, person, shift, phase, first, stop):
        rows = ledger.shift_items(person, shift.id)
        key = (
            "free",
            id(ledger),
            id(rows),
            person,
            shift.id,
            phase.line,
            phase.elapsed_minutes,
            first,
            stop,
        )
        # Keep an immutable row reference alive so its identity cannot be recycled.
        original, answer = box(
            key, lambda: (rows, tuple(real_free(ledger, person, shift, phase, first, stop))), "free"
        )
        assert original is rows
        return answer

    passes = []

    def decode(self):
        t = perf_counter()
        u = process_time()
        d = real_decode(self)
        wall = perf_counter() - t
        cpu = process_time() - u
        fingerprint = content_sha256(
            [
                d.placements,
                d.deferred,
                d.satisfied,
                d.milestones,
                d.waits,
                d.ledger.all_items(),
                d.commitment_results,
                d.attempts,
            ]
        )
        passes.append((d.attempts, fingerprint))
        print(
            "   decode", len(passes), round(wall, 4), round(cpu, 4), d.attempts, fingerprint, flush=True
        )
        return d

    with ExitStack() as stack:
        stack.enter_context(patch.object(Decoder, "run", decode))
        if n >= 1:
            stack.enter_context(patch.object(ctx.eligibility, "bundle_intervals", spans))
        if n >= 2:
            stack.enter_context(patch.object(slots, "_last_fit", last))
        if n >= 3:
            stack.enter_context(patch.object(slots, "_free", free))
        t = perf_counter()
        u = process_time()
        run, plan, receipt = solve(
            ctx, budget_seconds=180, max_moves=0, max_repairs=0, solver_enabled=False
        )
        wall = perf_counter() - t
        cpu = process_time() - u
        digest = plan.receipt["decision_digest"]
        print(
            "elapsed",
            round(wall, 4),
            round(cpu, 4),
            "digest",
            digest,
            "counts",
            len(plan.dispositions),
            len(plan.assignments),
            len(plan.duties),
            "checks",
            receipt.valid,
            receipt.required_skips,
            len(receipt.violations),
            "rss",
            resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            "cache",
            len(boxes),
            stats,
            flush=True,
        )
        assert (
            receipt.valid
            and not receipt.required_skips
            and not receipt.violations
            and not run.validator_rejections
        )
        assert digest == "7041f524e0445c75cf8f52431d2b34b6a90b0fbd580eee0e5ed42d61b70a81d1"
        return passes, digest, receipt.check_counts


def main():
    with TemporaryDirectory(dir="/tmp") as d:
        start = perf_counter()
        timings = {}
        snap = load_position_cut(
            Path(d),
            1,
            profile=WorkloadProfile(
                baseline_tasks=4500, rework_tasks=3000, open_rework_percent=100, network="interwoven"
            ),
            timings=timings,
        )
        print("load", perf_counter() - start, timings, snap.id, flush=True)

    expected = None
    for n in (0, 1, 2, 3, 0):
        print("case", n, flush=True)
        current = compare(snap, n)
        if expected is None:
            expected = current
        else:
            assert expected == current
    print("all decisions, duties, placements, deferrals, checks match", flush=True)


if __name__ == "__main__":
    main()
