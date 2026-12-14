"""Disposable SQL experiment. Compare checked OPENJSON batches and one indexed INSERT."""

import os
import sys
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, snapshot_progress, sql
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from ..transport_next.compare import run

_TABLES = {"focus.SnapshotJob": 4688, "focus.SnapshotPhase": 10248, "focus.SnapshotEdge": 22004}
_MODES = ("direct", "heap", "heap", "direct")
_HEAP = "[#FocusSet]"
_TRANSACTION = "@@SPID,@@TRANCOUNT,XACT_STATE()"


class _Layout:
    """Route one validated, complete layout to a local heap on the owner's session."""

    def __init__(self, catalog, name):
        _require(name in _TABLES)
        self.name = name
        self.target = catalog.resolve(name)
        self.fields = catalog.bulk_columns(name)
        _require(self.fields == p._fields(name) and self.fields[0].name == "SnapshotId")
        self.names = ",".join(c.quoted for c in self.fields)

    def resolve(self, name):
        _require(name == self.name)
        return _HEAP

    def bulk_columns(self, name, columns=None):
        _require(name == self.name and columns is None)
        return self.fields

    def create(self, cur):
        # Preserve the destination's data types, collation and nullability.
        # SELECT INTO does not copy its keys, constraints or secondary indexes.
        cur.execute(f"SELECT TOP (0) {self.names} INTO {_HEAP} FROM {self.target}")

    def flush(self, cur, rows, owner):
        # The scope was bound by the checked procedure on each batch. Copy it
        # with all the other values, without adding, filtering or re-binding.
        cur.execute(
            f"INSERT INTO {self.target} ({self.names}) SELECT {self.names} FROM {_HEAP}; "
            f"SELECT @@ROWCOUNT,{_TRANSACTION}"
        )
        _require(cur.fetchall() == [(rows, *owner)] and not cur.nextset(), "SET_INSERT_MISMATCH")


class _Batches:
    """Match the application's per-batch driver timer, inside the bulk interval."""

    def __init__(self, name):
        self.name = name
        self.driver_ns = 0
        self.ends = []

    def table(self, name):
        _require(name == self.name)
        return self.record

    def record(self, rows, batches, size, ns):
        _require(batches == len(self.ends) + 1 and ns > 0)
        self.ends.append((rows, size))
        self.driver_ns += ns


def _owner(cur):
    cur.execute(
        f"SELECT {_TRANSACTION},IS_ROLEMEMBER('focus_source_worker'),"
        "IS_SRVROLEMEMBER('sysadmin'),IS_MEMBER('db_owner'),DB_NAME(),"
        "OBJECT_ID('tempdb..#FocusSet','U')"
    )
    (row,) = cur.fetchall()
    _require(row[0] > 0 and row[1:] == (1, 1, 1, 0, 0, "FOCUS_VERIFY", None), "SET_OWNER_MISMATCH")
    return row[:3]


def _readback(cur, layout, entry, sid):
    # Read all typed columns. The app's stored layout decodes nvarchar(max)
    # from UTF-16LE bytes to avoid split surrogate pairs in the driver.
    fields, _ = p._stored_layout(entry.table)
    order = ",".join(
        f"CONVERT(varbinary(max),{c.quoted})" if "char" in c.sql_type else c.quoted
        for c in p._key_fields(entry.table)[1:]
    )
    cur.execute(f"SELECT {fields} FROM {layout.target} WHERE SnapshotId=%s ORDER BY {order}", (sid,))
    result = p._digest_sql_rows(cur, entry.table, stored=True)
    _require(result == (entry.rows, entry.sha256), "SET_READBACK_MISMATCH")
    return result


def _trial(cur, catalog, entry, records, sid, mode, owner):
    name = entry.table
    _require(mode in _MODES and entry.rows == len(records) == _TABLES[name])
    layout = _Layout(catalog, name)

    def count():
        cur.execute(f"SELECT COUNT_BIG(*) FROM {layout.target} WHERE SnapshotId=%s", (sid,))
        (row,) = cur.fetchall()
        return row[0]

    _require(_owner(cur) == owner and count() == 0, "SET_INITIAL_STATE_MISMATCH")
    cur.execute("SAVE TRANSACTION SetTrial")
    observer = _Batches(name)
    with (
        snapshot_progress.observe(observer),
        sql.observe_bulk_inserts() as measured,
        sql.binary_insert_trial() as rpc,
    ):
        cpu, start = process_time_ns(), perf_counter_ns()
        if mode == "heap":
            layout.create(cur)
        load = perf_counter_ns()
        result = sql.bulk_insert(
            cur,
            layout if mode == "heap" else catalog,
            name,
            p._insert_rows(name, records, sid, catalog),
            batch_rows=10000,
            common_id=sid,
        )
        flush = perf_counter_ns()
        _require(
            result.rows == entry.rows == rpc["rows"]
            and result.batches == len(observer.ends) == rpc["inserts"] > 0
            and observer.ends[-1] == (result.rows, result.json_bytes)
            and rpc["batch_bytes"] == result.json_bytes,
            "SET_BATCH_MISMATCH",
        )
        if mode == "heap":
            layout.flush(cur, entry.rows, owner)
            cur.execute(f"DROP TABLE {_HEAP}")
        stop, used = perf_counter_ns(), process_time_ns() - cpu
    _require(
        len(measured) == 1
        and measured[0]["table"] == name
        and measured[0]["rows"] == result.rows
        and _owner(cur) == owner,
        "SET_OWNER_MISMATCH",
    )
    begin_read = perf_counter_ns()
    rows, digest = _readback(cur, layout, entry, sid)
    readback_ns = perf_counter_ns() - begin_read
    # A successful rollback of this savepoint also requires the same active
    # transaction. Failures escape to the repository's complete rollback.
    cur.execute("ROLLBACK TRANSACTION SetTrial")
    after = count()
    _require(after == 0 and _owner(cur) == owner, "SET_ROLLBACK_MISMATCH")
    return {
        "mode": mode,
        "wall_ns": stop - start,
        "cpu_ns": used,
        "setup_ns": load - start,
        "load_ns": flush - load,
        "driver_ns": observer.driver_ns,
        "finish_ns": stop - flush,
        "readback_ns": readback_ns,
        "batch_ends": observer.ends,
        "rows": rows,
        "sha256": digest,
        "json_bytes": result.json_bytes,
        "after_rollback": after,
    }


def summarize(samples):
    _require(samples.keys() == _TABLES.keys())
    totals = {mode: [] for mode in ("direct", "heap")}
    for name, trials in samples.items():
        _require(tuple(r["mode"] for r in trials) == _MODES)
        first = trials[0]
        for row in trials:
            _require(
                row["rows"] == _TABLES[name]
                and row["batch_ends"] == first["batch_ends"]
                and tuple(row["batch_ends"][-1]) == (row["rows"], row["json_bytes"])
                and row["sha256"] == first["sha256"]
                and len(row["sha256"]) == 64
                and row["after_rollback"] == 0
                and row["wall_ns"] == row["setup_ns"] + row["load_ns"] + row["finish_ns"]
                and 0 < row["driver_ns"] <= row["load_ns"]
                and min(row["cpu_ns"], row["readback_ns"]) > 0,
                "SET_RECEIPT_MISMATCH",
            )
    for i, mode in enumerate(_MODES):
        totals[mode].append(sum(trials[i]["wall_ns"] for trials in samples.values()))
    return {m: {"wall_ns": v, "median_ns": round(median(v))} for m, v in totals.items()}


def compare(params):
    _require(params["step"] == "acquire_admit" and params["role"] == "source")
    original = p.write_projections
    samples = {}

    def write(cursor, sid, rows, manifest, catalog):
        _require(p.projection_manifest(rows) == manifest)
        proofs = {entry.table: entry for entry in manifest.tables}
        owner = _owner(cursor)

        def insert(cur, cat, name, values, **kwargs):
            if name in _TABLES:
                _require(cur is cursor and cat is catalog and name not in samples)
                _require(kwargs == {"batch_rows": 10000, "common_id": sid})
                samples[name] = [
                    _trial(cur, cat, proofs[name], rows[name], sid, mode, owner) for mode in _MODES
                ]
            # Reuse the original (unconsumed) iterator for the committed write.
            result = sql.bulk_insert(cur, cat, name, values, **kwargs)
            if name in _TABLES:
                sample = samples[name][0]
                _require(
                    result
                    == sql.BulkResult(sample["rows"], len(sample["batch_ends"]), sample["json_bytes"])
                )
            return result

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)
        _require(_owner(cursor) == owner, "SET_OWNER_MISMATCH")

    with (
        patch.object(snapshot_builder, "_DENSE_JOBS", 1),
        patch.object(snapshot_builder, "_SHARED_JOBS", 1),
        patch.object(p, "write_projections", write),
        sql.binary_insert_trial() as committed,
    ):
        data, inserts = _worker(params)
    _require(data["fleet_counts"]["all_jobs"] == 4688 and committed["rows"] >= sum(_TABLES.values()))
    actual = [item for item in inserts if item["table"] in _TABLES]
    _require(len(actual) == 3 and {item["table"]: item["rows"] for item in actual} == _TABLES)
    return {
        "tables": samples,
        "summary": summarize(samples),
        "fleet": data["fleet_counts"],
        "committed_binary": committed,
        "committed_tables": actual,
        "peak_mib": peak_rss_mb(),
        "study_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
    }


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = compare(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - never report SQL values or login details
            result = {"error": error_code(exc)}
    else:
        result = run(module="evidence.30.set_insert.compare")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
