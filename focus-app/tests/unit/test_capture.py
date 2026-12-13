"""The status, type and identity contract precedes any admission decision."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import Mock

from focus.data.datasets import REGISTRY, FixtureDatasetReader, SqlDatasetReader

CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)


def fixture(tmp_path, name, rows=(), **receipt):
    spec = REGISTRY[name]
    path = tmp_path / (name + ".json")
    doc = {
        "receipt": {
            "dataset": name,
            "source_timezone": "America/New_York",
            "captured_at_utc": CUT.isoformat(),
            "certified_empty": False,
            **receipt,
        },
        "columns": spec.projection,
        "rows": list(rows),
    }
    path.write_text(json.dumps(doc))
    return FixtureDatasetReader().capture(spec, tmp_path, CUT)


def test_missing_invalid_empty_and_certified_are_distinct(tmp_path):
    spec = REGISTRY["master_task_list"]
    capture = lambda: FixtureDatasetReader().capture(spec, tmp_path, CUT)
    assert capture().error_code == "DATASET_MISSING"
    (tmp_path / "master_task_list.json").write_text("[]")
    assert capture().error_code == "DATASET_INVALID"
    assert fixture(tmp_path, spec.name).status == "EMPTY_UNCERTIFIED"
    assert fixture(tmp_path, spec.name, certified_empty=True).status == "CERTIFIED_EMPTY"
    assert fixture(tmp_path, spec.name, certified_empty="false").status == "FAILED"


def test_failure_is_not_empty():
    spec = REGISTRY["master_task_list"]
    reader = SqlDatasetReader()
    assert reader.capture(spec, None, CUT).error_detail == "SQL_NOT_CONFIGURED"
    conn = Mock()
    conn.cursor.side_effect = TimeoutError("must not leak connection details")
    result = reader.capture(spec, conn, CUT)
    assert result.status == "FAILED" and result.error_code == "SOURCE_QUERY_FAILED"
    assert not result.rows and "details" not in str(result)
    conn.reset_mock()
    result = reader.capture(replace(spec, source_object="WEB_APP.SOMETHING_ELSE"), conn, CUT)
    assert result.error_detail == "OBJECT_NOT_ALLOWLISTED"
    conn.cursor.assert_not_called()


def test_fixture_projection_and_key_guard(tmp_path):
    spec = REGISTRY["master_task_list"]
    assert fixture(tmp_path, spec.name, [{}]).error_code == "SCHEMA_DRIFT"
    bad = dict.fromkeys(spec.projection)
    bad.update(LINE_NUMBER="1301", SHOP_ORDER_IDENTIFIER=" s ", SHOP_ORDER_STATUS="OPEN")
    assert fixture(tmp_path, spec.name, [bad]).error_code == "SOURCE_VALUE_INVALID"


def test_cutoff_requires_a_zone_and_all_future_rows_are_certified_empty(tmp_path):
    row = {
        "LINE_NUMBER": 1301,
        "SOI": " A ",
        "PERFORMED_ELAPSED_MINUTES": 15,
        "REMAINING_ELAPSED_MINUTES": 15,
        "AS_OF_UTC": "2026-10-27T16:00:00",
        "EVIDENCE_REF": "synthetic",
    }
    assert fixture(tmp_path, "work_progress", [row]).error_code == "NAIVE_DATETIME"
    row["AS_OF_UTC"] += "Z"
    assert fixture(tmp_path, "work_progress", [row]).status == "CERTIFIED_EMPTY"


def test_latest_revision_at_cut_preserves_void_flag(tmp_path):
    spec = REGISTRY["part_events"]
    rows = []
    for rev in ["1", "2", "10", "x"]:
        row = dict.fromkeys(spec.projection)
        stamp = "2026-10-26T09:59:00Z" if rev != "10" else "2026-10-26T10:00:01Z"
        row.update(
            RECORD_ID=10,
            EVENT="REOPENED",
            EFFECTIVE_AT_UTC=stamp,
            OBSERVED_AT_UTC=stamp,
            PART_EVENT_KEY="one",
            SOURCE_REVISION=rev,
            IS_VOIDED=rev == "2",
            EVIDENCE_REF="test",
        )
        rows.append(row)
    capture = fixture(tmp_path, spec.name, rows)
    assert capture.status == "ROWS" and len(capture.rows) == 1
    assert capture.rows[0]["SOURCE_REVISION"] == "2" and capture.rows[0]["IS_VOIDED"] is True
    assert fixture(tmp_path, spec.name, reversed(rows)).content_sha == capture.content_sha
