"""Read-only capture, one complete cursor, SQL/fixture order and landing isolation."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from focus.data import discovery
from focus.data.discovery_store import ObservedColumn
from focus.data.registry import REGISTRY
from focus.data.sql import (
    NotReadOnly,
    SchemaDrift,
    SqlCatalog,
    SqlError,
    assert_read_only,
    describe_result,
    fetch_batches,
    landing_snapshot_transaction,
    open_source_query,
    reference_query,
    revision_sort_key,
    source_sort_key,
)
from tools.write_source_queries import generate

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime(2026, 10, 26, 10, 0, 0, 123456, tzinfo=UTC)


def test_reference_queries_current(tmp_path):
    assert generate(ROOT / "queries", check=True) == 0
    assert generate(tmp_path, check=False) == 0
    path = tmp_path / "source_inputs" / "master_task_list.sql"
    assert path.read_text() == reference_query(REGISTRY["master_task_list"])
    path.write_text("SELECT 1")
    assert generate(tmp_path, check=True) == 1
    assert path.read_text() == "SELECT 1"
    assert generate(tmp_path, check=False) == 0
    path.unlink()
    assert generate(tmp_path, check=True) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1; DROP TABLE x",
        "EXEC sp_who",
        "WITH x AS (SELECT 1) DELETE FROM x",
        "SELECT bad INTO outbox FROM inputs",
        "SELECT NEXT VALUE FOR seq",
        "SELECT a; SELECT b",
        "SELECT a FROM OPENQUERY(other,'query')",
        "select 1 /* unsafe */",
        "SELECT @x=1\n EXECUTE @p",
        " SELECT 1\0",
        "selective",
        "",
    ],
)
def test_read_only_guard(sql):
    conn = Mock()
    with pytest.raises(NotReadOnly, match="NOT_READ_ONLY"):
        list(fetch_batches(conn, sql))
    conn.cursor.assert_not_called()


def test_generated_queries_have_explicit_ordered_projections():
    assert_read_only("-- first line\r\n-- second\n  select 1;")
    physical = [s for s in REGISTRY.values() if s.layer != "DERIVED"]
    assert len(physical) == 53
    catalog = SqlCatalog(ROOT, "webapp_prefix")
    for spec in physical:
        sql = reference_query(spec, catalog)
        upper = sql.upper()
        assert catalog.resolve(spec.source_object) in sql
        assert_read_only(sql)
        assert "ORDER BY " in upper
        assert not any(token in upper for token in ["*", " TOP ", " OFFSET ", " FETCH "])
        assert [sql.index(f" AS [{k}]") for k in spec.projection] == sorted(
            sql.index(f" AS [{k}]") for k in spec.projection
        )
        if spec.feed_kind == "SNAPSHOT":
            assert catalog.resolve("focus_stage.ProducerReceipt") in sql
            assert "r.[CurrentBatchId] = s.[BatchId]" in sql
        if spec.cutoff_column:
            assert " <= @CutoffUtc" in sql
        if spec.revision_key:
            assert "ROW_NUMBER() OVER (PARTITION BY" in sql
            assert sql.index("@CutoffUtc") < sql.index("WHERE s.rn = 1")
    master = reference_query(REGISTRY["master_task_list"])
    assert "CAST([SHOP_ORDER_STATUS] AS varbinary(40)) <> CAST('COMPLETE' AS varbinary(40))" in master
    assert "JOIN WipLines" in master


def test_query_requires_the_approved_spec_before_connecting():
    spec = REGISTRY["master_task_list"]
    conn = Mock()
    for field in (
        {"source_object": "WEB_APP.UNREGISTERED"},
        {"source_object": "focus.PublishedPlan"},
        {"projection": ("TEAM",)},
        {"source_filter_sql": "1=0"},
    ):
        with (
            pytest.raises(SqlError, match="OBJECT_NOT_ALLOWLISTED"),
            open_source_query(conn, replace(spec, **field), CUT),
        ):
            pytest.fail("Unexpected capture")
    conn.cursor.assert_not_called()


def test_streaming_uses_one_statement_and_closes_on_error():
    conn = Mock()
    cursor = conn.cursor.return_value
    cursor.fetchmany.side_effect = [[(1,), (2,)], [(3,)], []]
    assert list(fetch_batches(conn, "SELECT %s", (1,), 2)) == [[(1,), (2,)], [(3,)]]
    cursor.execute.assert_called_once_with("SELECT %s", (1,))
    assert cursor.fetchmany.call_args_list == [call(2)] * 3
    cursor.close.assert_called_once()
    cursor.reset_mock()
    cursor.fetchmany.side_effect = [[(1,)], TimeoutError()]
    with pytest.raises(TimeoutError):
        list(fetch_batches(conn, "SELECT 1"))
    cursor.close.assert_called_once()
    with pytest.raises(ValueError):
        list(fetch_batches(conn, "SELECT 1", batch_size=0))


def test_describe_result_rejects_incomplete_driver_information():
    cursor = Mock()
    cursor.description = [("A", "DECIMAL", None, None, 9, 3, True)]
    assert describe_result(cursor) == (ObservedColumn("A", "decimal(9,3)", True),)
    cursor.description = [("A", 1, None, None, None, None, None)]
    with pytest.raises(SchemaDrift):
        describe_result(cursor)


def test_bound_parameters_and_names_checked_before_first_fetch(monkeypatch):
    spec = REGISTRY["work_progress"]
    observation = Mock()
    observation.objects = {spec.source_object: spec.columns}
    monkeypatch.setattr(discovery, "observe_catalog", lambda *a, **k: observation)
    conn = Mock()
    cursor = conn.cursor.return_value
    cursor.description = [(name,) for name in spec.projection]
    with open_source_query(conn, spec, CUT) as query:
        assert [c.name for c in describe_result(query)] == list(spec.projection)
    sql, params = cursor.execute.call_args.args
    assert sql.count("%s") == 2
    assert params == ("work_progress", "2026-10-26T10:00:00.123456")
    assert params[1] not in sql
    cursor.description.reverse()
    with pytest.raises(SchemaDrift) as err, open_source_query(conn, spec, CUT):
        pytest.fail("Misordered result")
    assert err.value.column == spec.projection[0]
    cursor.fetchmany.assert_not_called()


def test_schema_drift_names_column_before_read(monkeypatch):
    spec = REGISTRY["flow_budget"]
    altered = tuple(
        replace(c, sql_type="decimal(9,2)") if c.name == "TOTAL_MECHANICS" else c for c in spec.columns
    )
    observation = Mock(objects={spec.source_object: altered})
    monkeypatch.setattr(discovery, "observe_catalog", lambda *a, **k: observation)
    conn = Mock()
    with pytest.raises(SchemaDrift) as err, open_source_query(conn, spec, CUT):
        pytest.fail("Drift was accepted")
    assert err.value.column == "TOTAL_MECHANICS"
    conn.cursor.assert_not_called()


def test_sort_is_total_even_for_unkeyed_rows():
    spec = REGISTRY["soi_cert_requirements"]
    rows = []
    for value in ("a", "A", "A ", "A", None):
        row = dict.fromkeys(spec.projection)
        row.update(SOI_ID="X", LINE_NUMBER=1301, CERT_CODE="C", CRITICAL_PROCESS_NAME=value)
        rows.append(row)
    expected = sorted(rows, key=lambda row: source_sort_key(spec, row))
    rows.reverse()
    assert expected == sorted(rows, key=lambda row: source_sort_key(spec, row))
    assert [r["CRITICAL_PROCESS_NAME"] for r in expected] == [None, "A", "A", "A ", "a"]
    assert max(["10", "2", "x", str(2**63)], key=revision_sort_key) == "10"
    assert max(["10", "010", "x"], key=revision_sort_key) == "10"


@pytest.mark.parametrize("failed", [False, True])
def test_snapshot_lifetime_belongs_to_outer_reader(failed):
    conn = Mock(autocommit_state=True)
    cur = conn.cursor.return_value
    cur.fetchone.return_value = (0, 0)
    try:
        with landing_snapshot_transaction(conn):
            with landing_snapshot_transaction(conn) as active:
                assert active is conn
            conn.commit.assert_not_called()
            if failed:
                raise TimeoutError()
    except TimeoutError:
        assert failed
    conn.cursor.assert_called_once()
    commands = [c.args[0] for c in cur.execute.call_args_list]
    assert commands == [
        "SELECT @@TRANCOUNT, XACT_STATE()",
        "SET TRANSACTION ISOLATION LEVEL SNAPSHOT",
        "BEGIN TRANSACTION",
        "IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION" if failed else "COMMIT TRANSACTION",
        "SET TRANSACTION ISOLATION LEVEL READ COMMITTED",
    ]
    conn.commit.assert_not_called()
    conn.rollback.assert_not_called()
    cur.close.assert_called_once()


@pytest.mark.parametrize("state", [False, None])
def test_snapshot_rejects_transactional_session_before_touching_it(state):
    conn = Mock(autocommit_state=state)
    with pytest.raises(SqlError, match="DEDICATED_READER_REQUIRED"), landing_snapshot_transaction(conn):
        pytest.fail("Existing connection reused")
    assert conn.mock_calls == []


@pytest.mark.parametrize("transaction", [(1, 1), (1, -1), (2, 1), None])
def test_snapshot_never_commits_or_rolls_back_someone_elses_transaction(transaction):
    conn = Mock(autocommit_state=True)
    cur = conn.cursor.return_value
    cur.fetchone.return_value = transaction
    with pytest.raises(SqlError, match="DEDICATED_READER_REQUIRED"), landing_snapshot_transaction(conn):
        pytest.fail("Existing transaction reused")
    cur.execute.assert_called_once_with("SELECT @@TRANCOUNT, XACT_STATE()")
    conn.commit.assert_not_called()
    conn.rollback.assert_not_called()
    conn.autocommit.assert_not_called()
    cur.close.assert_called_once()
