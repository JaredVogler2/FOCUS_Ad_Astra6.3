"""Manifest parity across the signed-off S05, S06 and S07 layouts."""

from datetime import date, datetime, timedelta
from hashlib import sha256
from itertools import permutations
from types import MappingProxyType

import pytest

from focus.data import projections as p
from focus.data.sql import SqlError
from tests.unit.test_fixture_projection_fastpath import SID, _scalar


def _records(table, nullable=False):
    fields = p._fields(table)
    base = {c.name: _scalar(c) for c in reversed(fields) if not nullable or not c.nullable}
    keys = p._key_fields(table)[1:]
    if not keys:
        return [base]
    rows = []
    # Vary only one key field at a time. Include trailing blanks, mixed case,
    # and a UTF-16 order that differs from Python's natural Unicode order.
    for col in keys:
        value = base[col.name]
        if isinstance(value, str):
            changes = ["a ", "a", "A"]
            if col.sql_type.startswith("n"):
                changes += ["Ā", "😀", "e\u0301", "é"]
        elif type(value) is int:
            changes = [11, 3, 2]
        elif isinstance(value, (date, datetime)):
            changes = [value + timedelta(days=n) for n in (3, 1, 2)]
        else:
            raise AssertionError(col)
        rows.extend(base | {col.name: new} for new in changes)
    return rows


def _reference(table, rows):
    """Hash using the independent SQL reader's canonical row encoding."""
    ordered = sorted((p._typed(table, row, SID) for row in rows), key=lambda r: p._key(table, r))
    return sha256(b"".join(p._wire(row.values()) for row in ordered)).hexdigest()


@pytest.mark.parametrize("nullable", [False, True])
def test_all_typed_and_fixture_columns_match_sql_wire(nullable):
    rows = {t: _records(t, nullable) for t in p._keys()}
    expected = {name: _reference(name, records) for name, records in rows.items()}
    source = {t: [MappingProxyType(r) for r in records] for t, records in rows.items()}
    manifest = p.projection_manifest(source)
    assert {d.table: d.sha256 for d in manifest.tables} == expected
    assert not manifest.deferred_tables
    assert manifest == p.projection_manifest(p.projection_fixture_rows(rows))
    assert manifest == p.projection_manifest({t: r[::-1] for t, r in rows.items()})
    for name, records in rows.items():
        with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
            p.projection_manifest({name: [records[0], *records]})


def test_no_intermediate_typed_mappings_or_byte_key_tuples(monkeypatch):
    rows = {t: _records(t) for t in p._keys()}
    expected = {name: _reference(name, records) for name, records in rows.items()}

    def unsupported(*args):
        pytest.fail("Manifest reentered the per-row mapping path")

    for fn in ("_key", "_typed", "_plain_row"):
        monkeypatch.setattr(p, fn, unsupported)
    assert {d.table: d.sha256 for d in p.projection_manifest(rows).tables} == expected


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"Allowed": False}, "COLUMN_NOT_ALLOWLISTED"),
        ({"SnapshotId": "SNP-" + "0" * 64}, "PROJECTION_READBACK_MISMATCH"),
        ({"IntervalSeq": True}, "INVALID_INTEGER"),
        ({"Team": "A" * 81}, "INVALID_LENGTH"),
        ({"MembersTotal": None}, "REQUIRED_VALUE_MISSING"),
        ({"MembersNamingTop": 3.0}, "INVALID_INTEGER"),
        ({"FromUtc": datetime(2026, 11, 1)}, "INVALID_INSTANT"),
    ],
)
def test_drift_and_scalar_checks_survive_compiled_layout(change, code):
    table = "focus.SnapshotOrgChartEntry"
    row = _records(table)[0]
    with pytest.raises(SqlError, match=code):
        p.projection_manifest({table: [row, row | change]})


def test_timestamp_alias_and_order_drift_are_both_rejected():
    table = "focus.SnapshotHoldingRevocation"
    row = _records(table)[0]
    # Both the same instant and inverted UTC order are invalid in the sorted wire.
    for instant in ("2026-11-01T05:30:00Z", "2026-11-01T05:29:59Z"):
        pair = (
            row | {"RevokedAtUtc": "2026-11-01T01:30:00-04:00"},
            row | {"RevokedAtUtc": instant},
        )
        for ordered in permutations(pair):
            with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
                p.projection_manifest({table: ordered})
