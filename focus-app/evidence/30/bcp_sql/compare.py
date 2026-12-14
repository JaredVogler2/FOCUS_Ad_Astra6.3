"""Disposable restricted SQL study. Never use BCP directly on a FOCUS table."""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns, process_time_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections as p
from focus.data import snapshot_builder, sql
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb
from tools.benchmark_cycle import _require, _worker

from ..set_insert.compare import _TABLES, _Layout, _readback
from ..transport_next.compare import run
from ..typed_sql import compare as base

MODES = ("array", "bcp", "bcp", "array")
HEAP = "#FocusSet"
MAX_BYTES = 4 << 20
MAX_ROWS = 10000


def field(column):
    name = column.quoted
    ty = column.sql_type
    kind, _, arg = ty.partition("(")
    if kind in ("nvarchar", "varchar", "char"):
        width = arg[:-1]
        if width != "max":
            width = str(int(width) + 1)
        dtype = "nvarchar" if kind == "nvarchar" else "varchar"
        return f"{name} {dtype}({width})", f"LEFT({name},LEN({name})-1)", True
    if kind in ("date", "datetime2"):
        return f"{name} varchar(32)", f"CONVERT({ty},{name},126)", False
    _require(ty in ("bit", "smallint", "int"), "UNSUPPORTED_COLUMN")
    return f"{name} {ty}", name, False


def batches(layout, values, sid, *, limit=MAX_BYTES, count=MAX_ROWS):
    fields = layout.fields
    _require(layout.name in _TABLES and fields == p._fields(layout.name))
    sql._converter(fields[0])(sid)
    formatters = [(c.name, c.nullable, sql._converter(c)) for c in fields[1:]]
    text = [i for i, c in enumerate(fields[1:]) if field(c)[2]]
    rows = sql._bulk_values(values, fields, layout.name, sid, formatters)
    # Preserve the reference's logical 4 MiB JSON cap and batch boundaries.
    encode = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode
    size = 2
    batch = []
    for row in rows:
        length = len(encode(row))
        _require(length + 2 <= limit, "ROW_TOO_LARGE")
        if batch and (len(batch) == count or size + 1 + length > limit):
            yield batch, size
            batch = []
            size = 2
        size += bool(batch) + length
        bound = list(row)
        for i in text:
            if bound[i] is not None:
                bound[i] += "#"
        batch.append(bound)
    if batch:
        yield batch, size


def send(cur, name, batch):
    _require(name in (HEAP, "#FocusBcpProbe") and 0 < len(batch) <= MAX_ROWS)
    # FreeTDS requires the affected row count when ending BCP. Failures must
    # abort this private worker transaction and close its only connection.
    cur.execute("SET NOCOUNT OFF")
    cur.connection.bulk_copy(name, batch, batch_size=MAX_ROWS)
    cur.execute("SET NOCOUNT ON")


def probe(cur, owner):
    cur.execute("SAVE TRANSACTION BcpProbe")
    cur.execute(
        "CREATE TABLE #FocusBcpProbe (id int NOT NULL, raw varchar(10), "
        "a varchar(11), b nvarchar(max), c varchar(32))"
    )
    items = [None, "", "z ", "a#", " # ", "t"]
    unicode = [None, "", "a ", "Δ", "😄", " 😄" * 9000 + "  "]
    stamp = "2026-12-10T12:03:04.510385"
    send(
        cur,
        "#FocusBcpProbe",
        [
            [
                i,
                v,
                v + "#" if v is not None else None,
                u + "#" if u is not None else None,
                stamp if i else None,
            ]
            for i, (v, u) in enumerate(zip(items, unicode, strict=True))
        ],
    )
    cur.execute(
        "SELECT id,CONVERT(varbinary(max),raw),CONVERT(varbinary(max),LEFT(a,LEN(a)-1)),"
        "CONVERT(varbinary(max),LEFT(b,LEN(b)-1)),"
        "CONVERT(varchar(32),CONVERT(datetime2(6),c,126),126) FROM #FocusBcpProbe ORDER BY id"
    )
    rows = cur.fetchall()
    _require(len(rows) == len(items))
    for i, (key, _, a, b, c) in enumerate(rows):
        _require(i == key and c == (stamp if i else None))
        _require(a == (items[i].encode() if i else None))
        _require(b == (unicode[i].encode("utf-16le") if i else None))
    cur.execute("ROLLBACK TRANSACTION BcpProbe")
    cur.execute("SELECT OBJECT_ID('tempdb..#FocusBcpProbe','U'),@@OPTIONS & 512")
    _require(cur.fetchall() == [(None, 512)] and base.transaction(cur) == owner)
    return {
        "cases": len(items),
        "raw_empty_preserved": rows[1][1] == b"",
        "raw_space_preserved": rows[2][1] == b"z ",
        "protected_all": True,
    }


def sample(cur, catalog, entry, records, sid, mode, owner):
    if mode == "array":
        return base.sample(cur, catalog, entry, records, sid, mode, owner)
    _require(mode == "bcp")
    name = entry.table
    layout = _Layout(catalog, name)

    def count():
        cur.execute(f"SELECT COUNT_BIG(*) FROM {layout.target} WHERE SnapshotId=%s", (sid,))
        (row,) = cur.fetchall()
        return row[0]

    _require(base.transaction(cur) == owner and count() == 0)
    cur.execute("SAVE TRANSACTION BcpTrial")
    cpu, begin = process_time_ns(), perf_counter_ns()
    columns = [field(c) for c in layout.fields[1:]]
    definitions = ",".join(t + " NULL" for t, _, _ in columns)
    expressions = ",".join(e for _, e, _ in columns)
    cur.execute(f"CREATE TABLE {HEAP} ({definitions})")
    check = None
    if name in p._STREAM_TABLES:
        check = p._CheckedStream(records, entry)
        values = sql._ScalarRows(name, layout.fields, check.rows())
    else:
        values = p._insert_rows(name, records, sid, catalog)
    driver = total = size = 0
    ends = []
    for batch, length in batches(layout, values, sid):
        start = perf_counter_ns()
        send(cur, HEAP, batch)
        total += len(batch)
        size += length
        cur.execute(
            f"SELECT COUNT_BIG(*),@@SPID,@@TRANCOUNT,XACT_STATE(),CURRENT_TRANSACTION_ID(),"
            f"@@OPTIONS & 512 FROM {HEAP}"
        )
        _require(
            cur.fetchall() == [(total, *owner[0], owner[1], 512)] and not cur.nextset(),
            "BCP_SCOPE_OR_COUNT",
        )
        driver += perf_counter_ns() - start
        ends.append((total, size))
    _require((check is None or check.verified) and total == entry.rows == _TABLES[name])
    start = perf_counter_ns()
    cur.execute(
        f"INSERT INTO {layout.target} ({layout.names}) SELECT CONVERT(varchar(80),%s),"
        f"{expressions} FROM {HEAP}; SELECT @@ROWCOUNT,@@SPID,@@TRANCOUNT,XACT_STATE(),"
        "CURRENT_TRANSACTION_ID()",
        (sid,),
    )
    _require(
        cur.fetchall() == [(total, *owner[0], owner[1])] and not cur.nextset(), "BCP_TARGET_MISMATCH"
    )
    cur.execute(f"DROP TABLE {HEAP}")
    flush = perf_counter_ns() - start
    elapsed = perf_counter_ns() - begin
    used = process_time_ns() - cpu
    _require(base.transaction(cur) == owner)
    begin = perf_counter_ns()
    rows, digest = _readback(cur, layout, entry, sid)
    verify = perf_counter_ns() - begin
    begin = perf_counter_ns()
    cur.execute("ROLLBACK TRANSACTION BcpTrial")
    rollback = perf_counter_ns() - begin
    after = count()
    _require(after == 0 and base.transaction(cur) == owner)
    return {
        "mode": mode,
        "wall_ns": elapsed,
        "cpu_ns": used,
        "driver_ns": driver,
        "flush_ns": flush,
        "verify_ns": verify,
        "rollback_ns": rollback,
        "rows": rows,
        "sha256": digest,
        "after_rollback": after,
        "batch_ends": ends,
    }


def compare(params):
    _require(params["step"] == "acquire_admit" and params["role"] == "source")
    original = p.write_projections
    tables = {}
    diagnostics = {}

    def write(cursor, sid, rows, manifest, catalog):
        _require(p.projection_manifest(rows) == manifest)
        proofs = {entry.table: entry for entry in manifest.tables}
        owner = base.transaction(cursor)
        diagnostics.update(probe(cursor, owner))

        def insert(cur, cat, name, values, **kwargs):
            if name in _TABLES:
                _require(cur is cursor and cat is catalog and name not in tables)
                _require(kwargs == {"batch_rows": 10000, "common_id": sid})
                trials = tables[name] = [
                    sample(cur, cat, proofs[name], rows[name], sid, mode, owner) for mode in MODES
                ]
                for first, last in zip(trials[:2], reversed(trials[2:]), strict=True):
                    _require(first["batch_ends"] == last["batch_ends"])
            return sql.bulk_insert(cur, cat, name, values, **kwargs)

        with patch.object(p, "bulk_insert", insert):
            original(cursor, sid, rows, manifest, catalog)
        _require(base.transaction(cursor) == owner)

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
        "probe": diagnostics,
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
        result = run(module="evidence.30.bcp_sql.compare")
    sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
