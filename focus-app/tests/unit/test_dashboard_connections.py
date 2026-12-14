"""Transactions stay independent even when a web GET can reuse an idle session."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from unittest.mock import Mock

import pytest

from focus.data.sql_store import SqlStore, dashboard_reads
from focus.web.operations import REGISTRY
from focus.web.routes import _DASHBOARD_READS


def store():
    factory = Mock()
    factory.settings.sql_driver = "pymssql"
    factory.connect.side_effect = Mock
    return SqlStore(factory, Mock())


def read(repo):
    with repo.transaction() as cursor:
        return cursor


def test_allowlist_is_get_only():
    ops = {op.name: op for op in REGISTRY}
    for name in _DASHBOARD_READS:
        assert ops[name].read_only and ops[name].method == "GET"
    assert "create_dispatch_check" not in _DASHBOARD_READS


def test_two_reads_keep_separate_transactions_and_close_at_end_of_request():
    repo = store()
    first, second = Mock(), Mock()
    conn = Mock()
    conn.cursor.side_effect = [first, second]
    repo.factory.connect.side_effect = [conn, Mock()]
    with dashboard_reads(repo):
        assert read(repo) is first
        first.close.assert_called_once()
        assert read(repo) is second
        second.close.assert_called_once()
        conn.close.assert_not_called()
        assert conn.commit.call_count == 2
        conn.rollback.assert_not_called()
    conn.close.assert_called_once()
    with dashboard_reads(repo):
        assert read(repo) not in (first, second)
    assert repo.factory.connect.call_count == 2


def test_different_store_nested_cursor_and_copied_context_do_not_borrow_active_session():
    repo, other = store(), store()
    with dashboard_reads(repo):
        with repo.transaction() as active:
            inner = read(repo)
            assert inner is not active
        # These mocks return the same cursor identity for a given connection.
        assert read(repo) is inner
        assert read(other) is not read(other)
        with dashboard_reads(repo):
            assert read(repo) is not inner
        with ThreadPoolExecutor(1) as pool:
            assert pool.submit(copy_context().run, read, repo).result() is not inner
        assert read(repo) is inner
        saved = copy_context()
    assert saved.run(read, repo) is not inner
    assert read(repo) is not read(repo)
    assert repo.factory.connect.call_count == 7


@pytest.mark.parametrize("cause", ["cursor", "begin", "query", "commit", "close"])
def test_discard_broken_connection_without_retry(cause):
    repo, bad, ok = store(), Mock(), Mock()
    repo.factory.connect.side_effect = [bad, ok]
    action = {
        "cursor": bad.cursor,
        "begin": bad.cursor.return_value.execute,
        "query": bad.cursor.return_value.fetchone,
        "commit": bad.commit,
        "close": bad.cursor.return_value.close,
    }[cause]
    action.side_effect = RuntimeError("unavailable")
    with dashboard_reads(repo):
        if cause == "close":
            read(repo)
            bad.commit.assert_called_once()
        else:
            with pytest.raises(RuntimeError, match="unavailable"), repo.transaction() as cursor:
                cursor.fetchone()
            bad.rollback.assert_called_once()
        bad.close.assert_called_once()
        repo.factory.connect.assert_called_once()
        assert read(repo) is ok.cursor.return_value
        assert read(repo) is ok.cursor.return_value
    ok.close.assert_called_once()


def test_handler_error_and_empty_scope():
    repo, conn = store(), Mock()
    repo.factory.connect.side_effect = [conn]
    with dashboard_reads(repo):
        pass
    repo.factory.connect.assert_not_called()
    with pytest.raises(RuntimeError), dashboard_reads(repo):
        read(repo)
        raise RuntimeError()
    conn.close.assert_called_once()
