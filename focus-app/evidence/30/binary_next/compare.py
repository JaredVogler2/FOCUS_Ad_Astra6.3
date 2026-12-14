"""Check binary parameters against plain and compressed JSON on a disposable replica."""

import os
import sys
from contextlib import nullcontext
from hashlib import sha256
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, snapshot_progress, sql, sql_binary
from focus.data.snapshot_store import Snapshots
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from ..transport_next.compare import _TABLES, check, run

_MODES = ("plain", "binary", "binary_gzip", "gzip")


def _measure(cur, cat, entry, records, sid, mode):
    binary = mode.startswith("binary")
    compressed = mode.endswith("gzip")
    payload = []
    rpc, execute = sql_binary._rpc, sql._execute

    def bound(c, name, data, common, size):
        payload.append(len(data))
        return rpc(c, name, data, common, size)

    def normal(c, text, params=()):
        if params:
            payload.append(len(params[-1]))
        return execute(c, text, params)

    with (
        sql.binary_insert_trial() if binary else nullcontext(),
        patch.object(sql_binary, "_rpc", bound),
        patch.object(sql, "_execute", normal),
    ):
        start, cpu = perf_counter_ns(), process_time_ns()
        result = sql.bulk_insert(
            cur,
            cat,
            entry.table,
            p._insert_rows(entry.table, records, sid, cat),
            batch_rows=10000,
            common_id=sid,
            compressed=compressed,
        )
        elapsed, used = perf_counter_ns() - start, process_time_ns() - cpu
    _require(result.rows == entry.rows and len(payload) == result.batches > 0)
    return {
        "mode": mode,
        "wall_ns": elapsed,
        "cpu_ns": used,
        "payload_bytes": sum(payload),
        "batches": result.batches,
        "json_bytes": result.json_bytes,
        "rows": result.rows,
    }


def _boundary(cur):
    # Read-only parameter probe of the pinned driver's default vs explicit binding.
    from pymssql import _mssql

    cur.execute(
        "CREATE PROCEDURE #WireProbe @data varbinary(max) AS BEGIN SET NOCOUNT ON; "
        "SELECT DATALENGTH(@data),HASHBYTES('SHA2_256',@data); END"
    )
    rows = []
    for size in (8000, 8001, 4000000):
        data = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
        cur.callproc("#WireProbe", (data,))
        length, digest = cur.fetchone()
        _require(0 < length <= size and digest == sha256(data[:length]).digest())
        conn = cur.connection._conn
        proc = conn.init_procedure("#WireProbe")
        proc.bind(data, _mssql.SQLIMAGE)
        proc.execute()
        _require(
            list(conn.get_iterator(row_format=_mssql.ROW_FORMAT_TUPLE))
            == [(size, sha256(data).digest())]
        )
        _require(conn.nextresult() is None)
        rows.append({"sent": size, "default": length, "large": size})
    cur.execute("DROP PROCEDURE #WireProbe")
    return rows


def _fault(cur, cat, entry, records, sid):
    # Change only the hash returned by SQL. The first real batch must be in
    # the transaction, but cannot be acknowledged as correct by the writer.
    with patch.object(
        sql_binary,
        "_PROOF",
        sql_binary._PROOF.replace("HASHBYTES('SHA2_256',@data)", "CONVERT(binary(32),0x00)"),
    ):
        try:
            _measure(cur, cat, entry, records, sid, "binary")
        except sql.SqlError as exc:
            _require(exc.code == "BATCH_TRANSPORT_MISMATCH")
        else:
            raise ValueError("FALSE_ACKNOWLEDGEMENT")


def compare(params):
    _require(params["role"] == "source" and params["step"] == "acquire_admit")
    original, snapshot = p.write_projections, Snapshots._sql_insert
    samples, faults, uploads, boundary = {}, [], [], []

    def upload(store, cur, sid, fields, content, compressed):
        with snapshot_progress.observe(None):
            boundary.extend(_boundary(cur))
            for modes in (("plain", "binary"), ("binary", "plain")) * 2:
                for mode in modes:
                    cur.execute("SAVE TRANSACTION PayloadTrial")
                    with sql.binary_insert_trial() if mode == "binary" else nullcontext():
                        start = perf_counter_ns()
                        snapshot(store, cur, sid, fields, content, compressed)
                        elapsed = perf_counter_ns() - start
                    target = store.store.resolve("focus.Snapshot")
                    cur.execute(
                        f"SELECT DATALENGTH(PayloadGzip), HASHBYTES('SHA2_256',PayloadGzip) FROM {target} WHERE SnapshotId=%s",
                        (sid,),
                    )
                    _require(cur.fetchall() == [(len(compressed), sha256(compressed).digest())])
                    cur.execute("ROLLBACK TRANSACTION PayloadTrial")
                    cur.execute(f"SELECT COUNT_BIG(*) FROM {target} WHERE SnapshotId=%s", (sid,))
                    _require(cur.fetchone() == (0,))
                    uploads.append({"mode": mode, "wall_ns": elapsed, "payload_bytes": len(compressed)})
        with sql.binary_insert_trial():
            snapshot(store, cur, sid, fields, content, compressed)

    def write(cursor, sid, rows, manifest, catalog):
        proofs = {entry.table: entry for entry in manifest.tables}
        _require(p.projection_manifest(rows) == manifest)

        def insert(cur, cat, name, values, **kwargs):
            if name in _TABLES:
                _require(cur is cursor and cat is catalog and name not in samples)
                entry, records = proofs[name], rows[name]
                target = catalog.resolve(name)
                trials = []

                def count():
                    cur.execute(f"SELECT COUNT_BIG(*) FROM {target} WHERE SnapshotId=%s", (sid,))
                    return cur.fetchone()[0]

                def rollback():
                    cur.execute("ROLLBACK TRANSACTION BatchTrial")
                    _require(count() == 0)

                with snapshot_progress.observe(None):
                    if name == "focus.SnapshotEdge":
                        cur.execute("SAVE TRANSACTION BatchTrial")
                        _fault(cur, cat, entry, records, sid)
                        partial = count()
                        _require(0 < partial < entry.rows)
                        rollback()
                        faults.append(
                            {
                                "before_rollback": partial,
                                "after_rollback": 0,
                                "error": "BATCH_TRANSPORT_MISMATCH",
                            }
                        )
                    for i in range(len(_MODES)):
                        for mode in _MODES[i:] + _MODES[:i]:
                            cur.execute("SAVE TRANSACTION BatchTrial")
                            result = _measure(cur, cat, entry, records, sid, mode)
                            check(cur, cat, entry, sid)
                            rollback()
                            trials.append(result)
                _require(len({(r["rows"], r["batches"], r["json_bytes"]) for r in trials}) == 1)
                samples[name] = {"sha256": entry.sha256, "trials": trials}
            with sql.binary_insert_trial():
                return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(Snapshots, "_sql_insert", upload),
        patch.object(p, "write_projections", write),
    ):
        data, _ = _worker(params)
    _require(
        samples.keys() == _TABLES
        and len(faults) == 1
        and len(uploads) == 8
        and data["fleet_counts"]["all_jobs"] == 4688
    )
    return {
        "tables": samples,
        "fleet": data["fleet_counts"],
        "peak_mib": peak_rss_mb(),
        "faults": faults,
        "boundary": boundary,
        "uploads": uploads,
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - output bounded codes only
            result = {"error": error_code(exc)}
    else:
        result = run(module="evidence.30.binary_next.compare")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
