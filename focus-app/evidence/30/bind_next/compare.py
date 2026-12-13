"""Time dense SQL payload creation on one synthetic line. No database connection."""

import gc
import json
import os
import platform
import resource
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.data import projections as p
from focus.data import snapshot_builder, sql
from focus.data.fullscale_fixture import build_staggered_fixture
from tests.unit import test_fullscale_fixture as fixtures

SUFFIXES = ("Edge", "Phase", "RoleDemand", "JobRequirement", "ReworkLink")


class Capture:
    """Retain exact SQL and arguments to compare outside the timer."""

    def __init__(self, counts=None):
        self.calls = []
        self.counts = counts

    def execute(self, statement, params=()):
        if not params:
            if statement != "SELECT @@TRANCOUNT, XACT_STATE()":
                raise ValueError("unexpected query")
            self.answer = (1, 1)
            return
        n = len(json.loads(params[1])) if self.counts is None else self.counts[len(self.calls)]
        self.calls.append((statement, params))
        self.answer = (n,)

    def fetchone(self):
        return self.answer


def dense_admit(context):
    owned = snapshot_builder._OwnedReadback(context.captures)
    return snapshot_builder._admit_readback(
        replace(context, captures=owned, dense=True, shared_digests=True)
    )


def prepare(directory):
    fleet = build_staggered_fixture(1, etrac_dates="complete")
    with patch.object(fixtures, "admit", dense_admit):
        admission = fixtures._read_and_admit(fleet, directory)
    snapshot = snapshot_builder.build_snapshot(admission)
    rows = p.projection_rows(snapshot)
    names = {"focus.Snapshot" + suffix for suffix in SUFFIXES}
    tables = {t: rows[t] for t in p._keys() if t in names}
    if set(tables) != names or any(r.scalar_table != t for t, r in tables.items()):
        raise ValueError("expected all five dense projections")
    return snapshot.id, tables


def bind(cursor, tables, sid, source):
    result = {}
    for table, records in tables.items():
        result[table] = sql.bulk_insert(
            cursor, p._catalog(), table, source(table, records, sid), batch_rows=10000, common_id=sid
        )
        if result[table].rows != len(records):
            raise ValueError("incomplete table")
    return result


def measure(tables, sid, pairs=8):
    # Use the same providers, DDL and bulk writer for both paths. Keep the
    # general validated mapping route as the control for the new tuple route.
    variants = {"mapping": p._bound_rows, "tuple": p._insert_rows}
    control = Capture()
    expected = bind(control, tables, sid, variants["mapping"])
    counts = [len(json.loads(params[1])) for _, params in control.calls]
    manifest = p.projection_manifest(tables)
    for source in variants.values():
        warm = Capture(counts)
        if bind(warm, tables, sid, source) != expected or warm.calls != control.calls:
            raise ValueError("warmup mismatch")
        del warm
    times = []
    for index in range(pairs):
        trial = {}
        for name in variants if index % 2 == 0 else reversed(variants):
            gc.collect()
            cursor = Capture(counts)
            start = perf_counter_ns()
            cpu = process_time_ns()
            actual = bind(cursor, tables, sid, variants[name])
            trial[name] = {"cpu_ns": process_time_ns() - cpu, "wall_ns": perf_counter_ns() - start}
            if actual != expected or cursor.calls != control.calls:
                raise ValueError("changed SQL, batch boundary or bound bytes")
            del cursor
        times.append(trial)
    if p.projection_manifest(tables) != manifest:
        raise ValueError("changed source")
    return {
        "scope": "dense SQL binding with capture cursor, 1 synthetic aircraft, 5 tables, complete eTRAC dates",
        "source_sha256": {
            path.name: sha256(path.read_bytes()).hexdigest()
            for path in map(Path, (p.__file__, sql.__file__, __file__))
        },
        "python": sys.version,
        "platform": platform.platform(),
        "affinity": sorted(os.sched_getaffinity(0)),
        "niceness": os.nice(0),
        "address_limit_bytes": resource.getrlimit(resource.RLIMIT_AS)[0],
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "manifest_sha256": manifest.sha256,
        "batches": [
            {
                "rows": count,
                "bytes": len(params[1]),
                "json_sha256": sha256(params[1].encode()).hexdigest(),
            }
            for count, (_, params) in zip(counts, control.calls, strict=True)
        ],
        "rows": {t: result.rows for t, result in expected.items()},
        "median_ms": {
            name: {
                clock: round(median(t[name][clock + "_ns"] for t in times) / 1e6, 3)
                for clock in ("cpu", "wall")
            }
            for name in variants
        },
        "pairs": times,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        snapshot_id, dense = prepare(Path(directory))
        data = measure(dense, snapshot_id)
        data["fixture_files_bytes"] = sum(
            p.stat().st_size for p in Path(directory).rglob("*") if p.is_file()
        )
        print(json.dumps(data, indent=2))
