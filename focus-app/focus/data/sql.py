"""Bounded, parameterized JSON inserts for SQL Server read models.

Callers supply a cursor in their own transaction, verify the rows, then commit.
Any error invalidates the batch and must roll back that entire transaction.
No retry is performed inside a write.
"""

from __future__ import annotations

import gzip
import json
import re
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from threading import Event
from time import perf_counter_ns
from typing import Any
from uuid import UUID

from focus.data import snapshot_progress, sql_binary
from focus.data.catalog import Column, SqlCatalog
from focus.data.connection import SqlConnectionFactory, SqlError, retry_sql, sql_error
from focus.data.payloads import decode_payload, encode_payload, verify_readback
from focus.data.source_sql import (
    NotReadOnly,
    SchemaDrift,
    assert_read_only,
    describe_result,
    fetch_batches,
    landing_snapshot_transaction,
    open_source_query,
    reference_query,
    revision_sort_key,
    source_sort_key,
)
from focus.data.sql_binary import binary_insert_trial

__all__ = [
    "BulkResult",
    "NotReadOnly",
    "SchemaDrift",
    "SqlCatalog",
    "SqlConnectionFactory",
    "SqlError",
    "assert_read_only",
    "binary_insert_trial",
    "bulk_insert",
    "decode_payload",
    "describe_result",
    "encode_payload",
    "fetch_batches",
    "landing_snapshot_transaction",
    "observe_bulk_inserts",
    "open_source_query",
    "reference_query",
    "retry_sql",
    "revision_sort_key",
    "snapshot_insert_trial",
    "source_sort_key",
    "verify_readback",
]

_INT = {
    "tinyint": (0, 255),
    "smallint": (-32768, 32767),
    "int": (-(2**31), 2**31 - 1),
    "bigint": (-(2**63), 2**63 - 1),
}


@dataclass(frozen=True, slots=True)
class BulkResult:
    rows: int
    batches: int
    json_bytes: int


_bulk_observer = ContextVar("bulk_insert_observer", default=None)
_snapshot_trial = ContextVar("snapshot_insert_trial", default=(False, False))


@contextmanager
def snapshot_insert_trial(*, lookahead: bool = False, adaptive_gzip: bool = False):
    """Opt in to either experiment for dense scalar snapshot inserts in this context.

    Checked job bindings may use lookahead only. Other mappings and explicitly
    compressed calls keep their original behavior.
    The caller still owns the transaction and must roll it back on any error.
    """
    if type(lookahead) is not bool or type(adaptive_gzip) is not bool:
        raise ValueError("INVALID_SNAPSHOT_INSERT_TRIAL")
    token = _snapshot_trial.set((lookahead, adaptive_gzip))
    try:
        yield
    finally:
        _snapshot_trial.reset(token)


@contextmanager
def observe_bulk_inserts():
    """Measure successful calls in this context, including encoding and driver time.

    Records are per invocation and contain no values or connection details. The
    caller must check the enclosing transaction before reporting committed rows.
    """
    measurements = []
    token = _bulk_observer.set(measurements)
    try:
        yield measurements
    finally:
        _bulk_observer.reset(token)


def _decimal_text(value: Any, precision: int, scale: int) -> str:
    if type(value) is str and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
        value = Decimal(value)
    if type(value) is int:
        value = Decimal(value)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise SqlError("INVALID_DECIMAL")
    if value.is_zero():
        return "0"
    if value.adjusted() >= precision - scale or value.as_tuple().exponent < -scale:
        raise SqlError("DECIMAL_OUT_OF_RANGE")
    return format(value, "f")


def _converter(column: Column):
    """Compile per-column checks once. Never rely on truncating OPENJSON casts."""
    sql_type = column.sql_type.lower()
    kind, _, args = sql_type.partition("(")
    args = args.rstrip(")")
    if kind in _INT:
        low, high = _INT[kind]

        def convert(v):
            if type(v) is not int or not low <= v <= high:
                raise SqlError("INVALID_INTEGER")
            return v
    elif kind == "bit":

        def convert(v):
            if type(v) is not bool:
                raise SqlError("INVALID_BIT")
            return v
    elif kind in {"varchar", "char", "nvarchar", "nchar"}:
        size = None if args == "max" else int(args)
        unicode = kind.startswith("n")
        fixed = kind in {"char", "nchar"}

        def convert(v):
            if type(v) is not str or "\0" in v:
                raise SqlError("INVALID_TEXT")
            length = len(v)
            if not v.isascii():
                if not unicode:
                    # No target code page is assumed for varchar.
                    raise SqlError("UNVERIFIED_CODEPAGE")
                try:
                    length = len(v.encode("utf-16-le")) // 2
                except UnicodeError:
                    raise SqlError("INVALID_TEXT") from None
            if size is not None and (length > size or (fixed and length != size)):
                raise SqlError("INVALID_LENGTH")
            return v
    elif kind == "decimal":
        precision, scale = map(int, args.split(","))

        def convert(v):
            return _decimal_text(v, precision, scale)
    elif kind in {"datetime2", "datetimeoffset"}:
        unit = 10 ** max(0, 6 - int(args))

        def convert(v):
            if type(v) is not datetime or v.utcoffset() is None or v.microsecond % unit:
                raise SqlError("INVALID_INSTANT")
            stamp = v.astimezone(UTC)
            if kind == "datetime2":
                stamp = stamp.replace(tzinfo=None)
            return stamp.isoformat()
    elif kind == "date":

        def convert(v):
            if type(v) is not date:
                raise SqlError("INVALID_DATE")
            return v.isoformat()
    elif kind in {"varbinary", "binary"}:
        size = None if args == "max" else int(args)

        def convert(v):
            if type(v) is not bytes or (
                size is not None and (len(v) > size or (kind == "binary" and len(v) != size))
            ):
                raise SqlError("INVALID_BINARY")
            return v.hex()
    elif kind == "uniqueidentifier":

        def convert(v):
            if not isinstance(v, UUID):
                raise SqlError("INVALID_IDENTIFIER")
            return str(v)
    else:
        raise SqlError("UNSUPPORTED_SQL_TYPE")
    return convert


def _insert_statement(
    target: str, columns: tuple[Column, ...], *, shared: bool = False, compressed: bool = False
) -> str:
    declarations = []
    projection = []
    if shared:
        # Bind once, including the explicit type, for the whole plan or snapshot.
        projection.append(f"CONVERT({columns[0].sql_type},%s)")
    for index, column in enumerate(columns[1:] if shared else columns):
        binary = column.sql_type.startswith(("binary(", "varbinary("))
        kind = "varchar(max)" if binary else column.sql_type
        declarations.append(f"{column.quoted} {kind} 'strict $[{index}]'")
        projection.append(f"CONVERT({column.sql_type},{column.quoted},2)" if binary else column.quoted)
    names = ",".join(c.quoted for c in columns)
    # JSON is guaranteed ASCII. Capture those exact bytes in VARCHAR before
    # OPENJSON expands escapes. Casting these UTF-8 bytes to NVARCHAR corrupts them.
    batch = "CONVERT(varchar(max), DECOMPRESS(%s))" if compressed else "%s"
    return (
        f"INSERT INTO {target} ({names}) "
        f"SELECT {','.join(projection)} FROM OPENJSON({batch}) WITH ({','.join(declarations)}); "
        "SELECT @@ROWCOUNT;"
    )


def _execute(cursor, sql, params=()):
    try:
        if params:
            cursor.execute(sql, params)
        else:
            cursor.execute(sql)
        return cursor.fetchone()
    except Exception as exc:  # noqa: BLE001 - driver exception classes differ
        error = sql_error(exc)
    raise error


@dataclass(frozen=True, slots=True)
class _ScalarRows:
    """Internal dense snapshot source bound to its complete DDL field order."""

    target: str
    fields: tuple[Column, ...]
    records: Iterable[tuple]


@dataclass(frozen=True, slots=True)
class _JobBindings:
    """A checked snapshot job iterator. Retain every mapping conversion below."""

    fields: tuple[Column, ...]
    records: Iterable[Mapping[str, Any]]

    def __iter__(self):
        return iter(self.records)


def _bulk_values(rows, fields, target, common_id, formatters):
    shared = common_id is not None
    if type(rows) is _ScalarRows:
        # Never infer SQL field order from arbitrary tuples. Require the exact
        # projection layout, including types and nullability, and no coercions.
        scalar = {"char", "varchar", "nchar", "nvarchar", "bit", *_INT}
        if (
            not shared
            or rows.target != target
            or fields != rows.fields
            or fields[0].name != "SnapshotId"
            or any(c.sql_type.partition("(")[0] not in scalar for c in fields)
        ):
            raise SqlError("ROW_SHAPE_MISMATCH")
        prior = None
        for row in rows.records:
            if type(row) is not tuple or len(row) != len(fields):
                raise SqlError("ROW_SHAPE_MISMATCH")
            if type(row[0]) is not str or row[0] != common_id:
                raise SqlError("BATCH_SCOPE_MISMATCH")
            values = row[1:]
            # As for the scalar manifest, only previously validated immutable
            # values of exactly the same type in the same column can repeat.
            for i, (_, nullable, convert) in enumerate(formatters):
                value = values[i]
                if prior is not None:
                    old = prior[i]
                    if value is old or (type(value) is type(old) and value == old):
                        continue
                if value is None:
                    if not nullable:
                        raise SqlError("REQUIRED_VALUE_MISSING")
                else:
                    convert(value)
            prior = values
            yield values
        return

    for row in rows:
        if not isinstance(row, Mapping) or len(row) != len(fields):
            raise SqlError("ROW_SHAPE_MISMATCH")
        if shared:
            value = row.get(fields[0].name)
            if type(value) is not str or value != common_id:
                raise SqlError("BATCH_SCOPE_MISMATCH")
        values = []
        for name, nullable, convert in formatters:
            try:
                value = row[name]
            except KeyError:
                raise SqlError("ROW_SHAPE_MISMATCH") from None
            if value is None:
                if not nullable:
                    raise SqlError("REQUIRED_VALUE_MISSING")
                values.append(None)
            else:
                values.append(convert(value))
        yield values


def _adaptive_payload(text, overhead):
    """Use gzip only for a strictly shorter statement with pymssql's literal quoting."""
    packed = gzip.compress(text.encode("ascii"), compresslevel=1, mtime=0)
    # N'...' doubles each apostrophe. The zero timestamp in the gzip header
    # guarantees binary quoting as 0x followed by two hex digits per byte.
    if overhead + 2 + 2 * len(packed) < 3 + len(text) + text.count("'"):
        return packed
    return text


def _json_batches(values, batch_rows, max_json_bytes, overhead, stop):
    """Produce immutable parameters without access to the transaction or cursor."""
    encode = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode
    pending = []
    used = 2

    def finish():
        count = len(pending)
        text = "[" + ",".join(pending) + "]"
        pending.clear()
        payload = text if overhead is None else _adaptive_payload(text, overhead)
        return count, len(text), payload

    for row in values:
        if stop is not None and stop.is_set():
            return
        text = encode(row)
        if len(text) + 2 > max_json_bytes:
            raise SqlError("ROW_TOO_LARGE")
        if pending and (len(pending) >= batch_rows or used + 1 + len(text) > max_json_bytes):
            yield finish()
            used = 2
        used += len(text) + bool(pending)
        pending.append(text)
    if pending:
        yield finish()


@contextmanager
def _prepared_batches(values, batch_rows, max_json_bytes, overhead, lookahead):
    if not lookahead:
        yield _json_batches(values, batch_rows, max_json_bytes, overhead, None)
        return

    stop = Event()
    source = _json_batches(values, batch_rows, max_json_bytes, overhead, stop)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="snapshot-json")

    def ahead():
        # Only one next() may run while the owner submits the current batch.
        # Reading through EOF also propagates late provider/count failures.
        pending = pool.submit(next, source, None)
        while (batch := pending.result()) is not None:
            pending = pool.submit(next, source, None)
            yield batch

    try:
        yield ahead()
    finally:
        stop.set()
        pool.shutdown(wait=True, cancel_futures=True)
        source.close()


def bulk_insert(
    cursor,
    catalog: SqlCatalog,
    target: str,
    rows: Iterable[Mapping[str, Any]] | _ScalarRows,
    *,
    columns: Iterable[str] | None = None,
    batch_rows: int = 5000,
    max_json_bytes: int = 4 * 1024 * 1024,
    common_id: str | None = None,
    compressed: bool = False,
) -> BulkResult:
    """Insert through pymssql using a JSON array of ordered rows.

    The byte limit is on unescaped ASCII JSON before driver quoting. The database
    enforces roles and key uniqueness. Preserve SQL NULL separately from empty text.
    Optional common_id requires the initial PlanId or SnapshotId on *every* input
    to equal that value. Readiness gaps use their owning SourceRunId instead.
    Compression leaves the uncompressed JSON cap unchanged.
    """
    observer = _bulk_observer.get()
    started = perf_counter_ns() if observer is not None else None
    if type(batch_rows) is not int or not 1 <= batch_rows <= 10000:
        raise SqlError("BATCH_ROW_LIMIT")
    if type(max_json_bytes) is not int or not 2 <= max_json_bytes <= 16 * 1024 * 1024:
        raise SqlError("BATCH_BYTE_LIMIT")
    fields = catalog.bulk_columns(target, columns)
    if type(rows) is _JobBindings and (
        columns is not None
        or target != "focus.SnapshotJob"
        or common_id is None
        or fields != rows.fields
    ):
        raise SqlError("ROW_SHAPE_MISMATCH")
    if type(rows) is _ScalarRows and columns is not None:
        raise SqlError("ROW_SHAPE_MISMATCH")
    shared = common_id is not None
    if type(compressed) is not bool:
        raise SqlError("BATCH_COMPRESSION_INVALID")
    if shared:
        if (
            len(fields) < 2
            or (
                fields[0].name not in {"PlanId", "SnapshotId"}
                and (target != "focus.ReadinessGap" or fields[0].name != "SourceRunId")
            )
            or fields[0].sql_type.lower() != "varchar(80)"
            or fields[0].nullable
        ):
            raise SqlError("BATCH_SCOPE_INVALID")
        _converter(fields[0])(common_id)
    resolved = catalog.resolve(target)
    statement = _insert_statement(resolved, fields, shared=shared, compressed=compressed)
    lookahead = adaptive = False
    if type(rows) is _ScalarRows and shared and not compressed:
        lookahead, adaptive = _snapshot_trial.get()
    elif type(rows) is _JobBindings and not compressed:
        lookahead, _ = _snapshot_trial.get()
    packed_statement = statement
    overhead = None
    if adaptive:
        packed_statement = _insert_statement(resolved, fields, shared=True, compressed=True)
        overhead = len(packed_statement) - len(statement)
    formatters = [(c.name, c.nullable, _converter(c)) for c in (fields[1:] if shared else fields)]
    report = snapshot_progress.table_observer(target)
    count = batches = total = 0
    rpc = sql_binary.enabled()
    installed = []
    values = _bulk_values(rows, fields, target, common_id, formatters)
    with _prepared_batches(values, batch_rows, max_json_bytes, overhead, lookahead) as prepared:
        for size, used, payload in prepared:
            if not batches:
                tx = _execute(cursor, "SELECT @@TRANCOUNT, XACT_STATE()")
                if not tx or tx[0] < 1 or tx[1] != 1:
                    raise SqlError("TRANSACTION_REQUIRED")
            if compressed:
                payload = gzip.compress(payload.encode("ascii"), compresslevel=1, mtime=0)
            command = packed_statement if type(payload) is bytes else statement
            start = perf_counter_ns() if report else None
            if rpc:
                packed = type(payload) is bytes
                if packed not in installed:
                    sql_binary.create(cursor, command, shared, packed)
                    installed.append(packed)
                data = payload if packed else payload.encode("ascii")
                sql_binary.send(cursor, common_id, data, size, packed)
            else:
                params = (common_id, payload) if shared else (payload,)
                result = _execute(cursor, command, params)
                if not result or result[0] != size:
                    raise SqlError("INSERT_COUNT_MISMATCH")
            count += size
            batches += 1
            total += used
            if report:
                report(count, batches, total, perf_counter_ns() - start)
    for packed in installed:
        sql_binary.drop(cursor, packed)
    if observer is not None:
        elapsed = perf_counter_ns() - started
        observer.append(
            {
                "table": target,
                "rows": count,
                "batches": batches,
                "json_bytes": total,
                "elapsed_ns": elapsed,
                "rows_per_second": f"{count * 1_000_000_000 / elapsed:.2f}"
                if count and elapsed
                else None,
            }
        )
    return BulkResult(count, batches, total)
