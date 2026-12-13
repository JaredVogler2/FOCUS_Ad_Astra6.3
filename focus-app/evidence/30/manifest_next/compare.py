"""Linux CPU comparison on five synthetic projection tables from one full-density line."""

import gc
import json
import os
import platform
import resource
import subprocess
import sys
from dataclasses import replace
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.data import fixture_pages, projections, snapshot_builder
from focus.data.fullscale_fixture import build_staggered_fixture
from tests.unit import test_fullscale_fixture as fixtures

COMMIT = "8ea0a68695eac9fbde5766109148cc60de69f990"
CONTROL_SHA = "0980f4878ede6a00960863cae44a5d729ba5e92db1d1256f49339bbc11960cc7"
SUFFIXES = ("Edge", "Phase", "RoleDemand", "JobRequirement", "ReworkLink")


def control_module(directory):
    # Keep both variants on the same Python runtime, schema, decoder and pages.
    source = subprocess.check_output(["git", "show", COMMIT + ":focus-app/focus/data/projections.py"])
    if sha256(source).hexdigest() != CONTROL_SHA:
        raise ValueError("unexpected control")
    file = directory / "focus" / "data" / "control.py"
    file.parent.mkdir(parents=True)
    file.write_bytes(source)
    spec = spec_from_file_location("control", file)
    module = module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module._ROOT = projections._ROOT
    return module


def dense_admit(context):
    owned = snapshot_builder._OwnedReadback(context.captures)
    return snapshot_builder._admit_readback(
        replace(context, captures=owned, dense=True, shared_digests=True)
    )


def make_inputs(directory):
    fleet = build_staggered_fixture(1, etrac_dates="complete")
    with patch.object(fixtures, "admit", dense_admit):
        admission = fixtures._read_and_admit(fleet, directory)
    snapshot = snapshot_builder.build_snapshot(admission)
    rows = projections.projection_rows(snapshot)
    names = ["focus.Snapshot" + suffix for suffix in SUFFIXES]
    return {table: list(projections._ordered_records(table, rows[table])) for table in names}


def compare(rows, variants, expected, pairs=10):
    times = []
    for index in range(pairs):
        trial = {}
        for name in variants if index % 2 == 0 else reversed(variants):
            gc.collect()
            start = perf_counter_ns()
            cpu = process_time_ns()
            actual = variants[name].projection_manifest(rows)
            elapsed = process_time_ns() - cpu
            trial[name] = {"cpu_ns": elapsed, "wall_ns": perf_counter_ns() - start}
            if canonical_bytes(actual) != expected:
                raise ValueError("changed manifest")
        times.append(trial)
    return {
        "median_ms": {
            name: {
                clock: round(median(t[name][clock + "_ns"] for t in times) / 1e6, 3)
                for clock in ("cpu", "wall")
            }
            for name in variants
        },
        "paired_median_cpu_reduction_pct": round(
            100 * median(1 - t["candidate"]["cpu_ns"] / t["control"]["cpu_ns"] for t in times), 3
        ),
        "pairs": times,
    }


def main(directory):
    variants = {"control": control_module(directory), "candidate": projections}
    tables = make_inputs(directory)
    sid = next(iter(tables.values()))[0]["SnapshotId"]
    manifests = {name: variant.projection_manifest(tables) for name, variant in variants.items()}
    expected = canonical_bytes(manifests["control"])
    if canonical_bytes(manifests["candidate"]) != expected:
        raise ValueError("changed digest")
    state = {"fields": {"Namespace": "FIXTURE", "ProjectionManifestSha": manifests["candidate"].sha256}}
    pages = fixture_pages.stage(directory, "artifact:" + sid, state, tables, manifests["candidate"])[
        "rows"
    ]
    for name, variant in variants.items():
        variant.verify_projections(pages, sid, manifests[name])
    return {
        "control_commit": COMMIT,
        "control_sha256": CONTROL_SHA,
        "candidate_sha256": sha256(Path(projections.__file__).read_bytes()).hexdigest(),
        "script_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "python": sys.version,
        "platform": platform.platform(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "address_limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
        "scope": "projection_manifest only, 1 synthetic aircraft, 5 tables, complete eTRAC dates",
        "rows": {name: len(records) for name, records in tables.items()},
        "manifest_sha256": manifests["control"].sha256,
        "materialized": compare(tables, variants, expected),
        "paged": compare(pages, variants, expected),
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    with TemporaryDirectory() as temp:
        print(json.dumps(main(Path(temp)), indent=2))
