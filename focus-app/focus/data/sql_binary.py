"""Opt-in, transaction-bound transport for the disposable pymssql benchmark.

Keep OPENJSON and all indexes, constraints, type checks and committed readback.
Only the wire parameter changes. With pymssql 2.4.7, callproc(bytes) maps to
SQLVARBINARY and can silently cut a large parameter at 8,000 bytes. Bind the
large-value TDS type explicitly and authenticate the bytes returned by SQL.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256

from focus.data.connection import SqlError, sql_error

_active = ContextVar("binary_insert_trial", default=False)
_BATCH = ("#FocusRows", "#FocusPackedRows")
_APPEND = "#FocusAppend"
_PROOF = "DATALENGTH(@data),HASHBYTES('SHA2_256',@data),@@TRANCOUNT,XACT_STATE()"


@contextmanager
def binary_insert_trial():
    """Only for isolated SQL experiments with private, fresh transactional connections."""
    counts = {"inserts": 0, "rows": 0, "batch_bytes": 0, "blocks": 0, "upload_bytes": 0}
    token = _active.set(counts)
    try:
        yield counts
    finally:
        _active.reset(token)


def enabled():
    return bool(_active.get())


def _execute(cursor, text):
    try:
        cursor.execute(text)
        return
    except Exception as exc:  # noqa: BLE001 - normalize all driver errors without returning data
        error = sql_error(exc)
    raise error


def create(cursor, statement, shared, compressed):
    """Accept only the trusted template generated from the resolved bulk layout."""
    if not (
        statement.startswith("INSERT INTO [")
        and statement.endswith("; SELECT @@ROWCOUNT;")
        and statement.count("%s") == 1 + shared
    ):
        raise SqlError("ROW_SHAPE_MISMATCH")
    params = "@data varbinary(max)"
    if shared:
        params += ", @scope varchar(80)"
        statement = statement.replace("%s", "COALESCE(@scope,'')", 1)
    body = "@data" if compressed else "CONVERT(varchar(max),@data)"
    insert = statement.removesuffix(" SELECT @@ROWCOUNT;").replace("%s", body)
    scope = ",COALESCE(@scope,'')" if shared else ""
    _execute(
        cursor,
        f"CREATE PROCEDURE {_BATCH[compressed]} {params} AS BEGIN SET NOCOUNT ON; "
        f"{insert} SELECT @@ROWCOUNT,{_PROOF}{scope}; END",
    )


def drop(cursor, compressed):
    _execute(cursor, "DROP PROCEDURE " + _BATCH[compressed])


def _rpc(cursor, proc_name, data, common_id, size):
    """Use the owner's connection. On any failure let its transaction roll back."""
    try:
        from pymssql import _mssql

        connection = cursor.connection._conn
        proc = connection.init_procedure(proc_name)
        proc.bind(data, _mssql.SQLIMAGE)
        if common_id is not None:
            proc.bind(common_id, _mssql.SQLVARCHAR)
        proc.execute()
        result = connection.get_iterator(row_format=_mssql.ROW_FORMAT_TUPLE)
        row = next(result, None)
        if row is None or next(result, None) is not None or connection.nextresult() is not None:
            raise SqlError("INSERT_COUNT_MISMATCH")
        if not row or type(row[0]) is not int or row[0] != size:
            raise SqlError("INSERT_COUNT_MISMATCH")
        if (
            len(row) < 5
            or type(row[3]) is not int
            or row[3] < 1
            or type(row[4]) is not int
            or row[4] != 1
        ):
            raise SqlError("TRANSACTION_REQUIRED")
        scope = () if common_id is None else (common_id,)
        if (
            type(row[1]) is not int
            or type(row[2]) is not bytes
            or row[1:3] != (len(data), sha256(data).digest())
            or row[5:] != scope
        ):
            raise SqlError("BATCH_TRANSPORT_MISMATCH")
        return
    except SqlError:
        raise
    except Exception as exc:  # noqa: BLE001 - normalize all driver errors without returning data
        error = sql_error(exc)
    raise error


def send(cursor, common_id, data, size, compressed):
    _rpc(cursor, _BATCH[compressed], data, common_id, size)
    if counts := _active.get():
        counts["inserts"] += 1
        counts["rows"] += size
        counts["batch_bytes"] += len(data)


@contextmanager
def appender(cursor):
    """Append to the private snapshot staging row. The caller checks the complete blob."""
    _execute(
        cursor,
        f"CREATE PROCEDURE {_APPEND} @data varbinary(max) AS BEGIN SET NOCOUNT ON; "
        "UPDATE #SnapshotGzip SET PayloadGzip.WRITE(@data,NULL,0); "
        f"SELECT @@ROWCOUNT,{_PROOF}; END",
    )

    def append(block):
        _rpc(cursor, _APPEND, block, None, 1)
        if counts := _active.get():
            counts["blocks"] += 1
            counts["upload_bytes"] += len(block)

    yield append
    _execute(cursor, "DROP PROCEDURE " + _APPEND)
