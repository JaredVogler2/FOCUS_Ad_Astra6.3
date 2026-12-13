"""Measure one full readiness-gap write on identical synthetic pre-seal journals."""

import gc
import json
import os
import resource
import shutil
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic_ns, process_time_ns
from unittest.mock import patch

from compare import BASE, LIMIT, PAIRS, SEED, inputs, module


def before_write(folder):
    from focus.data import snapshot_builder, source_store
    from focus.simulation.benchmark import load_production_cut

    class Ready(Exception):
        pass

    def stop(self, run_id, gaps):
        raise Ready(self.store, run_id, gaps)

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(source_store.Sources, "put_gaps", stop),
    ):
        try:
            load_production_cut(folder, 1, SEED, timings={}, dated=True)
        except Ready as exc:
            return exc.args
    raise RuntimeError("Missing synthetic journal")


def directory_digest(folder):
    from focus.codec import canonical_bytes

    result = {}
    for path in sorted(folder.iterdir()):
        if path.is_file():
            result[path.name] = sha256(path.read_bytes()).hexdigest()
    return len(result), sha256(canonical_bytes(result)).hexdigest()


def run(root):
    from focus.codec import canonical_bytes
    from focus.data import source_store
    from focus.data.fixture_store import FixtureStore
    from focus.engine.benchmark import _hardware, _peak_rss_kib

    journal, run_id, gaps = before_write(root)
    slot = "source:" + run_id
    original = journal.get(slot)
    assert len(gaps) == 30733 and original["run"]["status"] == "CAPTURING" and not original["gaps"]
    assert len(original["datasets"]) == 46
    old = journal._folder(slot)
    incoming = source_store._json(gaps)
    trial, trial_hash = module("source_store")
    variants = {
        "control": (source_store.Sources, gaps),
        "trial": (trial.Sources, tuple(trial.ReadinessGap(**row) for row in incoming)),
    }
    assert canonical_bytes(variants["trial"][1]) == canonical_bytes(gaps)
    expected = None
    series = {name: [] for name in variants}
    for i in range(PAIRS + 1):
        for name in variants if i % 2 else reversed(variants):
            repository, items = variants[name]
            with TemporaryDirectory(dir=root) as folder:
                store = FixtureStore(Path(folder))
                target = store._folder(slot)
                shutil.copytree(old, target)
                repo = repository(store)
                gc.collect()
                wall, cpu = monotonic_ns(), process_time_ns()
                repo.put_gaps(run_id, items)
                elapsed_cpu = process_time_ns() - cpu
                elapsed = monotonic_ns() - wall
                # Check every byte of the source slot, including display pages,
                # revision files, header, index and final atomic HEAD.
                result = directory_digest(target)
                if expected is None:
                    expected = result
                assert result == expected
                assert store.get(slot) == dict(original, gaps=incoming)
                if not i:
                    assert tuple(repo.read_gaps(run_id)) == items
                if i:
                    series[name].append({"cpu_ns": elapsed_cpu, "elapsed_ns": elapsed})

    return {
        "base": BASE,
        "scope": "Sources.put_gaps, first full fixture transaction including display pages and fsync",
        "synthetic": True,
        "aircraft": 1,
        "profile": "dated",
        "jobs": 4688,
        "seed": SEED,
        "pythonhashseed": 42,
        "pairs": PAIRS,
        "peak_rss_kib_including_setup": _peak_rss_kib(),
        "address_limit_bytes": LIMIT,
        "host": _hardware(),
        "fixture": {"gaps": len(gaps), "gap_bytes": len(canonical_bytes(gaps)), "files": expected[0]},
        "gap_sha": sha256(canonical_bytes(gaps)).hexdigest(),
        "folder_sha": expected[1],
        "trial_sources": {"source_store": trial_hash},
        "samples": series,
        "medians": {
            variant: {k: median(row[k] for row in rows) for k in rows[0]}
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
