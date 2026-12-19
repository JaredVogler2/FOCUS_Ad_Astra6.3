"""Break down storage and replay on the initial 135,000-job file fixture. Run as a module."""

import json
from collections import Counter
from contextlib import ExitStack
from functools import wraps
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from focus.data import fixture_gzip, fixture_pages, projections, snapshot_builder, snapshot_store
from focus.data.scale_fixture import SEED
from focus.simulation.benchmark import load_production_cut
from focus.simulation.benchmark_receipts import fleet_counts, provenance


def measure():
    times = Counter()
    active = []

    def observe(obj, name):
        orig = getattr(obj, name)

        @wraps(orig)
        def call(*args, **kwargs):
            active.append(obj.__name__.split(".")[-1] + "." + name)
            start = perf_counter_ns()
            try:
                return orig(*args, **kwargs)
            finally:
                times["/".join(active)] += perf_counter_ns() - start
                active.pop()

        return patch.object(obj, name, call)

    stages = {}
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        for obj, names in (
            (snapshot_store.Snapshots, ("insert_with_projections", "replay_verified", "_read_bound")),
            (snapshot_store, ("_seal", "_validate", "_verify_fixture", "_validate_replay")),
            (snapshot_builder, ("rebuild_from_run", "_admit_readback", "build_snapshot")),
            (projections, ("projection_manifest", "projection_rows")),
            (fixture_pages, ("stage",)),
            (fixture_gzip, ("stage", "_verify")),
        ):
            for name in names:
                stack.enter_context(observe(obj, name))
        snapshot = load_production_cut(Path(tmp), 50, SEED, timings=stages, released_jobs=135_000)
    if not times["Snapshots.insert_with_projections/fixture_pages.stage"]:
        raise ValueError("EXPECTED_PAGED_FIXTURE")
    return {
        "synthetic": True,
        "seed": SEED,
        "counts": fleet_counts(snapshot),
        "stages_ms": stages,
        "inclusive_ms": {k: v // 1_000_000 for k, v in times.items()},
    }


if __name__ == "__main__":
    print(json.dumps({**provenance(), "run": measure()}, indent=2))
