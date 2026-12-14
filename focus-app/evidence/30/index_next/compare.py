"""Test the indexed write plan without changing any type, constraint or receipt."""

import os
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, snapshot_progress, sql
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from ..set_insert.compare import _TABLES, _Batches, _Layout, _owner, _readback
from ..transport_next.compare import run

MODES = ("direct", "order", "table", "both", "both", "table", "order", "direct")
BASE = sql._insert_statement


def variant(layout, mode):
    """Constrain this research query change to the local three-table comparison."""
    table = layout.name
    keys = p._key_fields(table)
    _require(mode in MODES and keys == layout.fields[:2] and keys[0].name == "SnapshotId")

    def statement(target, fields, *, shared=False, compressed=False):
        _require(target == layout.target and fields == layout.fields and shared and not compressed)
        command = BASE(target, fields, shared=shared)
        head = "INSERT INTO " + target
        tail = "; SELECT @@ROWCOUNT;"
        _require(command.startswith(head + " (") and command.endswith(tail))
        if mode in ("table", "both"):
            command = command.replace(head, head + " WITH (TABLOCK)", 1)
        if mode in ("order", "both"):
            command = command.removesuffix(tail) + " ORDER BY " + keys[1].quoted + tail
        return command

    return statement


def sample(cur, catalog, entry, records, sid, mode, owner):
    name = entry.table
    layout = _Layout(catalog, name)

    def count():
        cur.execute(f"SELECT COUNT_BIG(*) FROM {layout.target} WHERE SnapshotId=%s", (sid,))
        (row,) = cur.fetchall()
        return row[0]

    _require(_owner(cur) == owner and not count())
    cur.execute("SAVE TRANSACTION IndexTrial")
    observer = _Batches(name)
    with (
        snapshot_progress.observe(observer),
        sql.observe_bulk_inserts() as measured,
        sql.binary_insert_trial() as rpc,
        patch.object(sql, "_insert_statement", variant(layout, mode)),
    ):
        cpu, begin = process_time_ns(), perf_counter_ns()
        if name in p._STREAM_TABLES:
            check = p._CheckedStream(records, entry)
            values = sql._ScalarRows(name, layout.fields, check.rows())
        else:
            check = None
            values = p._insert_rows(name, records, sid, catalog)
        result = sql.bulk_insert(cur, catalog, name, values, batch_rows=10000, common_id=sid)
        elapsed = perf_counter_ns() - begin
        used = process_time_ns() - cpu
        _require(
            (check is None or check.verified)
            and result.rows == entry.rows == rpc["rows"] == _TABLES[name]
            and result.batches == len(observer.ends) == rpc["inserts"] > 0
            and observer.ends[-1] == (result.rows, result.json_bytes)
            and rpc["batch_bytes"] == result.json_bytes
            and len(measured) == 1
            and _owner(cur) == owner
        )
    begin = perf_counter_ns()
    rows, digest = _readback(cur, layout, entry, sid)
    verify = perf_counter_ns() - begin
    begin = perf_counter_ns()
    cur.execute("ROLLBACK TRANSACTION IndexTrial")
    rollback = perf_counter_ns() - begin
    after = count()
    _require(after == 0 and _owner(cur) == owner)
    return {
        "mode": mode,
        "wall_ns": elapsed,
        "cpu_ns": used,
        "driver_ns": observer.driver_ns,
        "verify_ns": verify,
        "rollback_ns": rollback,
        "rows": rows,
        "sha256": digest,
        "after_rollback": after,
        "batch_ends": observer.ends,
    }


def compare(params):
    _require(params["step"] == "acquire_admit" and params["role"] == "source")
    original = p.write_projections
    tables = {}

    def write(cursor, sid, rows, manifest, catalog):
        _require(p.projection_manifest(rows) == manifest)
        proofs = {entry.table: entry for entry in manifest.tables}
        owner = _owner(cursor)

        def insert(cur, cat, name, values, **kwargs):
            if name in _TABLES:
                _require(cur is cursor and cat is catalog and name not in tables)
                _require(kwargs == {"batch_rows": 10000, "common_id": sid})
                trials = tables[name] = [
                    sample(cur, cat, proofs[name], rows[name], sid, mode, owner) for mode in MODES
                ]
                _require(all(r["batch_ends"] == trials[0]["batch_ends"] for r in trials))
            return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)
        _require(_owner(cursor) == owner)

    params["options"].update(binary_source=True, engine="native")
    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", write),
    ):
        data, inserts = _worker(params)
    _require(tables.keys() == _TABLES.keys())
    actual = [item for item in inserts if item["table"] in _TABLES]
    _require(len(actual) == 3 and {item["table"]: item["rows"] for item in actual} == _TABLES)
    return {
        "tables": tables,
        "fleet": data["fleet_counts"],
        "committed_binary": data["binary_source"],
        "committed_tables": actual,
        "peak_mib": peak_rss_mb(),
        "study_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - no SQL values or login details
            result = {"error": error_code(exc)}
    else:
        result = run(module="evidence.30.index_next.compare")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
