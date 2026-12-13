"""Local file tests always run. Only the dedicated, disposable SQL job opts into parity."""

import os
from importlib import import_module

import pytest

from focus.data.sql import SqlConnectionFactory
from focus.data.sql_store import SqlStore


@pytest.fixture(scope="session")
def _disposable():
    cfg = import_module("evidence.04.rehearse").settings(os.environ)
    store = SqlStore(SqlConnectionFactory(cfg))
    with store.transaction() as cursor:
        cursor.execute(
            "SELECT DB_NAME(), USER_NAME(), CONVERT(int,SERVERPROPERTY('ProductMajorVersion'))"
        )
        assert cursor.fetchone() == (cfg.sql_database, "dbo", 16)
        cursor.execute(
            "SELECT COUNT_BIG(*) FROM "
            + store.resolve("focus.SourceRun")
            + " WHERE SourceRunId=%s AND Mode='FIXTURE' AND Status='COMPLETE'",
            ("RUN-" + "1" * 64,),
        )
        assert cursor.fetchone() == (1,)
    return store


@pytest.fixture(
    params=["fixture", "sql"] if os.environ.get("FOCUS_CONTRACT_SQL") == "1" else ["fixture"]
)
def store(request, tmp_path):
    if request.param == "sql":
        return request.getfixturevalue("_disposable")
    from focus.data.fixture_store import FixtureStore

    return FixtureStore(tmp_path / "contracts")
