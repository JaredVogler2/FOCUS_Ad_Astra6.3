"""Count initialization, copy and traversals separately from the timing runs."""

from argparse import ArgumentParser
from collections import Counter
from contextlib import ExitStack, nullcontext
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data.scale_fixture import SEED
from focus.engine.max.optimizer import decode_trial, greedy
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, peak_rss_mb, provenance
from focus.simulation.scheduler_benchmark import load_cut

from .profile import profile


def counted(snap, purpose, on):
    calls, elapsed, edges = Counter(), Counter(), Counter()
    counter = decode_trial.readiness_only() if on else nullcontext()

    def timer(func, name):
        def measured(*args):
            start = process_time_ns()
            result = func(*args)
            elapsed[name] += process_time_ns() - start
            calls[name] += 1
            return result

        return measured

    def walked(method, name):
        def visit(decoder, phase):
            calls[name] += 1
            for edge in method(decoder, phase):
                edges[name] += 1
                yield edge

        return visit

    with counter as trial, ExitStack() as patches:
        for name in ("_incoming", "_outgoing"):
            method = getattr(greedy.Decoder, name)
            patches.enter_context(patch.object(greedy.Decoder, name, walked(method, name)))
        for owner, method in (
            (decode_trial._Readiness, "remember"),
            (decode_trial._Initial, "restore"),
        ):
            patches.enter_context(patch.object(owner, method, timer(getattr(owner, method), method)))
        result = profile(snap, purpose, 120)
        if trial and trial.caches:
            raise ValueError("FRONTIER_NOT_CLEARED")
    return dict(
        result,
        counts=dict(calls),
        cpu_ns=dict(elapsed),
        visits=dict(edges),
        reuse=trial.receipt() if trial else None,
        peak_mib=peak_rss_mb(),
    )


def run(on):
    origin = provenance()
    if origin["dirty"]:
        raise ValueError("Clean reference required")
    stages = {}
    with TemporaryDirectory() as tmp:
        snap = load_cut(Path(tmp), 50, SEED, timings=stages)
    return dict(
        origin,
        synthetic=True,
        seed=SEED,
        script_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        snapshot_sha=snap.content_sha,
        acquisition_ms=stages,
        inventory=fleet_counts(snap),
        config={
            "solver": "off",
            "max_moves": 0,
            "max_repairs": 0,
            "budget_seconds": 120,
            "engine": "python",
        },
        cutoff=snap.cutoff,
        policies={
            p.policy_key: [p.policy_id, p.semantic_sha] for p in (snap.policy, snap.grading_policy)
        },
        purposes={p: counted(snap, p, on) for p in PURPOSES},
    )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("arm", choices=("control", "reuse"))
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    with args.out.open("xb") as output:
        output.write(canonical_bytes(run(args.arm == "reuse")) + b"\n")
