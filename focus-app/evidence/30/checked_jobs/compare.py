"""Offline SQL source comparison. Never issue a plan, signature or dispatch."""

import os
import sys
import traceback
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, snapshot_progress, sql
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from ..transport_next.compare import Observe, run

JOB = "focus.SnapshotJob"
MODES = ("direct", "scalars", "jobs", "jobs_ahead", "readback")


def measure(write, cursor, sid, rows, manifest, catalog, mode):
    """All 35 projections, real driver checks, verification and rollback on one connection."""
    _require(mode in MODES)
    cursor.execute("SAVE TRANSACTION FullInventory")
    observer = Observe(cursor)
    with (
        snapshot_progress.observe(None),
        p.stream_projection_trial(
            scalars=mode == "scalars",
            jobs=mode in ("jobs", "jobs_ahead"),
            readback=mode == "readback",
        ),
        sql.snapshot_insert_trial(lookahead=mode == "jobs_ahead"),
        sql.observe_bulk_inserts() as inserts,
    ):
        start, cpu = perf_counter_ns(), process_time_ns()
        write(observer, sid, rows, manifest, catalog)
        end_insert = perf_counter_ns()
        p.verify_projections(cursor, sid, manifest, catalog)
        end_check, cpu_end = perf_counter_ns(), process_time_ns()
    _require(
        len(inserts) == len(manifest.tables) == 35
        and {r["table"]: r["rows"] for r in inserts} == {t.table: t.rows for t in manifest.tables}
    )
    cursor.execute("ROLLBACK TRANSACTION FullInventory")
    _require(not any(p.sql_projection_counts(cursor, catalog, sid).values()))
    return {
        "mode": mode,
        "wall_ns": end_check - start,
        "cpu_ns": cpu_end - cpu,
        "write_ns": end_insert - start,
        "readback_ns": end_check - end_insert,
        "driver_ns": observer.driver_ns,
        "payload_bytes": observer.payload_bytes,
        "batches": sum(i["batches"] for i in inserts),
        "jobs": next(i for i in inserts if i["table"] == JOB),
        "tables": len(inserts),
        "after_rollback": 0,
    }


def compare(params):
    _require(params["role"] == "source" and params["step"] == "acquire_admit")
    write = p.write_projections
    report = {}

    def inspect(cur, sid, rows, manifest, catalog):
        _require(not report and p.projection_manifest(rows) == manifest)
        _require(type(rows[JOB]) is p._DenseRows)
        with p.stream_projection_trial(jobs=True):
            checks = p._stream_checks(rows, manifest, sid, catalog)
            _require(set(checks) == p._STREAM_TABLES | {JOB})
        report["manifest"] = manifest.sha256
        report["inventory"] = {t.table: t.rows for t in manifest.tables}
        trials = report["trials"] = []
        for modes in (MODES, MODES[::-1]):
            for mode in modes:
                trials.append(measure(write, cur, sid, rows, manifest, catalog, mode))
        _require(len({(r["payload_bytes"], r["batches"]) for r in trials}) == 1)
        # Retain the unmodified complete write and post-commit readback before promotion.
        write(cur, sid, rows, manifest, catalog)

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", inspect),
    ):
        data, _ = _worker(params)
    _require(report and data["fleet_counts"]["all_jobs"] == report["inventory"][JOB] == 4688)
    return {**report, "fleet": data["fleet_counts"], "peak_mib": peak_rss_mb()}


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never include source values or credentials
            result = {
                "error": error_code(exc),
                "frames": [
                    (Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)
                ],
            }
    else:
        result = run(module="evidence.30.checked_jobs.compare")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
