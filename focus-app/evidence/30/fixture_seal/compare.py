"""Compare fresh fixture seal reads against the archived two-read path."""

import gc
import io
import json
import os
import resource
import subprocess
import sys
import tarfile
from collections import Counter
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

APP = Path(__file__).resolve().parents[3]
BASE = "9c1b9120c22502853137de0436040b167c4de594"
SEED = 2601027
PAIRS = 10
LIMIT = 680 * 1024 * 1024


def inputs(tmp):
    paths = ["focus", "fixtures", "schema", "sql", "pyproject.toml", "requirements.lock"]
    raw = subprocess.check_output(["git", "archive", BASE, *paths], cwd=APP)
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        archive.extractall(tmp, filter="data")
    sys.path.insert(0, str(tmp))


def journal(folder):
    from focus.data import snapshot_builder, snapshot_store
    from focus.simulation.benchmark import load_production_cut

    class Complete(Exception):
        pass

    def stop(self, snapshot, rows, manifest):
        assert len(snapshot.census.jobs) == 7500 and len(snapshot.census.lines) == 1
        raise Complete(self.store, snapshot.source_run_id, snapshot.content_sha, manifest.sha256)

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(snapshot_store.Snapshots, "insert_with_projections", stop),
    ):
        try:
            load_production_cut(folder, 1, SEED, timings={})
        except Complete as exc:
            return exc.args
    raise RuntimeError("Missing synthetic seal")


def module(name):
    path = APP / "focus/data" / (name + ".py")
    spec = spec_from_file_location("trial_" + name, path)
    result = module_from_spec(spec)
    sys.modules[spec.name] = result
    spec.loader.exec_module(result)
    return result, sha256(path.read_bytes()).hexdigest()


def run(folder):
    from focus.codec import canonical_bytes, encode_plain
    from focus.data import snapshot_store, source_store
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    store, run_id, content, projection = journal(folder)
    slot = "source:" + run_id
    arg = store.get(slot)
    assert arg["run"]["status"] == "COMPLETE"
    counts = {
        "state_bytes": len(encode_plain(arg)),
        "gaps": len(arg["gaps"]),
        "gap_bytes": len(encode_plain(arg["gaps"])),
        "datasets": len(arg["datasets"]),
    }
    del arg
    new_sources, source_hash = module("source_store")
    new_snapshots, snapshot_hash = module("snapshot_store")
    new_snapshots.Sources = new_sources.Sources
    prior = source_store.Sources(store)
    trial = new_sources.Sources(store)
    methods = {
        "control": lambda: snapshot_store._seal(prior, prior.read_run(run_id)),
        "trial": lambda: new_snapshots._seal(trial, run_id),
    }
    series = {variant: [] for variant in methods}
    calls = Counter()
    get = store.get

    def counted(key):
        assert key == slot
        calls[key] += 1
        return get(key)

    expected = None
    gc.collect()
    with patch.object(store, "get", counted):
        for i in range(PAIRS + 1):
            for variant in methods if i % 2 else reversed(methods):
                calls.clear()
                wall, cpu = monotonic_ns(), process_time_ns()
                seal = methods[variant]()
                elapsed_cpu = process_time_ns() - cpu
                elapsed = monotonic_ns() - wall
                assert calls[slot] == (2 if variant == "control" else 1)
                assert (seal.content_sha, seal.projection_sha) == (content, projection)
                raw = canonical_bytes(seal)
                if expected is None:
                    expected = raw
                assert raw == expected
                if i:
                    series[variant].append(
                        {"cpu_ns": elapsed_cpu, "elapsed_ns": elapsed, "reads": calls[slot]}
                    )
    return {
        "base": BASE,
        "scope": "Fresh run and evidence reads and snapshot seal validation only",
        "synthetic": True,
        "aircraft": 1,
        "jobs": 7500,
        "seed": SEED,
        "pythonhashseed": 42,
        "encoding": seal.encoding,
        "pairs": PAIRS,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
        "address_limit_bytes": LIMIT,
        "host": _hardware(),
        "fixture": counts,
        "content_sha": content,
        "projection_sha": projection,
        "seal_sha": sha256(expected).hexdigest(),
        "trial_sources": {"source_store": source_hash, "snapshot_store": snapshot_hash},
        "samples": series,
        "medians": {
            variant: {k: median(row[k] for row in rows) for k in ("cpu_ns", "elapsed_ns")}
            for variant, rows in series.items()
        },
        "trial_cpu_wins": sum(
            b["cpu_ns"] < a["cpu_ns"] for a, b in zip(series["control"], series["trial"], strict=True)
        ),
    }


if __name__ == "__main__":
    if os.environ.get("PYTHONHASHSEED") != "42" or not __debug__:
        raise SystemExit("Use PYTHONHASHSEED=42 and enable assertions")
    resource.setrlimit(resource.RLIMIT_AS, (LIMIT, LIMIT))
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        inputs(root)
        print(json.dumps(run(root), indent=2, sort_keys=True))
