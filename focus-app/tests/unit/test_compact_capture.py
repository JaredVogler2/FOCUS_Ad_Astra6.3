"""Compare compact captures with full SQL ordering and independently encoded journal rows."""

import gzip
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.capture_journal import _decode, _encode
from focus.data.datasets import REGISTRY, CaptureResult, FixtureDatasetReader, _Rows
from focus.data.source_values import RowPacker, SourceValueError, canonical_row, row_bytes
from focus.data.sql import source_sort_key


def test_projection_order_typed_values_and_bounded_storage():
    columns = ("line", "operation", "rework", "null", "count")
    packer = RowPacker(columns)
    original = {"count": 1, "rework": True, "line": int("1301"), "null": None, "operation": "a \u0301 "}
    row = packer.pack(original)
    expected = MappingProxyType({key: original[key] for key in columns})
    assert row == expected and expected == row
    assert tuple(row) == columns and tuple(reversed(row)) == columns[::-1]
    assert list(row.items()) == list(expected.items())
    assert list(row.values()) == list(expected.values())
    assert row.get("null", True) is None and row.get("absent", True) is True
    assert type(row["count"]) is int and row["rework"] is True
    assert row_bytes(row) == canonical_bytes(expected) == canonical_bytes(row)
    for i in range(2000, 3000):
        packer.pack(dict(original, line=i))
    again = packer.pack(dict(original, line=int("1301")))
    assert row._index is again._index and row["line"] is again["line"]
    assert len(packer._numbers) == packer._MAX_NUMBERS
    original["line"] = 5
    row.copy()["line"] = 6
    assert row["line"] == 1301
    with pytest.raises(KeyError):
        row["missing"]
    with pytest.raises(TypeError):
        hash(row)
    with pytest.raises(TypeError):
        row["line"] = 5
    with pytest.raises(TypeError):
        row._index["line"] = 2
    with pytest.raises(FrozenInstanceError):
        row._values = ()
    with pytest.raises(SourceValueError, match="SCHEMA_DRIFT"):
        RowPacker(("id", "id"))
    with pytest.raises(SourceValueError, match="SCHEMA_DRIFT"):
        packer.pack(dict(original, extra=7))
    assert CaptureResult("custom", "ROWS", rows=(original,)).rows[0] is original


def test_rejected_evidence_cannot_change_after_capture():
    raw = {"raw": {"list": [None, {"bad": "true "}]}}
    before = canonical_bytes(raw)
    row = RowPacker(("raw",)).pack(raw)
    raw["raw"]["list"][1]["bad"] = "false"
    raw["raw"]["list"].append(False)
    assert canonical_bytes(row) == row_bytes(row) == before
    with pytest.raises(TypeError):
        row["raw"]["list"][1]["bad"] = "true"
    with pytest.raises(TypeError):
        row["raw"]["list"][0] = False


def _stored(spec, capture):
    dataset = SimpleNamespace(
        id="d",
        run_id="r",
        source_object=spec.source_object,
        name=spec.name,
        mandatory=spec.required,
        schema_sha=capture.schema_sha,
        receipt_status=capture.status,
        rows_captured=len(capture.rows),
        query_sha=capture.query_sha,
        content_sha=capture.content_sha,
        captured_at=capture.captured_at_utc,
    )
    receipt = canonical_bytes(
        {
            "source_run_id": "r",
            "dataset_id": "d",
            "schema_version": 1,
            "columns": spec.projection,
            "observed_schema": capture.observed_schema,
            "receipt": capture.receipt,
            "conversions": capture.conversions,
            "error_code": None,
            "error_detail": None,
            "errors": capture.errors,
        }
    )
    return SimpleNamespace(dataset=dataset, receipt=receipt)


def test_dense_fixture_sql_ties_and_exact_journal_bytes(tmp_path):
    name = "master_task_list"
    spec = REGISTRY[name]
    file = Path("fixtures/inputs/manufacturing_demo") / f"{name}.json"
    doc = strict_loads(file.read_bytes())
    first = doc["rows"][0]
    # Include repeated prefix keys, different suffixes, nulls and UTF-16 ordinal ties.
    identifiers = ("AA", "AA ", "aa", "A\u0301", "Á", "🛫")
    rows = [
        dict(
            first,
            LINE_NUMBER=1301 + i % 3,
            SHOP_ORDER_IDENTIFIER=identifiers[i % len(identifiers)] + str(i % 199),
            SHOP_ORDER_DESCRIPTION=identifiers[(i // 7) % len(identifiers)],
            PARENT_SOI="yes" if i % 7 else None,
            RECORD_KEY=i,
        )
        for i in reversed(range(1500))
    ]
    rows.extend(
        [
            dict(first, LINE_NUMBER=9000, SHOP_ORDER_STATUS="COMPLETE"),
            dict(first, SHOP_ORDER_STATUS="COMPLETE"),
            dict(first, IS_REWORK="bad"),
            dict(first, IS_REWORK={"unsupported": [None, False, 0]}),
            dict(first),
            dict(first),
        ]
    )
    doc["rows"] = rows
    (tmp_path / file.name).write_bytes(canonical_bytes(doc))
    capture = FixtureDatasetReader().capture(spec, tmp_path, datetime(2026, 10, 26, 10, tzinfo=UTC))
    assert capture.status == "ROWS" and len(capture.rows) == len(rows) - 1
    # Reference performs a full sort including every projected field.
    reference = [canonical_row(spec, r) for r in rows if r["LINE_NUMBER"] != 9000]
    reference.sort(
        key=lambda pair: (
            (1, canonical_bytes(pair[0])) if pair[1] else (0, source_sort_key(spec, pair[0]))
        )
    )
    lines = [canonical_bytes(row) + b"\n" for row, _ in reference]
    expected = b"".join(lines)
    assert capture.content_sha == sha256(expected).hexdigest()
    assert [err["ordinal"] for err in capture.errors] == [len(lines) - 2, len(lines) - 1]
    compressed = BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode="wb", mtime=0, compresslevel=2) as stream:
        for line in lines:
            stream.write(line)
    assert _encode(capture) == compressed.getvalue()
    restored = _decode(_stored(spec, capture), "r", expected)
    assert restored == capture
    assert _encode(restored) == compressed.getvalue()
    assert all(tuple(row) == spec.projection for row in restored.rows)
    # SQL reader receives tuples, already ordered, and must hash exactly the same bytes.
    result = _Rows(spec)
    for row, _ in reference:
        result.add(*canonical_row(spec, tuple(row[k] for k in spec.projection)))
    assert result.hasher.hexdigest() == capture.content_sha
    assert tuple(result.rows) == capture.rows and tuple(result.errors) == capture.errors
