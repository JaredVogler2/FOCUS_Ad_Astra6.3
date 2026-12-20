"""A real, uncapped read of each dataset in the synthetic replica."""

import os
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.data.datasets import REGISTRY, FixtureDatasetReader, SqlDatasetReader, planning_datasets
from focus.data.scope import ScopeConfig, build_census, wip_lines
from focus.data.sql import landing_snapshot_transaction
from focus.policy import load_policy

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="requires the disposable replica"
    ),
]
ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "fixtures/inputs/manufacturing_demo"
CUT = FIXTURE_CLOCK.now()


def test_sql_and_fixture_readers_agree(_disposable):
    sql = SqlDatasetReader(catalog=_disposable.catalog)
    files = FixtureDatasetReader()
    failures = []
    checked = 0
    with closing(_disposable.factory.connect_reader()) as conn, landing_snapshot_transaction(conn):
        for spec in planning_datasets():
            if spec.layer == "DERIVED":
                continue
            checked += 1
            actual = sql.capture(spec, conn, CUT)
            expected = files.capture(spec, DEMO, CUT)
            assert expected.captured and not expected.errors
            if actual.status == "FAILED":
                failures.append((spec.name, actual.error_code, actual.error_detail))
            elif actual.rows != expected.rows:
                first = next(
                    (
                        (i, key)
                        for i, (a, b) in enumerate(zip(actual.rows, expected.rows))
                        for key in actual.columns
                        if a[key] != b[key]
                    ),
                    None,
                )
                failures.append((spec.name, len(actual.rows), len(expected.rows), first))
            elif actual.errors or (
                actual.columns,
                actual.schema_sha,
                actual.content_sha,
                actual.query_sha,
            ) != (expected.columns, expected.schema_sha, expected.content_sha, expected.query_sha):
                failures.append((spec.name, "metadata", len(actual.errors)))
    assert checked == 45 and not failures, str(failures)


def test_clock_watermark_certifies_empty_before_first_demo_observation(_disposable):
    sql = SqlDatasetReader(catalog=_disposable.catalog)
    files = FixtureDatasetReader()
    spec = REGISTRY["clock_observations"]
    with closing(_disposable.factory.connect_reader()) as conn, landing_snapshot_transaction(conn):
        for cutoff, status, count in (
            (CUT - timedelta(days=1), "CERTIFIED_EMPTY", 0),
            (CUT, "ROWS", 5),
        ):
            actual = sql.capture(spec, conn, cutoff)
            expected = files.capture(spec, DEMO, cutoff)
            assert actual.status == expected.status == status
            assert len(actual.rows) == count and actual.rows == expected.rows
            assert actual.content_sha == expected.content_sha
            assert not actual.receipt["certified_empty"]
            assert actual.receipt["covered_through_utc"] >= cutoff


def test_landing_snapshot_batch_isolation(_disposable):
    reader = SqlDatasetReader(catalog=_disposable.catalog)
    spec = REGISTRY["work_progress"]
    with closing(_disposable.factory.connect_reader()) as conn:
        snapshot = _disposable.resolve(spec.source_object)
        receipts = _disposable.resolve("focus_stage.ProducerReceipt")
        batch = "B2-" + uuid4().hex
        old = None
        try:
            with landing_snapshot_transaction(conn):
                before = reader.capture(spec, conn, CUT)
                assert before.status == "ROWS" and len(before.rows) == 1, (
                    before.error_code,
                    before.error_detail,
                )
                old = before.receipt["current_batch_id"]
                with _disposable.transaction() as cursor:
                    cursor.execute(
                        f"INSERT INTO {snapshot} (BatchId,LineNumber,Soi,PerformedElapsedMinutes,RemainingElapsedMinutes,AsOfUtc) "
                        f"SELECT %s,LineNumber,Soi,PerformedElapsedMinutes+1,RemainingElapsedMinutes-1,AsOfUtc "
                        f"FROM {snapshot} WHERE BatchId=%s",
                        (batch, old),
                    )
                    cursor.execute(
                        f"UPDATE {receipts} SET CurrentBatchId=%s WHERE Feed=%s AND CurrentBatchId=%s",
                        (batch, spec.name, old),
                    )
                during = reader.capture(spec, conn, CUT)
                assert during.receipt == before.receipt and during.rows == before.rows
            after = reader.capture(spec, conn, CUT)
            assert after.receipt["current_batch_id"] == batch
            key = "PERFORMED_ELAPSED_MINUTES"
            assert len(after.rows) == 1 and after.rows[0][key] == before.rows[0][key] + 1
            assert after.content_sha != before.content_sha
            as_of = datetime.fromisoformat(after.rows[0]["AS_OF_UTC"]).replace(tzinfo=UTC)
            past = reader.capture(spec, conn, as_of - timedelta(seconds=1))
            assert past.error_code == "RECEIPT_ROWCOUNT_MISMATCH" and not past.captured
        finally:
            if old is not None:
                with _disposable.transaction() as cursor:
                    cursor.execute(
                        f"UPDATE {receipts} SET CurrentBatchId=%s WHERE Feed=%s AND CurrentBatchId=%s",
                        (old, spec.name, batch),
                    )


def test_wip_filter_is_byte_exact(_disposable):
    spec = REGISTRY["master_task_list"]
    table = _disposable.resolve(spec.source_object)
    extra = [
        (2001, "A", "Complete"),
        (2001, "B", "COMPLETE"),
        (2002, "A", "COMPLETE "),
        (2003, "A", "COMPLETE"),
    ]
    rows = [
        {"LINE_NUMBER": n, "SHOP_ORDER_IDENTIFIER": key, "SHOP_ORDER_STATUS": status}
        for n, key, status in extra
    ]
    active = wip_lines(rows)
    assert active == {2001, 2002}
    with closing(_disposable.factory.connect()) as conn:
        try:
            with closing(conn.cursor()) as cur:
                for line, soi, status in extra:
                    cur.execute(
                        f"INSERT INTO {table} (LINE_NUMBER,SHOP_ORDER_IDENTIFIER,SHOP_ORDER_STATUS,LOAD_TIMESTAMP) VALUES (%s,%s,%s,'2026-10-26')",
                        (line, soi, status),
                    )
            master = SqlDatasetReader(catalog=_disposable.catalog).capture(spec, conn, CUT)
            assert master.captured
            observed = [
                (r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"], r["SHOP_ORDER_STATUS"])
                for r in master.rows
                if r["LINE_NUMBER"] >= 2000
            ]
            assert observed == [row for row in extra if row[0] in active]
            census = build_census(master, ScopeConfig("DEMO", "787"), load_policy(ROOT, "rebuild-v1"))
            for line in active:
                job = census.by_id[census.job_index[line, "A"]]
                assert job.disposition == "QUARANTINED" and job.reasons == ("UNKNOWN_STATUS",)
            assert census.by_id[census.job_index[2001, "B"]].disposition == "VERIFIED_COMPLETE"
        finally:
            conn.rollback()


def test_unkeyed_certificates_are_stable_in_reverse_order(_disposable, tmp_path):
    import json

    spec = REGISTRY["soi_cert_requirements"]
    table = _disposable.resolve(spec.source_object)
    filename = spec.name + ".json"
    doc = json.loads((DEMO / filename).read_bytes())
    extra = [dict(doc["rows"][0], CRITICAL_PROCESS_NAME=v) for v in ("q", "Q", None, "Q ", "Q")]
    doc["rows"].extend(extra)
    (tmp_path / filename).write_text(json.dumps(doc))
    expected = FixtureDatasetReader().capture(spec, tmp_path, CUT)
    assert expected.captured and len(expected.rows) == len(doc["rows"])
    with closing(_disposable.factory.connect()) as conn:
        try:
            with closing(conn.cursor()) as cur:
                for row in reversed(extra):
                    cur.execute(
                        f"INSERT INTO {table} (SOI_ID,LINE_NUMBER,CRITICAL_PROCESS_NAME,CERT_CODE,CERT_TYPE,REQ_CERT,SNAPSHOT_TS) VALUES (%s,%s,%s,%s,%s,%s,%s)",
                        tuple(row[k] for k in spec.projection),
                    )
            actual = SqlDatasetReader(catalog=_disposable.catalog).capture(spec, conn, CUT)
            assert actual.captured and actual.rows == expected.rows
            assert actual.content_sha == expected.content_sha

            def memberships(capture):
                return [
                    (i, row["SOI_ID"], row["CERT_CODE"], row["CRITICAL_PROCESS_NAME"])
                    for i, row in enumerate(capture.rows)
                    if row["REQ_CERT"] == "Y"
                ]

            assert memberships(actual) == memberships(expected)
        finally:
            conn.rollback()


def test_streamed_sql_input_bytes_and_clocks_for_every_external_feed(_disposable):
    """Both traversals use one pinned landing transaction and identical clocks."""
    from dataclasses import replace

    from focus.data import capture_journal, freshness, sql_capture
    from focus.data.sourcetime import TimezonePolicy

    sql = SqlDatasetReader(catalog=_disposable.catalog, clock=FIXTURE_CLOCK)
    tz = TimezonePolicy.from_settings(None, "America/New_York", "America/New_York")
    checked = nonempty = rows = 0
    with (
        closing(_disposable.factory.connect_reader()) as conn,
        landing_snapshot_transaction(conn),
        sql_capture.trial(spool_bytes=1) as probe,
    ):
        for spec in planning_datasets():
            if spec.layer == "DERIVED":
                continue
            control = sql.capture(spec, conn, CUT)
            meta, prepared = probe.capture(sql, spec, conn, CUT, None, tz)
            assert meta == replace(control, rows=()), spec.name
            assert control.status != "FAILED", spec.name
            checked += 1
            if control.rows:
                nonempty += 1
                rows += len(control.rows)
                assert prepared.count == len(control.rows)
                assert prepared.compressed == capture_journal._encode(control), spec.name
                assert prepared.latest == freshness.row_clock(spec, control, tz), spec.name
            else:
                assert prepared is None
    assert checked == 45 and nonempty == probe.datasets == probe.spills > 0 and rows == probe.rows
