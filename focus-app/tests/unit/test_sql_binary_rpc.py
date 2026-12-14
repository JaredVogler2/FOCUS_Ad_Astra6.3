"""Exercise the disposable RPC adapter without a driver or database."""

import sys
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock, call, sentinel

import pytest

from focus.data import sql_binary as rpc
from focus.data.connection import SqlError

DATA = b"x" * 8000 + b"\x00\xff"
SCOPE = "Mixed'Case"
PROOF = (1, len(DATA), sha256(DATA).digest(), 1, 1, SCOPE)


@pytest.fixture
def cursor(monkeypatch):
    driver = SimpleNamespace(
        SQLIMAGE=sentinel.large, SQLVARCHAR=sentinel.text, ROW_FORMAT_TUPLE=sentinel.tuple
    )
    monkeypatch.setitem(sys.modules, "pymssql", SimpleNamespace(_mssql=driver))
    cur = Mock()
    conn = cur.connection._conn
    conn.get_iterator.return_value = iter([PROOF])
    conn.nextresult.return_value = None
    return cur


@pytest.mark.parametrize("packed, name", [(False, "#FocusRows"), (True, "#FocusPackedRows")])
def test_large_parameter_on_same_connection(cursor, packed, name):
    conn = cursor.connection._conn
    rpc.send(cursor, SCOPE, DATA, 1, packed)
    conn.init_procedure.assert_called_once_with(name)
    proc = conn.init_procedure.return_value
    assert proc.bind.call_args_list == [call(DATA, sentinel.large), call(SCOPE, sentinel.text)]
    proc.execute.assert_called_once_with()
    conn.get_iterator.assert_called_once_with(row_format=sentinel.tuple)
    conn.nextresult.assert_called_once_with()


@pytest.mark.parametrize(
    "rows, extra", [([], None), ([()], None), ([PROOF, PROOF], None), ([PROOF], 1)]
)
def test_exactly_one_proof(cursor, rows, extra):
    conn = cursor.connection._conn
    conn.get_iterator.return_value = iter(rows)
    conn.nextresult.return_value = extra
    with pytest.raises(SqlError, match="INSERT_COUNT_MISMATCH"):
        rpc.send(cursor, SCOPE, DATA, 1, False)


@pytest.mark.parametrize(
    "row, code",
    [
        ((0, *PROOF[1:]), "INSERT_COUNT_MISMATCH"),
        ((True, *PROOF[1:]), "INSERT_COUNT_MISMATCH"),
        (PROOF[:4], "TRANSACTION_REQUIRED"),
        ((*PROOF[:3], 0, 1, SCOPE), "TRANSACTION_REQUIRED"),
        ((*PROOF[:3], True, 1, SCOPE), "TRANSACTION_REQUIRED"),
        ((*PROOF[:4], -1, SCOPE), "TRANSACTION_REQUIRED"),
        ((*PROOF[:4], True, SCOPE), "TRANSACTION_REQUIRED"),
        ((1, 8000, *PROOF[2:]), "BATCH_TRANSPORT_MISMATCH"),
        ((1, float(len(DATA)), *PROOF[2:]), "BATCH_TRANSPORT_MISMATCH"),
        ((1, len(DATA), bytearray(PROOF[2]), *PROOF[3:]), "BATCH_TRANSPORT_MISMATCH"),
        ((1, len(DATA), sha256(DATA[:8000]).digest(), *PROOF[3:]), "BATCH_TRANSPORT_MISMATCH"),
        (PROOF[:-1], "BATCH_TRANSPORT_MISMATCH"),
        ((*PROOF[:-1], SCOPE.lower()), "BATCH_TRANSPORT_MISMATCH"),
        ((*PROOF, None), "BATCH_TRANSPORT_MISMATCH"),
    ],
)
def test_reject_invalid_proof(cursor, row, code):
    cursor.connection._conn.get_iterator.return_value = iter([row])
    with pytest.raises(SqlError, match=code):
        rpc.send(cursor, SCOPE, DATA, 1, False)


def test_batch_template_is_private_and_parameterized(cursor):
    statement = "INSERT INTO [t] SELECT %s,value FROM OPENJSON(%s); SELECT @@ROWCOUNT;"
    with pytest.raises(SqlError, match="ROW_SHAPE_MISMATCH"):
        rpc.create(cursor, statement, False, False)
    cursor.execute.assert_not_called()
    rpc.create(cursor, statement, True, False)
    rpc.drop(cursor, False)
    create, drop = cursor.execute.call_args_list
    text = create.args[0]
    assert text.startswith("CREATE PROCEDURE #FocusRows @data varbinary(max), @scope varchar(80)")
    assert "OPENJSON(" in text and "%s" not in text and "HASHBYTES(" in text
    assert drop == call("DROP PROCEDURE #FocusRows")


def test_private_snapshot_append_has_no_scope_and_checks_every_block(cursor):
    conn = cursor.connection._conn
    conn.get_iterator.side_effect = [iter([PROOF[:-1]]), iter([PROOF[:-1]])]
    with rpc.appender(cursor) as append:
        append(DATA)
        append(DATA)
    create, drop = cursor.execute.call_args_list
    assert create.args[0].startswith("CREATE PROCEDURE #FocusAppend @data varbinary(max)")
    assert "UPDATE #SnapshotGzip SET PayloadGzip.WRITE(@data,NULL,0)" in create.args[0]
    assert drop == call("DROP PROCEDURE #FocusAppend")
    assert conn.init_procedure.call_args_list == [call("#FocusAppend")] * 2
    assert conn.init_procedure.return_value.bind.call_args_list == [call(DATA, sentinel.large)] * 2
    assert conn.nextresult.call_count == 2


@pytest.mark.parametrize("during_create", [True, False])
def test_driver_error_retains_only_safe_code_and_number(cursor, during_create):
    proc = cursor.connection._conn.init_procedure.return_value
    target = cursor.execute if during_create else proc.execute
    target.side_effect = RuntimeError(229, "sensitive SQL and row values")
    with pytest.raises(SqlError) as caught, rpc.appender(cursor) as append:
        append(DATA)
    assert str(caught.value) == "SQL_PERMISSION_DENIED (229)"
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    assert target.call_count == 1


def test_acknowledgements_exclude_failed_and_nested_transfers(cursor):
    conn = cursor.connection._conn
    conn.get_iterator.side_effect = [
        iter([PROOF]),
        iter([PROOF[:-1]]),
        iter([PROOF[:-1]]),
        iter([PROOF]),
    ]
    with rpc.binary_insert_trial() as counts:
        rpc.send(cursor, SCOPE, DATA, 1, False)
        with rpc.binary_insert_trial() as inner, rpc.appender(cursor) as append:
            append(DATA)
        assert inner == {
            "inserts": 0,
            "rows": 0,
            "batch_bytes": 0,
            "blocks": 1,
            "upload_bytes": len(DATA),
        }
        with rpc.appender(cursor) as append:
            append(DATA)
        with pytest.raises(SqlError, match="INSERT_COUNT_MISMATCH"):
            rpc.send(cursor, SCOPE, DATA, 2, False)
    assert counts == {
        "inserts": 1,
        "rows": 1,
        "batch_bytes": len(DATA),
        "blocks": 1,
        "upload_bytes": len(DATA),
    }
    assert not rpc.enabled()
