"""Measure insert plus manifest verification on identical disposable SQL data."""

import os
import sys
from contextlib import nullcontext
from dataclasses import replace
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, snapshot_progress, sql
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from .compare import _TABLES, Observe, check, run


def compare(params):
    _require(params["role"] == "source" and params["step"] == "acquire_admit")
    original = p.write_projections
    samples = {}
    faults = []

    def write(cursor, sid, rows, manifest, catalog):
        proofs = {entry.table: entry for entry in manifest.tables}
        _require(p.projection_manifest(rows) == manifest)

        def insert(cur, cat, name, values, **kwargs):
            if name not in _TABLES:
                return sql.bulk_insert(cur, cat, name, values, **kwargs)
            _require(cur is cursor and cat is catalog and name not in samples)
            _require(type(values) is sql._ScalarRows and type(rows[name]) is p._DenseRows)
            entry = proofs[name]
            inventory = p.ProjectionManifest((entry,), tuple(sorted(p._keys().keys() - {name})))
            target = catalog.resolve(name)
            trials = []

            def rollback():
                cursor.execute("ROLLBACK TRANSACTION OrderedStream")
                cursor.execute(f"SELECT COUNT_BIG(*) FROM {target} WHERE SnapshotId=%s", (sid,))
                _require(cursor.fetchone() == (0,))

            def measure(mode, expected):
                observed = Observe(cursor)
                options = mode != "plain"
                checked = mode == "stream"
                with (
                    patch.object(p, "bulk_insert", sql.bulk_insert),
                    snapshot_progress.observe(None),
                    p.stream_projection_trial() if checked else nullcontext(),
                    sql.snapshot_insert_trial(lookahead=options, adaptive_gzip=options),
                    sql.observe_bulk_inserts() as inserts,
                ):
                    wall, cpu = perf_counter_ns(), process_time_ns()
                    original(observed, sid, {name: rows[name]}, expected, catalog)
                    elapsed, used = perf_counter_ns() - wall, process_time_ns() - cpu
                _require(len(inserts) == 1 and inserts[0]["rows"] == entry.rows)
                return {
                    "mode": mode,
                    "wall_ns": elapsed,
                    "cpu_ns": used,
                    "driver_ns": observed.driver_ns,
                    "payload_bytes": observed.payload_bytes,
                    "packed": observed.packed,
                    "batches": inserts[0]["batches"],
                    "rows": entry.rows,
                }

            with snapshot_progress.observe(None):
                if name == "focus.SnapshotEdge":
                    cursor.execute("SAVE TRANSACTION OrderedStream")
                    altered = replace(inventory, tables=(replace(entry, sha256="0" * 64),))
                    try:
                        measure("stream", altered)
                    except sql.SqlError as exc:
                        _require(str(exc) == "PROJECTION_READBACK_MISMATCH")
                    else:
                        raise RuntimeError("MISMATCH_ACCEPTED")
                    cursor.execute(f"SELECT COUNT_BIG(*) FROM {target} WHERE SnapshotId=%s", (sid,))
                    partial = cursor.fetchone()[0]
                    _require(0 < partial < entry.rows)
                    rollback()
                    faults.append({"table": name, "before_rollback": partial, "after_rollback": 0})
                modes = ("plain", "ahead_gzip", "stream")
                for i in range(len(modes)):
                    for mode in modes[i:] + modes[:i]:
                        cursor.execute("SAVE TRANSACTION OrderedStream")
                        trial = measure(mode, inventory)
                        check(cursor, catalog, entry, sid)
                        rollback()
                        trials.append(trial)
            samples[name] = {"sha256": entry.sha256, "trials": trials}
            return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", write),
    ):
        data, _ = _worker(params)
    _require(
        samples.keys() == _TABLES and len(faults) == 1 and data["fleet_counts"]["all_jobs"] == 4688
    )
    return {
        "tables": samples,
        "fleet": data["fleet_counts"],
        "faults": faults,
        "peak_mib": peak_rss_mb(),
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never publish values or credentials
            result = {"error": error_code(exc)}
    else:
        result = run(module="evidence.30.transport_next.stream")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
