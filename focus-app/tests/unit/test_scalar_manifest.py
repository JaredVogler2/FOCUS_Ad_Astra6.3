"""Reuse is local to a column and cannot transfer SQL validity across types or reads."""

from types import MappingProxyType

import pytest

from focus.data import projections as p
from focus.data.fixture_display import _pages
from focus.data.fixture_pages import SnapshotPages
from focus.data.sql import SqlError
from tests.unit.test_fixture_projection_fastpath import SCOPE, SID, _scalar
from tests.unit.test_projection_manifest_speed import _reference

TABLE = "focus.SnapshotEdge"


class _Text(str):
    pass


def _edge(i):
    row = {c.name: _scalar(c) for c in p._fields(TABLE)}
    return row | {"EdgeId": f"EDG-{i:064x}", "EvidenceRefsJson": '["],[" , "😀\\n"]'}


def _stored(folder, records):
    tables = {TABLE: list(_pages(folder, records))}
    return SnapshotPages(folder, SCOPE, {"schema_version": 1, "tables": tables})


@pytest.mark.parametrize(
    "change,error",
    [
        ({"LagMinutes": True}, "INVALID_INTEGER"),
        ({"LagMinutes": 1.0}, "INVALID_INTEGER"),
        ({"IsHard": 0}, "INVALID_BIT"),
        ({"Basis": _Text("x")}, "INVALID_TEXT"),
        ({"EdgeType": "y" * 17}, "INVALID_LENGTH"),
        ({"LagMinutes": 2**31}, "INVALID_INTEGER"),
        ({"EdgeType": "é"}, "UNVERIFIED_CODEPAGE"),
        ({"EvidenceRefsJson": "\0"}, "INVALID_TEXT"),
        ({"Basis": None}, "REQUIRED_VALUE_MISSING"),
        ({"SnapshotId": "SNP-" + "b" * 64}, "PROJECTION_READBACK_MISMATCH"),
    ],
)
def test_repeated_row_does_not_validate_other_types_or_columns(change, error):
    first = _edge(1)
    first["FromJobId"] = "y" * 17  # legal here, too wide for EdgeType
    with pytest.raises(SqlError, match=error):
        p.projection_manifest({TABLE: [first, _edge(2) | change]})


def test_nullable_fields_and_closed_column_set():
    row = _edge(1)
    del row["FromJobId"]
    expected = _reference(TABLE, [row])
    for source in (row, MappingProxyType(row)):
        assert p.projection_manifest({TABLE: [source]}).tables[0].sha256 == expected
    for source in (row, _edge(1)):
        with pytest.raises(SqlError, match="COLUMN_NOT_ALLOWLISTED"):
            p.projection_manifest({TABLE: [source | {"Unknown": None}]})
    del row["ToJobId"]
    with pytest.raises(SqlError, match="REQUIRED_VALUE_MISSING"):
        p.projection_manifest({TABLE: [row]})


def test_stored_rows_checked_in_page_order_and_against_frozen_hash(tmp_path):
    rows = [_edge(i) for i in range(257)]
    manifest = p.projection_manifest({TABLE: rows[::-1]})
    assert manifest.tables[0].sha256 == _reference(TABLE, rows)
    p.verify_projections(_stored(tmp_path, rows), SID, manifest)

    for replacement in (rows[255], rows[254]):
        pages = _stored(tmp_path, [*rows[:-1], replacement])
        with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
            p.projection_manifest(pages)
    # Rebuilt pages pass their own file hashes. Even a valid changed field must
    # disagree with the independently frozen manifest.
    rows[-1]["LagMinutes"] += 1
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        p.verify_projections(_stored(tmp_path, rows), SID, manifest)
