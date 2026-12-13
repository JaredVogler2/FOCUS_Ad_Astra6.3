"""Read-only, catalog-checked SQL Server input projections and streaming reads."""

from __future__ import annotations

import re
from contextlib import closing, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from focus.data.catalog import SqlCatalog
from focus.data.connection import SqlError

if TYPE_CHECKING:
    from focus.data.discovery_store import ObservedColumn

_START = re.compile(r"^\s*(?:--[^\r\n]*\r?\n\s*)*(?:SELECT|WITH)\b", re.IGNORECASE)
_FORBIDDEN = re.compile(
    r"\b(?:INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|EXEC(?:UTE)?|GRANT|REVOKE|"
    r"DENY|INTO|OPENQUERY|OPENROWSET|OPENDATASOURCE|BULK|SET|USE|DBCC|BACKUP|RESTORE|"
    r"WAITFOR|BEGIN|COMMIT|ROLLBACK|SHUTDOWN|KILL|RAISERROR|THROW|NEXT\s+VALUE)\b",
    re.IGNORECASE,
)
_IDENTIFIER = re.compile(r"[a-zA-Z][a-zA-Z0-9_]{0,127}")
_PARAMS = re.compile(r"@(Feed|CutoffUtc|ScopeKey)\b")
_RECEIPT = "focus_stage.ProducerReceipt"
_SNAPSHOT = ContextVar("focus_landing_snapshot", default=None)


class NotReadOnly(SqlError):
    def __init__(self):
        super().__init__("NOT_READ_ONLY")


class SchemaDrift(SqlError):
    def __init__(self, column):
        super().__init__("SCHEMA_DRIFT")
        self.column = column


def assert_read_only(sql: str) -> None:
    """Guard the generated queries. SQL object and column checks remain separate."""
    start = _START.match(sql) if type(sql) is str else None
    if not start:
        raise NotReadOnly()
    body = sql[start.end() :].rstrip().removesuffix(";")
    if (
        any(token in body for token in (";", "--", "/*", "*/", "\0"))
        or _FORBIDDEN.search(body)
        or not body.strip()
    ):
        raise NotReadOnly()


@lru_cache(maxsize=1)
def _catalog():
    return SqlCatalog(Path(__file__).resolve().parents[2])


def _quote(name):
    if not _IDENTIFIER.fullmatch(name):
        raise SqlError("COLUMN_NOT_ALLOWLISTED")
    return f"[{name}]"


def _field(spec, name):
    return "s." + _quote(spec.physical.get(name, name))


def _order(spec):
    # NULL first, then exact values. Convert both varchar and nvarchar to
    # UTF-16LE bytes to avoid collation folding or padding source identities.
    result = []
    for name in spec.order_by:
        value = _field(spec, name)
        kind = spec.types.get(name, "").partition("(")[0]
        if spec.nullable.get(name, False):
            result.append(f"CASE WHEN {value} IS NULL THEN 0 ELSE 1 END")
        if kind in ("char", "varchar", "nchar", "nvarchar"):
            value = f"CONVERT(varbinary(max),CONVERT(nvarchar(max),{value}))"
        elif kind == "uniqueidentifier":
            value = f"CONVERT(char(36),{value}) COLLATE Latin1_General_BIN2"
        result.append(value)
    return ",\n         ".join(result)


def source_sort_key(spec, row):
    """Mirror the SQL total order on a canonical fixture row."""
    result = []
    for name in spec.order_by:
        value = row.get(name)
        kind = spec.types.get(name, "").partition("(")[0]
        if value is not None:
            if kind in ("char", "varchar", "nchar", "nvarchar"):
                value = value.encode("utf-16-le")
            elif kind == "decimal":
                value = Decimal(value)
            elif kind == "datetimeoffset":
                value = datetime.fromisoformat(value).astimezone(UTC)
            elif kind == "uniqueidentifier":
                value = str(value).lower()
        result.append((value is not None, value))
    return tuple(result)


def revision_sort_key(text):
    """SQL TRY_CONVERT(bigint) DESC, then ordinal text DESC. Use max()."""
    if type(text) is not str:
        raise ValueError("BAD_SOURCE_REVISION")
    token = text.strip(" \t\r\n\v\f")
    integer = int(token or "0") if re.fullmatch(r"[+-]?[0-9]+", token or "0") else None
    if integer is not None and not -(2**63) <= integer < 2**63:
        integer = None
    return integer is not None, integer, text.encode("utf-16-be")


def reference_query(spec, catalog=None) -> str:
    """Render the exact reviewable SQL. Only the named values are bound at execution."""
    from focus.data.registry import REGISTRY

    catalog = catalog or _catalog()
    source = catalog.resolve(spec.source_object)
    if spec != REGISTRY.get(spec.name):
        raise SqlError("OBJECT_NOT_ALLOWLISTED")
    select = ",\n       ".join(f"{_field(spec, name)} AS {_quote(name)}" for name in spec.projection)
    prefix = ""
    join = ""
    where = []
    if spec.source_filter_sql == "WIP_LINES_CTE":
        prefix = (
            "WITH WipLines AS (\n"
            f"    SELECT DISTINCT [LINE_NUMBER] FROM {source}\n"
            "    WHERE CAST([SHOP_ORDER_STATUS] AS varbinary(40)) <> CAST('COMPLETE' AS varbinary(40))\n"
            ")\n"
        )
        join = "\nJOIN WipLines AS w ON w.[LINE_NUMBER] = s.[LINE_NUMBER]"
    elif spec.source_filter_sql == "IS_ACTIVE = 1":
        where.append("s.[IS_ACTIVE] = 1")
    elif spec.source_filter_sql is not None:
        raise NotReadOnly()
    if spec.filter_scope:
        where.extend(
            (
                "s.[ScopeKey] = @ScopeKey",
                (
                    "CONVERT(varbinary(max),s.[ScopeKey]) = "
                    "CONVERT(varbinary(max),CONVERT(nvarchar(max),@ScopeKey))"
                ),
            )
        )
    if spec.feed_kind == "SNAPSHOT":
        receipt = catalog.resolve(_RECEIPT)
        join = (
            f"\nJOIN {receipt} AS r ON r.[Feed] = @Feed AND r.[CurrentBatchId] = s.[BatchId]"
            "\n    AND CONVERT(varbinary(80),r.[CurrentBatchId]) = CONVERT(varbinary(80),s.[BatchId])"
        )
    if spec.cutoff_column:
        where.append(f"{_field(spec, spec.cutoff_column)} <= @CutoffUtc")
    if spec.feed_kind == "EVENT" and spec.revision_key:
        fields = ", ".join(_field(spec, name) for name in spec.projection)
        # Never merge two different event keys through the database collation.
        keys = ", ".join(
            f"CONVERT(varbinary(max),{_field(spec, name)})"
            for name in spec.key_columns
            if name != spec.revision_key
        )
        revision = _field(spec, spec.revision_key)
        prefix = (
            f"WITH Visible AS (\n    SELECT {fields},\n"
            f"           ROW_NUMBER() OVER (PARTITION BY {keys}\n"
            f"               ORDER BY TRY_CONVERT(bigint,{revision}) DESC,\n"
            f"                        {revision} COLLATE Latin1_General_BIN2 DESC) AS rn\n"
            f"    FROM {source} AS s\n    WHERE {' AND '.join(where)}\n)\n"
        )
        source = "Visible"
        where = ["s.rn = 1"]
    condition = "\nWHERE " + " AND ".join(where) if where else ""
    sql = f"{prefix}SELECT {select}\nFROM {source} AS s{join}{condition}\nORDER BY {_order(spec)};\n"
    assert_read_only(sql)
    return sql


def _bind(sql, feed, cutoff, scope):
    params = []

    def bind(match):
        name = match[1]
        if name == "CutoffUtc":
            if not isinstance(cutoff, datetime) or cutoff.utcoffset() is None:
                raise SqlError("NAIVE_DATETIME")
            # pymssql's default datetime binder rounds to milliseconds.
            params.append(
                cutoff.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="microseconds")
            )
            return "CONVERT(datetime2(6),%s,126)"
        if name == "ScopeKey" and (
            type(scope) is not str or not scope or len(scope.encode("utf-16-le")) > 256
        ):
            raise SqlError("SCOPE_REQUIRED")
        params.append(feed if name == "Feed" else scope)
        return "%s"

    return _PARAMS.sub(bind, sql), tuple(params)


def _execute_read(cursor, sql, params):
    assert_read_only(sql)
    if params:
        cursor.execute(sql, params)
    else:
        cursor.execute(sql)


def fetch_batches(conn, sql=None, params=(), batch_size=5000):
    """Execute one read or consume an open cursor. Never reissue a page query."""
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("Expected a positive batch size")
    if sql is None:
        while batch := conn.fetchmany(batch_size):
            yield batch
    else:
        assert_read_only(sql)
        with closing(conn.cursor()) as cursor:
            _execute_read(cursor, sql, params)
            yield from fetch_batches(cursor, batch_size=batch_size)


@dataclass(frozen=True)
class _SourceCursor:
    cursor: object
    metadata: tuple[ObservedColumn, ...]

    @property
    def description(self):
        return self.cursor.description

    def fetchmany(self, n):
        return self.cursor.fetchmany(n)


def describe_result(cursor) -> tuple[ObservedColumn, ...]:
    """Use catalog metadata because pymssql omits SQL types/sizes in description."""
    from focus.data.discovery_store import ObservedColumn

    if isinstance(cursor, _SourceCursor):
        return cursor.metadata
    result = []
    for name, kind, _, length, precision, scale, nullable in cursor.description:
        if not isinstance(kind, str) or nullable is None:
            raise SchemaDrift(name)
        sql_type = kind.lower()
        if sql_type in ("varchar", "nvarchar", "char", "nchar", "binary", "varbinary"):
            sql_type += f"({'max' if length == -1 else length})"
        elif sql_type in ("decimal", "numeric"):
            sql_type += f"({precision},{scale})"
        elif sql_type in ("datetime2", "datetimeoffset"):
            sql_type += f"({scale})"
        result.append(ObservedColumn(name, sql_type, nullable))
    return tuple(result)


@contextmanager
def open_source_query(conn, spec, cutoff_utc, catalog=None, scope_key=None):
    """Validate full physical types before execution and result names before first fetch."""
    from focus.data.discovery import observe_catalog
    from focus.data.discovery_store import ObservedColumn

    catalog = catalog or _catalog()
    sql = reference_query(spec, catalog)
    statement, params = _bind(sql, spec.name, cutoff_utc, scope_key)
    observation = observe_catalog(conn, (spec.source_object,), catalog=catalog)
    actual = {c.name: c for c in observation.objects.get(spec.source_object, ())}
    metadata = []
    for name in spec.projection:
        field = actual.get(spec.physical[name])
        if field is None or (field.sql_type, field.nullable) != (spec.types[name], spec.nullable[name]):
            raise SchemaDrift(name)
        metadata.append(ObservedColumn(name, field.sql_type, field.nullable))
    with closing(conn.cursor()) as cursor:
        _execute_read(cursor, statement, params)
        names = tuple(item[0] for item in cursor.description)
        if names != spec.projection:
            for i, expected in enumerate(spec.projection):
                if i >= len(names) or names[i] != expected:
                    raise SchemaDrift(expected)
            raise SchemaDrift(names[len(spec.projection)])
        yield _SourceCursor(cursor, tuple(metadata))


@dataclass(slots=True)
class _LandingSnapshot:
    connection: object
    discard: bool = False


def require_landing_snapshot(conn):
    """Never substitute another transaction for an already captured clock feed."""
    snapshot = _SNAPSHOT.get()
    if snapshot is None or snapshot.connection is not conn or snapshot.discard:
        raise SqlError("SOURCE_SNAPSHOT_REQUIRED")
    return snapshot


@contextmanager
def landing_snapshot_transaction(conn):
    """Own an explicit reader snapshot or join this helper's outer scope (ST-04).

    SqlConnectionFactory.connect_reader() starts in autocommit. Any pre-existing
    transaction belongs to someone else, even if the driver is in autocommit.
    """
    if conn is None:
        raise SqlError("SQL_NOT_CONFIGURED")
    outer = _SNAPSHOT.get()
    if outer is not None and outer.connection is conn:
        require_landing_snapshot(conn)
        yield conn
        return
    if getattr(conn, "autocommit_state", False) is not True:
        raise SqlError("DEDICATED_READER_REQUIRED")
    with closing(conn.cursor()) as cursor:
        _execute_read(cursor, "SELECT @@TRANCOUNT, XACT_STATE()", ())
        if cursor.fetchone() != (0, 0):
            raise SqlError("DEDICATED_READER_REQUIRED")
        cursor.execute("SET TRANSACTION ISOLATION LEVEL SNAPSHOT")
        snapshot = _LandingSnapshot(conn)
        token = _SNAPSHOT.set(snapshot)
        try:
            cursor.execute("BEGIN TRANSACTION")
            yield conn
            if snapshot.discard:
                # A procedure error can already have aborted the transaction.
                # A failed readback must also discard otherwise valid writes.
                cursor.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION")
            else:
                cursor.execute("COMMIT TRANSACTION")
        except BaseException:
            cursor.execute("IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION")
            raise
        finally:
            _SNAPSHOT.reset(token)
            cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
