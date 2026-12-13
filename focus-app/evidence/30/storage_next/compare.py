"""Time the old and new writer on identical synthetic projection pages.

Run from focus-app with the verification environment. The control disables
only the scope for private-page staging. Every page then takes the original
immutable, temporary-file and hardlink path with individual directory sync.
"""

from __future__ import annotations

import json
import os
import platform
import resource
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data import fixture_display, fixture_store, projections
from focus.data.snapshot_store import Snapshots
from tests.unit.test_fixture_projection_fastpath import SID, _scalar

SLOT = "artifact:" + SID
SCOPE = "DEMO"
TABLES = ("Edge", "Phase", "Job", "RoleDemand", "ReworkLink", "JobRequirement", "PoolMember")
PAIRS = 8
SIZE = 2048


def records():
    result = {}
    for suffix in TABLES:
        table = "focus.Snapshot" + suffix
        key = projections._keys()[table][1]
        base = {c.name: _scalar(c) for c in projections._fields(table)}
        result[table] = [base | {key: f"SYN-{i:064x}"} for i in reversed(range(SIZE))]
    return result


def files(path):
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in path.iterdir()}


def elapsed(fn):
    cpu, wall = process_time_ns(), perf_counter_ns()
    fn()
    return {"wall_ns": perf_counter_ns() - wall, "cpu_ns": process_time_ns() - cpu}


def run():
    if not __debug__ or os.name != "posix":
        raise SystemExit("Use Linux with Python assertions enabled")
    # Keep both variants on one logical CPU. Filesystem latency remains uncontrolled.
    core = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {core})
    rows = records()
    manifest = projections.projection_manifest(rows)
    fields = {"Namespace": "FIXTURE", "ProjectionManifestSha": manifest.sha256}
    staging = fixture_store._staging_pages
    policies = {"control": nullcontext, "private": staging}
    with TemporaryDirectory() as root:
        path = Path(root)
        refs = {
            name: list(
                fixture_display._pages(path, sorted(items, key=projections._manifest_layout(name)[1]))
            )
            for name, items in projections.projection_fixture_rows(rows).items()
        }
        pages = [
            (ref["sha"] + ".rows", (path / (ref["sha"] + ".rows")).read_bytes())
            for group in refs.values()
            for ref in group
        ]
    expected = {name: sha256(raw).hexdigest() for name, raw in pages}
    assert len(expected) == len(pages)
    assert all(name == digest + ".rows" for name, digest in expected.items())
    baseline = None
    results = {phase: {policy: [] for policy in policies} for phase in ("persist", "transaction")}

    for i in range(PAIRS + 1):
        for policy in policies if i % 2 else reversed(policies):
            with patch.object(fixture_store, "_staging_pages", policies[policy]):
                with TemporaryDirectory() as location:
                    folder = Path(location)

                    def persist(folder=folder):
                        with fixture_store._staging_pages(folder):
                            for name, raw in pages:
                                fixture_display._emit(folder / name, raw)

                    duration = elapsed(persist)
                    assert files(folder) == expected
                    if i:
                        results["persist"][policy].append(duration)

                with TemporaryDirectory() as location:
                    store = fixture_store.FixtureStore(Path(location))

                    def write(store=store):
                        with store.transaction(SLOT, snapshot_pages=(rows, manifest)) as state:
                            state.update(fields=fields, scope=SCOPE)

                    duration = elapsed(write)
                    if i:
                        results["transaction"][policy].append(duration)
                    Snapshots(store).verify(SID, manifest)
                    assert store.get(SLOT)["rows"].index()["tables"] == refs
                    images = files(store._folder(SLOT))
                    assert expected.items() <= images.items()
                    baseline = baseline or images
                    assert images == baseline
    summary = {}
    for phase, variants in results.items():
        summary[phase] = {}
        for metric in ("cpu_ns", "wall_ns"):
            old, new = ([run[metric] for run in group] for group in variants.values())
            summary[phase][metric] = {
                "control": median(old),
                "private": median(new),
                "wins": sum(n < o for n, o in zip(new, old, strict=True)),
            }
    return {
        "synthetic": True,
        "scope": "Fresh local projection page persistence and snapshot table transaction. "
        "Excludes worker input, snapshot payload, SQL, scheduling, final publication and display.",
        "unchanged_writer_base": "05194160fffac3a9854f9ae52ca9246ef2d732a4",
        "python": platform.python_version(),
        "system": platform.platform(),
        "cpu_count": os.cpu_count(),
        "affinity": core,
        "cpu_model": next(
            line.split(":")[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        "cpu_max": Path("/sys/fs/cgroup/cpu.max").read_text().strip()
        if Path("/sys/fs/cgroup/cpu.max").is_file()
        else None,
        "rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "first_timed_variant": "control",
        "pairs": PAIRS,
        "tables": TABLES,
        "rows": sum(map(len, rows.values())),
        "pages": len(pages),
        "bytes": sum(len(raw) for name, raw in pages),
        "manifest_sha": manifest.sha256,
        "file_set_sha": sha256(canonical_bytes(baseline)).hexdigest(),
        "identical_files": True,
        "summary": summary,
        "samples": results,
        "sources": {
            s: sha256(Path(s).read_bytes()).hexdigest()
            for s in (
                "focus/data/fixture_pages.py",
                "focus/data/fixture_store.py",
                "focus/data/fixture_display.py",
                "focus/data/projections.py",
                "focus/data/snapshot_store.py",
                "focus/codec.py",
                "tests/unit/test_fixture_projection_fastpath.py",
                "evidence/30/storage_next/compare.py",
            )
        },
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
