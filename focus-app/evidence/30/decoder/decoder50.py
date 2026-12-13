"""Synthetic in-memory measurement through the standard engine and FINAL gate.
No source-manifest seal, persistence of plans, or publication. Do not use in a pipeline.
"""

from __future__ import annotations

import gc
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import acquisition
from focus.engine import benchmark
from focus.engine.max.optimizer.greedy import Decoder
from focus.engine.max.optimizer.orchestrator import MaxOptimizer
from focus.simulation import benchmark as fleet
from focus.simulation.benchmark_receipts import fleet_counts, peak_rss_mb, provenance

origin = perf_counter_ns()


def report(phase, **data):
    print(
        canonical_bytes(
            dict(
                phase=phase,
                elapsed_ms=(perf_counter_ns() - origin) // 1000000,
                rss_mib=peak_rss_mb(),
                **data,
            )
        ).decode(),
        flush=True,
    )


class Measured(Exception):
    pass


def cut(size):
    found = []
    build = acquisition.build_snapshot
    proof = strict_loads(Path("evidence/30/snapshot50/checked.json").read_bytes())

    def measured(admission, **kwargs):
        report("serialization", count=len(admission.census.jobs))
        snapshot = build(admission, **kwargs)
        if size == 50 and snapshot.content_sha != proof["v3_sha256"]:
            raise ValueError("SNAPSHOT_REBUILD_MISMATCH")
        if (
            len(snapshot.census.jobs) != size * 7500
            or snapshot.counts["QuarantinedJobs"]
            or snapshot.counts["ExcludedJobs"]
        ):
            raise ValueError("INVENTORY_MISMATCH")
        report("snapshot", id=snapshot.id, counts=snapshot.counts, bytes=len(snapshot.payload.raw))
        found.append(snapshot)
        raise Measured

    with TemporaryDirectory() as folder, patch.object(acquisition, "build_snapshot", measured):
        try:
            fleet.load_production_cut(
                Path(folder),
                size,
                2601027,
                timings={},
                progress=lambda stage, stages_ms: report(stage, ms=stages_ms),
            )
        except Measured:
            pass
    return found.pop()


def measure(size):
    report(
        "begin",
        synthetic=True,
        aircraft=size,
        seed=2601027,
        solver="off",
        max_moves=0,
        scope="in-memory fixture through FINAL only, no seal, publication or dashboard",
        script_sha=sha256(Path(__file__).read_bytes()).hexdigest(),
        **provenance(),
    )
    snapshot = cut(size)
    gc.collect()
    report("model_ready", fleet=fleet_counts(snapshot), policy=snapshot.policy.policy_id)
    decode = MaxOptimizer.decode
    place = Decoder._place

    def traced(self, *args, **kw):
        report("decode", purpose=self.ctx.purpose)
        result = decode(self, *args, **kw)
        report("decoded", placed=len(result.placements), deferred=len(result.deferred))
        return result

    total = 0

    def placed(self, *args, **kw):
        nonlocal total
        total += 1
        if total % 10000 == 0:
            report("attempted", count=total)
        return place(self, *args, **kw)

    with patch.object(MaxOptimizer, "decode", traced), patch.object(Decoder, "_place", placed):
        for purpose in ("EXECUTABLE", "FORECAST"):
            report("context", purpose=purpose)
            detail = benchmark._schedule(snapshot, purpose, False, 0, 2601027, template=False)
            report("final", purpose=purpose, receipt=detail)
            if (
                not detail["inventory_complete"]
                or not detail["valid"]
                or not detail["coverage_nonzero"]
                or detail["violations"]
                or detail["required_skips"]
            ):
                raise ValueError("VALIDATION_MISMATCH")
            gc.collect()
    report("end")


if __name__ == "__main__":
    try:
        measure(int(sys.argv[1]))
    except Exception as exc:
        report("failed", reason=type(exc).__name__)
        raise
