"""Exercise checks that must survive decoding projection pages in a single pass."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import fixture_pages, projections
from focus.data.sql import SqlError
from tests.unit.test_fixture_projection_fastpath import _scalar
from tests.unit.test_projections import NOTE, SNAPSHOT, note


def _table(tmp_path, raw, count=1):
    ref = {"sha": sha256(raw).hexdigest(), "bytes": len(raw), "count": count}
    (tmp_path / (ref["sha"] + ".rows")).write_bytes(raw)
    return fixture_pages.SnapshotTable(tmp_path, SNAPSHOT, [ref])


def _row():
    return note(1) | {"Detail": "A", "EntityKey": None}


@pytest.mark.parametrize(
    "change",
    [
        (b'"Detail":"A"', b'"Detail":"A","Detail":"A"'),
        (b'"Detail":"A"', b'"Detail":"B","Detail":"A"'),
        (b'"Detail":"A"', b'"Detail":"A","\\u0044etail":"A"'),
        (b'"Detail":"A"', b'"Detail":"\\u0041"'),
        (b'"Detail":"A"', b'"Detail":"\\ud800"'),
        (b'"Detail":"A"', b'"Detail":"\xff"'),
        (b'"Detail":"A"', b'"Detail":"\x00"'),
        (b'"Detail":"A"', b'"Detail": {"x":1,"x":1}'),
        (b'"Detail":"A"', b'"Detail":{"x":1,"x":1}'),
        (b'"Occurrences":2', b'"Occurrences":2.0'),
        (b'"Occurrences":2', b'"Occurrences":-0'),
        (b'"Occurrences":2', b'"Occurrences":NaN'),
        (b'"Occurrences":2', b'"Occurrences":Infinity'),
        (b'"Occurrences":2', b'"Occurrences":-Infinity'),
        (b'"Occurrences":2', b'"Occurrences":2e0'),
        (b'"Occurrences":2', b'"Occurrences": 2'),
        (b'"Detail":"A","EntityKey":null', b'"EntityKey":null,"Detail":"A"'),
        (SNAPSHOT.encode(), b"SNP-" + b"0" * 64),
    ],
)
def test_damaged_late_row_fails_before_first_row_even_with_fresh_hash(tmp_path, change):
    first = canonical_bytes(_row() | {"NoteSeq": 0})
    last = canonical_bytes(_row())
    invalid = last.replace(*change)
    assert invalid != last
    table = _table(tmp_path, b"[" + first + b"," + invalid + b"]", count=2)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        next(iter(table))


@pytest.mark.parametrize(
    "text",
    [
        "ASCII",
        "],[",
        'x],["y\\',
        "[[1],[2]],",
        '":{',
        '":[',
        "\x01\t\n\r\b\f",
        "é",
        "e\u0301",
        "😀",
        "ends  ",
        "\\ud800",
        "A" * 100,
    ],
)
def test_checked_page_and_typed_wire_match_for_ambiguous_text(tmp_path, text):
    rows = [_row() | {"Detail": text, "NoteSeq": i} for i in range(2)]
    raw = canonical_bytes(rows)
    table = _table(tmp_path, raw, count=2)
    read = list(table)
    assert read == strict_loads(raw) and canonical_bytes(read) == raw
    assert projections.projection_manifest({NOTE: read}) == projections.projection_manifest(
        {NOTE: rows}
    )
    assert (
        projections.projection_manifest({NOTE: read}).tables[0].sha256
        == sha256(
            b"".join(projections._wire(projections._typed(NOTE, row).values()) for row in rows)
        ).hexdigest()
    )


def test_repeated_concurrent_reads_are_fully_detached(tmp_path):
    row = _row()
    table = _table(tmp_path, canonical_bytes([row]))

    def fetch(_):
        decoded = next(iter(table))
        assert decoded == row
        decoded.clear()

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, range(30)))
    assert list(table) == [row]


def test_fast_path_uses_sql_validators_for_each_simple_layout():
    kinds = {"char", "varchar", "nchar", "nvarchar", "bit", "tinyint", "smallint", "int", "bigint"}
    for table in projections._keys():
        for column in projections._fields(table):
            if column.sql_type.partition("(")[0] not in kinds:
                continue
            actual = projections._normalize(column)
            validator = projections._converter(column)
            for raw in (
                _scalar(column),
                True,
                False,
                -1,
                0,
                2**63,
                1.0,
                "A",
                "A\x00",
                "\ud800",
                "😀",
                [],
                {},
            ):
                try:
                    expected = validator(raw)
                except SqlError as exc:
                    for from_sql in (True, False):
                        with pytest.raises(SqlError) as rejected:
                            actual(raw, from_sql)
                        assert str(rejected.value) == str(exc)
                else:
                    assert actual(raw, True) is expected and actual(raw) is expected
            if column.nullable:
                assert actual(None, True) is actual(None) is None
            else:
                with pytest.raises(SqlError, match="REQUIRED_VALUE_MISSING"):
                    actual(None)
