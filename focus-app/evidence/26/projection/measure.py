"""Compare the former and current snapshot projection manifests on identical rows."""

import gc
import json
import os
import platform
import resource
from cProfile import Profile
from hashlib import sha256
from importlib import import_module
from statistics import median
from time import perf_counter_ns, process_time_ns

from focus.codec import encode_plain
from focus.data import projections as p
from focus.data.sql import SqlError
from focus.ids import require_id


def original(rows):
    """Control path from before the typed-list change. Share the SQL validators."""
    if rows.keys() - p._keys().keys():
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    snapshot_id = None
    digests = []
    for table in sorted(rows):
        records = rows[table]
        digest = sha256()
        if records and snapshot_id is None:
            snapshot_id = require_id(records[0]["SnapshotId"], "SNP")
        ordered = sorted(records, key=lambda r: p._key(table, r))
        columns = p._wire_columns(table)
        previous = None
        for row in ordered:
            typed = p._typed(table, row, snapshot_id)
            key = p._key(table, typed)
            if previous is not None and key <= previous:
                raise SqlError("DUPLICATE_PROJECTION_KEY")
            previous = key
            digest.update(encode_plain(tuple(p._plain_row(typed, columns).values())))
            digest.update(b"\n")
        digests.append(p.TableDigest(table, len(records), digest.hexdigest()))
    return p.ProjectionManifest(tuple(digests), tuple(sorted(p._keys().keys() - rows.keys())))


def _profile(fn, rows, expected):
    with Profile(timer=process_time_ns, timeunit=1e-9) as trace:
        result = fn(rows)
    assert result == expected
    stats = {
        item.code.co_name: {"calls": item.callcount, "total_cpu_ms": round(item.inlinetime * 1000, 2)}
        for item in trace.getstats()
        if not isinstance(item.code, str) and item.code.co_name in {"_key", "_typed", "_plain_row"}
    }
    return stats


def main():
    assert __debug__
    case = import_module("evidence.04.projections").Case(1)
    rows = {"focus.Snapshot" + k: records[::6] for k, records in case.line(1201).items()}
    expected = original(rows)
    assert p.projection_manifest(rows) == expected
    paths = (("original", original), ("current", p.projection_manifest))
    runs = []
    for i in range(6):
        for label, fn in paths if i % 2 == 0 else reversed(paths):
            gc.collect()
            start, cpu = perf_counter_ns(), process_time_ns()
            value = fn(rows)
            cpu, elapsed = process_time_ns() - cpu, perf_counter_ns() - start
            assert value == expected
            runs.append({"variant": label, "cpu_us": cpu // 1000, "wall_us": elapsed // 1000})
    profile = {label: _profile(fn, rows, expected) for label, fn in paths}
    cpu = {label: median(t["cpu_us"] for t in runs if t["variant"] == label) for label, _ in paths}
    result = {
        "sample": "Stage 04 Case(1), line 1201, every sixth row in seven synthetic S05 tables",
        "python": platform.python_version(),
        "platform": platform.system(),
        "nice": os.nice(0),
        "rows": {d.table: d.rows for d in expected.tables},
        "rows_total": sum(d.rows for d in expected.tables),
        "projection_manifest_sha256": expected.sha256,
        "measurements": runs,
        "median_cpu_us": cpu,
        "cpu_reduction_percent": round(100 * (1 - cpu["current"] / cpu["original"]), 2),
        "separate_profile": profile,
        "process_peak_rss_kib_linux": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
