"""Catalog probes against the restricted SQL Server rehearsal replica only."""

import os
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes
from focus.data.datasets import REGISTRY, SqlDatasetReader
from focus.data.discovery import discover, load_contracts
from focus.data.discovery_store import Discoveries, Finding
from focus.data.source_cli import record_discovery

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL required"),
]

FLOW = "WEB_APP.FOCUS_FLOW_BUDGET"


class AbortProbe(Exception):
    """Force rollback of test-only DDL, including on an unexpected successful result."""


def test_discovery_records_every_outcome(_disposable):
    store = _disposable
    receipts = Discoveries(store)
    scope = "SITE=DEMO;DISCOVERY=" + uuid4().hex

    def probe(cur, **kwargs):
        return discover(cur, scope, "fixture", catalog=store.catalog, **kwargs)

    with store.transaction() as cur:
        match = probe(cur)
        assert match.outcome == "MATCH", match.findings
        assert match.payload == load_contracts().objects
        cur.execute("SELECT @@TRANCOUNT")
        assert cur.fetchone() == (1,)
    with pytest.raises(AbortProbe), store.transaction() as cur:
        cur.execute(f"ALTER TABLE {store.resolve(FLOW)} DROP COLUMN [TOTAL_MECHANICS]")
        drift = probe(cur)
        assert drift.findings == (Finding("COLUMN_MISSING", FLOW, "TOTAL_MECHANICS", "int"),)
        raise AbortProbe
    for result, outcome in (
        (match, "MATCH"),
        (drift, "DRIFT"),
        (probe(None), "NOT_PROBED"),
        (probe(None, failed=True), "FAILED"),
    ):
        assert result.outcome == outcome
        assert receipts.read(receipts.record(result)) == result


def test_schema_drift_names_column(_disposable):
    store = _disposable
    with closing(store.factory.connect()) as conn:
        try:
            with closing(conn.cursor()) as cur:
                cur.execute(
                    f"ALTER TABLE {store.resolve(FLOW)} ALTER COLUMN [TOTAL_MECHANICS] decimal(9,2) NULL"
                )
            result = discover(conn, "DISCOVERY-DIFF", "fixture", catalog=store.catalog)
            assert result.outcome == "DRIFT"
            assert result.findings == (
                Finding("SCHEMA_DRIFT", FLOW, "TOTAL_MECHANICS", "int", "decimal(9,2)"),
            )
            reader = SqlDatasetReader(catalog=store.catalog)
            capture = reader.capture(REGISTRY["flow_budget"], conn, FIXTURE_CLOCK.now())
            assert (capture.status, capture.error_code, capture.error_detail) == (
                "FAILED",
                "SCHEMA_DRIFT",
                "TOTAL_MECHANICS",
            )
            assert not capture.rows
        finally:
            conn.rollback()
    # The disposable DDL is gone before the receipt is committed.
    report = record_discovery(store, result)
    assert report["status"] == "invalid" and report["recorded"]
    assert Discoveries(store).read(report["discovery_run_id"]) == result
    if target := os.environ.get("FOCUS_DRIFT_OUT"):
        report["capture"] = {
            "dataset": capture.dataset,
            "status": capture.status,
            "error_code": capture.error_code,
            "column": capture.error_detail,
        }
        Path(target).write_bytes(canonical_bytes(report) + b"\n")


def test_changed_definition_and_unknown_reserved_names_are_collisions(_disposable):
    store = _disposable
    with pytest.raises(AbortProbe), store.transaction() as cur:
        cur.execute("CREATE TABLE [dbo].[FOCUS_DiscoveryTest](n int NULL)")
        cur.execute("ALTER TABLE [focus].[DiscoveryRun] ADD TestExtension int NULL")
        cur.execute("CREATE TABLE [gridiron].[DiscoveryTest](n int NULL)")
        result = discover(cur, "DISCOVERY-COLLISIONS", "fixture", catalog=store.catalog)
        assert result.outcome == "DRIFT"
        assert result.findings == (
            Finding("NAME_COLLISION", "dbo.FOCUS_DiscoveryTest"),
            Finding("NAME_COLLISION", "focus.DiscoveryRun"),
            Finding("NAME_COLLISION", "gridiron.DiscoveryTest"),
        )
        raise AbortProbe
    with store.transaction() as cur:
        result = discover(cur, "AFTER-ROLLBACK", "fixture", catalog=store.catalog)
        assert result.outcome == "MATCH"
