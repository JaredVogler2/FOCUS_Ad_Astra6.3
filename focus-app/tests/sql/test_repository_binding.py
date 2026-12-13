"""One explicit store for every repository in a worker process."""

from dataclasses import fields
from typing import get_type_hints
from unittest.mock import Mock

import pytest

from focus.config import load_settings
from focus.data.repositories import Repositories
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.web.app import create_app


def test_typed_repository_binding(store):
    bound = Repositories.bind(store)
    interfaces = get_type_hints(Repositories)
    for field in fields(bound):
        implementation = getattr(bound, field.name)
        assert implementation.store is store
        for key, value in vars(interfaces[field.name]).items():
            if not key.startswith("_") and callable(value):
                assert callable(getattr(implementation, key)), key


def test_no_fixture_fallback_on_sql_failure(tmp_path, monkeypatch):
    cfg = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)})
    connection = Mock(side_effect=SqlError("SQL_UNAVAILABLE"))
    monkeypatch.setattr(SqlConnectionFactory, "connect", connection)
    bound = Repositories.bind(SqlStore(SqlConnectionFactory(cfg)))
    with pytest.raises(SqlError, match="SQL_UNAVAILABLE"):
        bound.sources.head("test")
    connection.assert_called_once()
    assert not list(tmp_path.iterdir())


def test_no_ddl_on_import_or_get(tmp_path, monkeypatch):
    cfg = load_settings(
        {
            "FOCUS_ROLE": "web",
            "FOCUS_SQL_HOST": "127.0.0.1",
            "FOCUS_SQL_PORT": "16393",
            "FOCUS_SQL_DATABASE": "FOCUS_MIGRATION_TEST",
            "FOCUS_SQL_USER": "reader",
            "FOCUS_SQL_PASSWORD": "synthetic",
            "FOCUS_RUNTIME_DIR": str(tmp_path),
        }
    )
    connection = Mock(side_effect=AssertionError("unexpected SQL during web startup"))
    monkeypatch.setattr(SqlConnectionFactory, "connect", connection)
    client = create_app(cfg).test_client()
    assert client.get("/").status_code == 200
    assert client.get("/health/ready").status_code == 503
    connection.assert_not_called()
    assert not list(tmp_path.iterdir())
