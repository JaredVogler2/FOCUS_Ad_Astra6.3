"""Run from focus-app with PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/projections/compare.py.

One synthetic aircraft forced into V3 to isolate projection_rows + projection_manifest.
The eager control calls the same providers using the V1/V2 composition path. The
same sealed admission is used on both sides. Measure traced incremental Python
allocation peak in a separate pair so tracing does not affect the timings.
"""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
import tracemalloc
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

BASE = "19681001a2192a7a7a1640c31041c09d4ea25aed"
APP = Path(__file__).resolve().parents[3]
SEED = 2601027
FILES = (
    "focus/data/projections.py",
    "focus/data/work_projection.py",
    "focus/data/duration_projection.py",
    "focus/data/graph_projection.py",
    "focus/data/phase_projection.py",
    "focus/data/eligibility_projection.py",
    "focus/data/fixture_pages.py",
)


def inputs(root):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    data = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(root, filter="data")
    for path in FILES:
        (root / path).write_bytes((APP / path).read_bytes())
    sys.path.insert(0, str(root))


def measure(snapshot):
    from focus.data import projections as p

    compose = p._compose

    def eager(writer, source, *, dense):
        if not dense:
            raise RuntimeError("Expected V3")
        return compose(writer, source, dense=False)

    report = {variant: {"cpu_s": [], "elapsed_s": []} for variant in ("eager", "streamed")}
    proof = None
    for pair in range(4):
        traced = pair == 3
        for variant in reversed(report) if pair % 2 else report:
            record = report[variant]
            with patch.object(p, "_compose", eager if variant == "eager" else compose):
                gc.collect()
                if traced:
                    tracemalloc.start()
                start_cpu, start = process_time_ns(), monotonic_ns()
                rows = p.projection_rows(snapshot)
                manifest = p.projection_manifest(rows)
                if traced:
                    record["incremental_python_peak_bytes"] = tracemalloc.get_traced_memory()[1]
                    tracemalloc.stop()
                else:
                    record["elapsed_s"].append((monotonic_ns() - start) / 1e9)
                    record["cpu_s"].append((process_time_ns() - start_cpu) / 1e9)
                streamed = {k: len(t) for k, t in rows.items() if isinstance(t, p._DenseRows)}
                if len(streamed) != (6 if variant == "streamed" else 0):
                    raise RuntimeError("Wrong projection path")
                record["streamed_tables"] = streamed
                if proof is None:
                    proof = manifest
                if proof != manifest:
                    raise RuntimeError("Projection mismatch")
                del rows
    for record in report.values():
        record["median_elapsed_s"] = median(record["elapsed_s"])
        record["median_cpu_s"] = median(record["cpu_s"])
    return {
        "variants": report,
        "manifest_sha": proof.sha256,
        "total_rows": sum(t.rows for t in proof.tables),
        "table_count": len(proof.tables),
        "deferred_tables": proof.deferred_tables,
    }


def run(root):
    from focus.data import dense_snapshot, snapshot_builder
    from focus.engine.benchmark import _hardware, _peak_rss_kib
    from focus.simulation.benchmark import load_production_cut

    if Path(sys.modules["focus"].__file__).resolve().parent.parent != root:
        raise RuntimeError("Expected archived fixture source")
    with (
        TemporaryDirectory() as folder,
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
    ):
        snapshot = load_production_cut(Path(folder), 1, SEED, timings={})
    encoding = dense_snapshot.wire_encoding(snapshot.payload.raw)
    if encoding != dense_snapshot.SHARED or len(snapshot.census.jobs) != 7500:
        raise RuntimeError("Expected 7500 admitted V3 jobs")
    return {
        "scope": "SYNTHETIC_SINGLE_AIRCRAFT_PROJECTION_ROWS_AND_MANIFEST_ONLY",
        "base": BASE,
        "overlay_sha256": {f: sha256((root / f).read_bytes()).hexdigest() for f in FILES},
        "host": _hardware(),
        "config": {
            "fixture_seed": SEED,
            "pythonhashseed": 42,
            "aircraft": 1,
            "timed_pairs": 3,
            "separate_traced_pairs": 1,
            "encoding": encoding,
            "dense_jobs": 1,
            "shared_jobs": 1,
        },
        "snapshot": snapshot.id,
        "jobs": len(snapshot.census.jobs),
        "policy_sha": snapshot.policy.semantic_sha,
        **measure(snapshot),
        "process_peak_rss_kib_including_setup_and_all_runs": _peak_rss_kib(),
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42":
        raise SystemExit("Set PYTHONHASHSEED=42")
    resource.setrlimit(resource.RLIMIT_AS, (2**31, 2**31))
    with TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve()
        inputs(directory)
        print(json.dumps(run(directory), indent=2, sort_keys=True))
