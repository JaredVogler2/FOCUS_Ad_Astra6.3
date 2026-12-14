"""Lossless stored UTF-16 readback changes neither typed validation nor canonical hashes."""

import pytest

from focus.data import projections as p
from focus.data.sql import SqlError
from tests.unit.test_projection_manifest_speed import _records
from tests.unit.test_scalar_manifest import TABLE, _edge
from tests.unit.test_snapshot_projection_bulk import _db_wire


@pytest.mark.parametrize("nullable", [True, False])
def test_whole_schema_matches_character_readback(nullable):
    for table in p._keys():
        rows = list(_db_wire(table, _records(table, nullable)))
        fields = p._fields(table)
        expressions, readers = p._stored_layout(table)
        assert len(fields) == len(readers)
        assert expressions.count("CONVERT(varbinary(max),") == sum(
            c.sql_type == "nvarchar(max)" for c in fields
        )
        encoded = [
            tuple(
                v.encode("utf-16-le") if v is not None and c.sql_type == "nvarchar(max)" else v
                for v, c in zip(row, fields, strict=True)
            )
            for row in rows
        ]
        assert p._digest_sql_rows(encoded, table, stored=True) == p._digest_sql_rows(rows, table)


@pytest.mark.parametrize("text", ["", "A ", "😀", "\ufeff", "日'本😅Ж" * 4001])
def test_complete_text_preserves_non_bmp_and_trailing_spaces(text):
    (row,) = _db_wire(TABLE, [_edge(1) | {"EvidenceRefsJson": text}])
    assert row[-1] == text
    encoded = (*row[:-1], text.encode("utf-16-le"))
    assert p._digest_sql_rows([encoded], TABLE, stored=True) == p._digest_sql_rows([row], TABLE)


@pytest.mark.parametrize(
    "bad", [None, "a", b"x", b"\x00\xd8", b"\x00\xdc", b"\x00\x00", bytearray(b"ab")]
)
def test_reject_missing_or_malformed_binary_result(bad):
    (row,) = _db_wire(TABLE, [_edge(1)])
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        p._digest_sql_rows([(*row[:-1], bad)], TABLE, stored=True)
