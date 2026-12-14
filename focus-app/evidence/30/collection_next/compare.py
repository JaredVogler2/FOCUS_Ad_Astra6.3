"""Measure cyclic collection across both scheduling passes in disposable Linux workers."""

import gc
import os
import resource
import sys
from dataclasses import replace
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns

from focus.codec import canonical_bytes, strict_loads
from focus.data.fullscale_fixture import build_fleet
from focus.data.snapshot_builder import build_snapshot
from focus.engine.benchmark import _peak_rss_kib
from focus.engine.max.optimizer import sweep_trial
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.native import _trial_kernel
from focus.simulation.benchmark_receipts import PURPOSES, fleet_counts, provenance
from tests.unit.test_fullscale_fixture import _read_and_admit

from ..horizon.parallel import SPEC, require, verify

CASE = replace(
    SPEC, baseline_tasks=128, rework_tasks=80, cs722_profile=True, rework_weights=(1, 1, 4, 4)
)
LIMIT = 2 << 30
TRIAL = 70000


class Collections:
    def __init__(self):
        self.times = [0, 0, 0]
        self.calls = [0, 0, 0]
        self.objects = [0, 0, 0]
        self.start = 0

    def __call__(self, event, status):
        if event == "start":
            self.start = process_time_ns()
        else:
            i = status["generation"]
            self.times[i] += process_time_ns() - self.start
            self.calls[i] += 1
            self.objects[i] += status["collected"]


def sample(snapshot, purpose, threshold, path):
    # This process owns its collector settings. Count cleanup against both arms.
    require(gc.isenabled() and gc.get_threshold() == (700, 10, 10))
    kernel = _trial_kernel()
    require(kernel is not None)
    gc.collect()
    counts = Collections()
    gc.callbacks.append(counts)
    cpu = process_time_ns()
    wall = perf_counter_ns()
    try:
        gc.set_threshold(threshold, 10, 10)
        with sweep_trial.enabled(kernel) as trial:
            ctx = EngineContext.build(snapshot, snapshot.policy, purpose)
            run, plan, proof = solve(
                ctx, clock=lambda: 0, solver_enabled=False, max_moves=0, max_repairs=0, seed=CASE.seed
            )
        cleanup = process_time_ns()
    finally:
        gc.set_threshold(700, 10, 10)
        gc.collect()
        gc.callbacks.remove(counts)
    end = process_time_ns()
    elapsed = perf_counter_ns() - wall
    peak = _peak_rss_kib()
    facts = verify(snapshot, purpose, run, plan, proof)
    receipt = trial.receipt()
    require(receipt["used"] == "native" and receipt["fallbacks"] == 0)
    path.write_bytes(
        canonical_bytes(
            {
                "facts": facts,
                "engine": receipt,
                "threshold": threshold,
                "initially_frozen": gc.get_freeze_count(),
                "elapsed_ns": elapsed,
                "cpu_ns": end - cpu,
                "cleanup_cpu_ns": end - cleanup,
                "peak_rss_kib": peak,
                "collection_cpu_ns": counts.times,
                "collections": counts.calls,
                "collected": counts.objects,
            }
        )
    )


def measure(snapshot, purpose, root):
    study = {"purpose": purpose, "samples": []}
    for threshold in (700, TRIAL, TRIAL, 700):
        require(len(os.listdir("/proc/self/task")) == 1)
        path = root / str(len(study["samples"]))
        proc = get_context("fork").Process(target=sample, args=(snapshot, purpose, threshold, path))
        proc.start()
        try:
            proc.join(240)
            require(proc.exitcode == 0)
        finally:
            if proc.is_alive():
                proc.kill()
            proc.join()
            proc.close()
        row = strict_loads(path.read_bytes())
        for field in ("facts", "engine"):
            saved = row.pop(field)
            require(study.setdefault(field, saved) == saved)
        study["samples"].append(row)
        print(
            purpose,
            threshold,
            row["cpu_ns"],
            sum(row["collection_cpu_ns"]),
            row["peak_rss_kib"],
            file=sys.stderr,
            flush=True,
        )
    return study


def main():
    require(
        sys.platform == "linux"
        and sys.version_info[:2] == (3, 12)
        and os.environ.get("PYTHONHASHSEED") == "42"
    )
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    data = provenance()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        snapshot = build_snapshot(_read_and_admit(build_fleet(CASE), root))
        require(snapshot.namespace == "FIXTURE" and len(snapshot.census.lines) == 50)
        gc.collect()
        data.update(
            synthetic=True,
            published=False,
            setup_timed=False,
            limit=LIMIT,
            driver_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
            fleet=fleet_counts(snapshot),
            spec=CASE,
            snapshot=snapshot.id,
            cut=snapshot.cutoff,
            policy=snapshot.policy_id,
            max_moves=0,
            max_repairs=0,
            solver=False,
            trials=[measure(snapshot, p, root) for p in PURPOSES],
        )
    sys.stdout.buffer.write(canonical_bytes(data) + b"\n")


if __name__ == "__main__":
    main()
