"""Schema comparison is exact and read-only; no business rows enter a receipt."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from focus import cli
from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import discovery, source_cli
from focus.data.catalog import SqlCatalog
from focus.data.discovery import (
    CatalogObservation,
    ContractSet,
    Finding,
    ObservedColumn,
    collision_check,
    compare,
    discover,
    load_contracts,
    observe_catalog,
)
from focus.data.discovery_store import Discoveries
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError

ROOT = Path(__file__).resolve().parents[2]
FLOW = "WEB_APP.FOCUS_FLOW_BUDGET"
LANDING = "focus_stage.ProducerReceipt"
SCOPE = "SITE=DEMO;PROGRAM=787"


@pytest.fixture(scope="module")
def catalog():
    return SqlCatalog(ROOT)


@pytest.fixture(scope="module")
def contracts():
    return load_contracts(ROOT / "schema")


def test_both_contracts_and_column_order_bind_fingerprint(contracts, catalog):
    web = {name for name in catalog.source_tables if name.startswith("WEB_APP.")}
    assert set(contracts.objects) == web | catalog.landing_tables
    assert len(web) == 28 and len(catalog.landing_tables) == 24
    assert load_contracts().sha256 == contracts.sha256
    for name in (FLOW, LANDING):
        changed = dict(contracts.objects)
        changed[name] = changed[name][::-1]
        assert ContractSet(changed).sha256 != contracts.sha256
    with pytest.raises(TypeError):
        contracts.objects[FLOW] = ()


def test_compare_reports_every_drift_and_retains_case():
    a = ObservedColumn("Col_A", "nvarchar(12)", False)
    b = ObservedColumn("B", "bit", False)
    c = ObservedColumn("C", "datetime2(3)", True)
    d = ObservedColumn("D", "decimal(9,2)", True)
    original = ContractSet({LANDING: (a,), FLOW: (a, b, c, d)})
    changed = CatalogObservation(
        {
            FLOW: (
                replace(a, name="col_a"),
                replace(b, nullable=True),
                replace(d, sql_type="decimal(8,2)"),
                replace(c, sql_type="datetime2(6)"),
            )
        }
    )
    assert compare(original, changed) == [
        Finding("COLUMN_MISSING", FLOW, "Col_A", "nvarchar(12)"),
        Finding("SCHEMA_DRIFT", FLOW, "B", "bit NOT NULL", "bit NULL"),
        Finding("SCHEMA_DRIFT", FLOW, "C", "datetime2(3) ordinal=3", "datetime2(6) ordinal=4"),
        Finding("SCHEMA_DRIFT", FLOW, "D", "decimal(9,2) ordinal=4", "decimal(8,2) ordinal=3"),
        Finding("COLUMN_UNEXPECTED", FLOW, "col_a", None, "nvarchar(12)"),
        Finding("OBJECT_MISSING", LANDING),
    ]
    assert compare(original, CatalogObservation({FLOW: (a, c, d), LANDING: (a,)})) == [
        Finding("COLUMN_MISSING", FLOW, "B", "bit")
    ]


def test_schema_drift_names_column(contracts):
    actual = dict(contracts.objects)
    actual[FLOW] = tuple(
        replace(c, sql_type="decimal(9,2)") if c.name == "TOTAL_MECHANICS" else c for c in actual[FLOW]
    )
    assert compare(contracts, CatalogObservation(actual)) == [
        Finding("SCHEMA_DRIFT", FLOW, "TOTAL_MECHANICS", "int", "decimal(9,2)")
    ]


@pytest.mark.parametrize("placement", ["schemas", "webapp_prefix"])
def test_read_only_cursor_maps_physical_and_ordered_metadata(placement):
    catalog = SqlCatalog(ROOT, placement)
    view = "focus.vActiveCustomerOperator"
    schema, table = catalog.resolve(LANDING)[1:-1].split("].[")
    vs, vt = catalog.resolve(view)[1:-1].split("].[")
    cur = Mock(spec=["execute", "fetchall"])
    cur.fetchall.return_value = [
        (schema, table, "U ", 2, "B", "sys", "datetimeoffset", 10, 32, 6, True),
        (schema, table, "U ", 1, "A", "sys", "nvarchar", 64, 0, 0, False),
        (schema, table, "U ", 4, "D", "sys", "decimal", 9, 18, 4, True),
        (schema, table, "U ", 7, "G", "sys", "nvarchar", -1, 0, 0, True),
        (vs, vt, "V ", 1, "CUSTOMER", "sys", "varchar", 64, 0, 0, True),
        ("WEB_APP", "FOCUS_FLOW_BUDGET", "V ", 1, "A", "sys", "int", 4, 10, 0, False),
        ("WEB_APP", "Focus_Flow_Budget", "U ", 1, "A", "sys", "int", 4, 10, 0, False),
    ]
    assert observe_catalog(cur, (FLOW, LANDING, view), catalog=catalog).objects == {
        LANDING: (
            ObservedColumn("A", "nvarchar(32)", False),
            ObservedColumn("B", "datetimeoffset(6)", True),
            ObservedColumn("D", "decimal(18,4)", True),
            ObservedColumn("G", "nvarchar(max)", True),
        ),
        view: (ObservedColumn("CUSTOMER", "varchar(64)", True),),
    }
    sql, params = cur.execute.call_args.args
    assert sql.startswith("SELECT ") and "sys.columns" in sql and "sys.types" in sql
    assert "SELECT *" not in sql and table not in sql
    assert [schema, table] in strict_loads(params[0])


def test_unregistered_objects_rejected_before_sql(catalog):
    conn = Mock()
    for name in ("WEB_APP.anything", "focus.Policy", "focus.Event", "WEB_APP.X;SELECT 1"):
        with pytest.raises(SqlError, match="OBJECT_NOT_ALLOWLISTED"):
            observe_catalog(conn, [name], catalog=catalog)
    conn.cursor.assert_not_called()


def test_failure_sanitized_and_connection_ownership(catalog, tmp_path):
    conn = Mock()
    cur = conn.cursor.return_value
    cur.execute.side_effect = RuntimeError("sensitive connection error")
    receipt = discover(conn, SCOPE, "fixture", catalog=catalog, clock=FIXTURE_CLOCK)
    assert receipt.outcome == "FAILED"
    assert b"sensitive" not in canonical_bytes(receipt)
    cur.close.assert_called_once()
    conn.close.assert_not_called()
    conn.commit.assert_not_called()
    conn.rollback.assert_not_called()
    repo = Discoveries(FixtureStore(tmp_path))
    assert repo.read(repo.record(receipt)) == receipt


def test_discovery_records_every_outcome(catalog, contracts, monkeypatch, tmp_path):
    repo = Discoveries(FixtureStore(tmp_path))
    observed = dict(contracts.objects)
    mode = "fixture"
    monkeypatch.setattr(discovery, "observe_catalog", lambda *a, **k: CatalogObservation(observed))
    monkeypatch.setattr(discovery, "collision_check", lambda *a: [])
    for conn, outcome, failed in (
        (None, "NOT_PROBED", False),
        (None, "FAILED", True),
        (object(), "MATCH", False),
        (object(), "DRIFT", False),
    ):
        if outcome == "DRIFT":
            observed.pop(LANDING)
        receipt = discover(conn, outcome, mode, failed=failed, catalog=catalog, clock=FIXTURE_CLOCK)
        assert receipt.outcome == outcome
        assert receipt.contracts_sha == contracts.sha256
        assert repo.read(repo.record(receipt)) == receipt
        assert receipt.findings == ((Finding("OBJECT_MISSING", LANDING),) if outcome == "DRIFT" else ())


def test_collision_check_requires_visibility(catalog):
    cur = Mock(spec=["execute", "fetchone"])
    cur.fetchone.return_value = (0,)
    with pytest.raises(SqlError, match="SQL_PERMISSION_DENIED"):
        collision_check(cur, catalog)


def test_collision_check_detects_definition_changes(catalog, monkeypatch):
    from focus import migrations
    from focus.duration_migration import duration_update

    _, reference = duration_update(ROOT, migrations.build_baseline(ROOT))
    actual = strict_loads(canonical_bytes(reference))
    actual["modules"]["focus.usp_StagePlan"][-1] = "f" * 64
    del actual["columns"]["focus.DiscoveryRun.ScopeKey"]
    actual["objects"]["focus.Unexpected"] = ["U ", None, None]
    monkeypatch.setattr(discovery.schema_diff, "capture", lambda cur: actual)
    cursor = Mock(spec=["execute", "fetchall"])
    cursor.fetchall.return_value = [
        ("focus", "Unexpected", "U "),
        ("WEB_APP", "FOCUS_FLOW_BUDGET", "U "),
        ("WEB_APP", "FOCUS_Occupied", "V "),
    ]
    assert collision_check(cursor, catalog) == [
        Finding("NAME_COLLISION", "WEB_APP.FOCUS_Occupied"),
        Finding("NAME_COLLISION", "focus.DiscoveryRun"),
        Finding("NAME_COLLISION", "focus.Unexpected"),
        Finding("NAME_COLLISION", "focus.usp_StagePlan"),
    ]


def test_read_only_guard_also_covers_shared_catalog_queries(catalog, monkeypatch):
    cursor = Mock(spec=["execute", "fetchone"])
    cursor.fetchone.return_value = (1,)
    monkeypatch.setitem(
        discovery.schema_diff._QUERIES, "schemas", (1, "owner", "UPDATE forbidden SET a=1")
    )
    with pytest.raises(SqlError, match="NOT_READ_ONLY"):
        collision_check(cursor, catalog)
    cursor.execute.assert_called_once()
    assert cursor.execute.call_args.args[0].startswith("SELECT HAS_PERMS_BY_NAME")


@pytest.mark.parametrize(
    ("outcome", "exit_code"),
    [("MATCH", 0), ("DRIFT", 2), ("NOT_PROBED", 3), ("FAILED", 1)],
)
def test_cli_records_then_reports_each_outcome(
    outcome, exit_code, capsys, tmp_path, monkeypatch, contracts
):
    settings = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    monkeypatch.setattr(source_cli, "load_settings", lambda: settings)
    if outcome != "NOT_PROBED":
        observed = dict(contracts.objects)
        if outcome == "DRIFT":
            del observed[LANDING]
        monkeypatch.setattr(discovery, "observe_catalog", lambda *a, **k: CatalogObservation(observed))
        monkeypatch.setattr(discovery, "collision_check", lambda *a: [])
        result = discover(object(), settings.scope_key, "fixture", failed=outcome == "FAILED")
        monkeypatch.setattr(source_cli, "discover", lambda *a: result)

    assert cli.main(["source-discover", "--read-only", "--mode", "fixture"]) == exit_code
    output = capsys.readouterr()
    report = strict_loads(output.out)
    assert not output.err
    assert report["outcome"] == outcome and report["recorded"] is True
    repo = Discoveries(FixtureStore(tmp_path / settings.scenario_id))
    receipt = repo.read(report["discovery_run_id"])
    assert receipt.outcome == outcome
    assert report["contracts_sha"] == contracts.sha256
    assert canonical_bytes(report["findings"]) == canonical_bytes(receipt.findings)


def test_cli_requires_read_only_and_does_not_claim_unpersisted_results(capsys, monkeypatch, tmp_path):
    settings = load_settings({"FOCUS_ROLE": "source", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    monkeypatch.setattr(source_cli, "load_settings", lambda: settings)
    assert cli.main(["source-discover"]) == 2
    assert strict_loads(capsys.readouterr().out)["code"] == "INVALID_ARGUMENTS"
    assert not any(tmp_path.iterdir())
    monkeypatch.setattr(Discoveries, "record", Mock(side_effect=SqlError("REPOSITORY_UNAVAILABLE")))
    assert cli.main(["source-discover", "--read-only"]) == 1
    report = strict_loads(capsys.readouterr().out)
    assert report["recorded"] is False and report["code"] == "REPOSITORY_UNAVAILABLE"
    assert "discovery_run_id" not in report
