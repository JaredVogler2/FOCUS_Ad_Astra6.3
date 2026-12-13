"""Driver boundary contracts. None of these tests connect to a server."""

import re
import sys
import traceback
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from focus.config import load_settings
from focus.data.connection import SqlConnectionFactory, SqlError, retry_sql, sql_error


@pytest.fixture
def drivers(monkeypatch):
    pymssql, pyodbc = Mock(), Mock()
    monkeypatch.setitem(sys.modules, "pymssql", pymssql)
    monkeypatch.setitem(sys.modules, "pyodbc", pyodbc)
    return pymssql.connect, pyodbc.connect


@pytest.fixture
def disposable():
    return load_settings(
        {
            "FOCUS_SQL_HOST": "sample.test",
            "FOCUS_SQL_PORT": "1434",
            "FOCUS_SQL_DATABASE": "disposable",
            "FOCUS_SQL_USER": "tester",
            "FOCUS_SQL_PASSWORD": "private};value",
            "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
            "FOCUS_SQL_LOGIN_TIMEOUT_SECONDS": "7",
            "FOCUS_SQL_READ_TIMEOUT_SECONDS": "17",
        }
    )


@pytest.fixture
def live(disposable):
    return replace(disposable, mode="live", sql_trust_server_certificate=False)


def test_pymssql_connects_only_on_demand_with_transaction_and_timeouts(disposable, drivers):
    pymssql, pyodbc = drivers
    factory = SqlConnectionFactory(disposable)
    pymssql.assert_not_called()
    assert factory.connect() is pymssql.return_value
    pymssql.assert_called_once_with(
        server="sample.test",
        port="1434",
        database="disposable",
        user="tester",
        password="private};value",
        encryption="require",
        login_timeout=7,
        timeout=17,
        autocommit=False,
    )
    pyodbc.assert_not_called()


def test_pymssql_encryption_does_not_prove_server_identity(disposable, live, drivers):
    for settings in (
        live,
        replace(disposable, sql_trust_server_certificate=False),
        replace(disposable, sql_auth="entra"),
        replace(disposable, sql_auth="integrated"),
    ):
        with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
            SqlConnectionFactory(settings).connect()
    for connect in drivers:
        connect.assert_not_called()


@pytest.mark.parametrize(
    ("auth", "credential"),
    [
        ("sql", "UID={tester};PWD={private}};value};"),
        ("integrated", "Trusted_Connection=yes;"),
        ("entra", "Authentication=ActiveDirectoryIntegrated;"),
    ],
)
def test_explicit_odbc_enforces_tls_and_escapes_attributes(auth, credential, live, drivers):
    pymssql, pyodbc = drivers
    settings = replace(live, sql_driver="pyodbc", sql_auth=auth, sql_database="db};Encrypt=no")
    connection = SqlConnectionFactory(settings).connect()
    assert connection is pyodbc.return_value
    assert connection.timeout == 17
    pyodbc.assert_called_once_with(
        "DRIVER={ODBC Driver 18 for SQL Server};SERVER={tcp:sample.test,1434};"
        "DATABASE={db}};Encrypt=no};Encrypt=yes;TrustServerCertificate=no;" + credential,
        timeout=7,
        autocommit=False,
    )
    pymssql.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"sql_host": None},
        {"sql_password": None},
        {"sql_database": "name\x00ignored"},
        {"sql_encrypt": False},
        {"sql_trust_server_certificate": True},
        {"sql_login_timeout_seconds": 0},
        {"sql_read_timeout_seconds": 3601},
        {"sql_driver": "unsupported"},
        {"sql_auth": "unsupported"},
    ],
)
def test_unsafe_configuration_fails_before_connection(live, drivers, changes):
    settings = replace(replace(live, sql_driver="pyodbc"), **changes)
    with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
        SqlConnectionFactory(settings).connect()
    for connect in drivers:
        connect.assert_not_called()


def test_missing_selected_driver_cannot_switch_to_another(live, drivers, monkeypatch):
    monkeypatch.setitem(sys.modules, "pyodbc", None)
    with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
        SqlConnectionFactory(replace(live, sql_driver="pyodbc")).connect()
    for connect in drivers:
        connect.assert_not_called()


def test_query_timeout_configuration_failure_closes_odbc_connection(live, drivers):
    _, pyodbc = drivers
    pyodbc.return_value = Mock(spec_set=["close"])
    with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
        SqlConnectionFactory(replace(live, sql_driver="pyodbc")).connect()
    pyodbc.return_value.close.assert_called_once_with()


def test_failed_login_drops_driver_message_and_does_not_retry_or_fall_back(disposable, drivers):
    pymssql, pyodbc = drivers
    pymssql.side_effect = Exception((18456, b"private};value sample.test"))
    with pytest.raises(SqlError) as caught:
        SqlConnectionFactory(disposable).connect()
    error = caught.value
    assert (error.code, error.number) == ("SQL_PERMISSION_DENIED", 18456)
    assert error.__context__ is None and error.__cause__ is None
    diagnostic = "".join(traceback.format_exception(error))
    assert "private};value" not in diagnostic and "sample.test" not in diagnostic
    pymssql.assert_called_once()
    pyodbc.assert_not_called()


@pytest.mark.parametrize(
    ("args", "number", "code"),
    [
        ((229, b"private"), 229, "SQL_PERMISSION_DENIED"),
        (("42000", "[SQL Server]private (230) (SQLExecDirectW)"), 230, "SQL_PERMISSION_DENIED"),
        (((51102, b"IDEMPOTENCY_CONFLICT: private"),), 51102, "IDEMPOTENCY_CONFLICT"),
        (
            ("42000", "[SQL Server]PLAN_HEAD_MOVED: private (51623) (SQLExecDirectW)"),
            51623,
            "PLAN_HEAD_MOVED",
        ),
        ((51110, b"focus.SourceDataset: SOURCE_RUN_SEALED"), 51110, "SOURCE_RUN_SEALED"),
        ((51503, b"private"), 51503, "OBSERVATION_HEAD_ONLY_MOVES_FORWARD_IN_AS_OF_TIME"),
        ((51049, b"PRIVATE_SECRET: private"), 51049, "SQL_UNAVAILABLE"),
        (("42000", "private (8101)"), 8101, "SQL_UNAVAILABLE"),
        (("private (229)",), None, "SQL_UNAVAILABLE"),
    ],
)
def test_no_driver_message_in_sql_error(args, number, code):
    error = sql_error(Exception(*args))
    assert (error.code, error.number) == (code, number)
    assert "private" not in repr(error).lower()
    assert sql_error(error) is error


def test_all_named_throws_have_an_allowlisted_code():
    scripts = Path(__file__).resolve().parents[2] / "sql" / "programmability"
    named = re.compile(r"\bTHROW\s+([0-9]{5}),\s*N?'([A-Z][A-Z_0-9]+)[:']")
    matches = [
        pair
        for path in scripts.glob("*.sql")
        for pair in named.findall(path.read_text(encoding="utf-8"))
    ]
    assert matches
    for number, name in matches:
        error = sql_error(Exception(int(number), name.encode()))
        assert (error.number, error.code) == (int(number), name)


def test_deadlock_then_transient_then_success():
    operation = Mock(
        side_effect=[SqlError("SQL_UNAVAILABLE", 1205), sql_error(Exception("08S01", "private")), 7]
    )
    sleep = Mock()
    assert retry_sql(operation, idempotent=True, sleep=sleep) == 7
    assert operation.call_count == 3
    assert sleep.call_args_list == [call(0.1), call(0.2)]


@pytest.mark.parametrize(
    ("error", "idempotent", "attempts"),
    [
        (SqlError("SQL_UNAVAILABLE", 1205), False, 1),
        (SqlError("SQL_UNAVAILABLE", 1205), True, 3),
        (SqlError("SQL_UNAVAILABLE", 40501), True, 3),
        (SqlError("SQL_PERMISSION_DENIED", 229), True, 1),
        (SqlError("SQL_UNAVAILABLE"), True, 1),
        (SqlError("IDEMPOTENCY_CONFLICT", 51102), True, 1),
        (TypeError("operation bug"), True, 1),
    ],
)
def test_only_explicitly_idempotent_transient_failures_can_retry(error, idempotent, attempts):
    operation = Mock(side_effect=error)
    sleep = Mock()
    with pytest.raises(type(error)) as caught:
        retry_sql(operation, idempotent=idempotent, sleep=sleep)
    assert caught.value is error
    assert operation.call_count == attempts
    assert sleep.call_count == attempts - 1


def test_source_reader_opens_a_separate_connection_in_autocommit(disposable, drivers):
    pymssql, pyodbc = drivers
    factory = SqlConnectionFactory(disposable)
    writer, reader = Mock(), Mock()
    pymssql.side_effect = [writer, reader]
    assert factory.connect() is writer
    assert factory.connect_reader() is reader
    writer_args, reader_args = (c.kwargs for c in pymssql.call_args_list)
    assert writer_args["autocommit"] is False
    assert reader_args == {**writer_args, "autocommit": True}
    writer.autocommit.assert_not_called()
    reader.autocommit.assert_not_called()
    pyodbc.assert_not_called()


def test_source_reader_cannot_weaken_driver_guards(live, disposable, drivers):
    with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
        SqlConnectionFactory(live).connect_reader()
    with pytest.raises(SqlError, match="SQL_DRIVER_UNSUPPORTED"):
        SqlConnectionFactory(replace(disposable, sql_driver="pyodbc")).connect_reader()
    for connect in drivers:
        connect.assert_not_called()
