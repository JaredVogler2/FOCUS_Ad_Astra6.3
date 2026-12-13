"""Fixture acceleration must preserve the exact SQL wire and revision bytes."""

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import fixture_store, projections
from focus.data.sql import SqlError

SID = "SNP-" + "a" * 64
SCOPE = "artifact:" + SID


def _scalar(column):
    name, kind = column.name, column.sql_type.partition("(")[0]
    if name == "SnapshotId":
        return SID
    if kind in {"varchar", "nvarchar", "char", "nchar"}:
        width = column.sql_type.partition("(")[2][:-1]
        if kind in {"char", "nchar"}:
            return "x" * int(width)
        if kind == "nvarchar" and width in {"max", "1000"}:
            return 'München 航空 "\n\t\\  '
        return "x"
    if kind in {"int", "tinyint", "bigint", "smallint"}:
        return 1
    if kind == "bit":
        return False
    if kind == "decimal":
        return Decimal("-0.1")
    if kind == "date":
        return date(2026, 11, 1)
    if kind == "datetime2":
        zone = None if name.endswith("Local") else timezone(timedelta(hours=-4))
        return datetime(2026, 11, 1, 1, 30, tzinfo=zone)
    if kind == "uniqueidentifier":
        return UUID(int=103)
    raise AssertionError(column.sql_type)


@pytest.mark.parametrize("nullable", [False, True])
def test_canonical_rows_and_manifest_equal_sql_wire_for_every_column(nullable):
    # Isolate serialization, not the FK relationships of a whole snapshot.
    rows, expected, digests = {}, {}, {}
    for table in projections._keys():
        fields = projections._fields(table)
        row = {c.name: _scalar(c) for c in reversed(fields) if not nullable or not c.nullable}
        rows[table] = [row]
        names, convert = projections._layout(table)
        wire = projections._wire(c(row.get(k)) for k, c in zip(names, convert, strict=True))
        expected[table] = [dict(zip(names, strict_loads(wire), strict=True))]
        digests[table] = sha256(wire).hexdigest()

    originals = {name: records[0].copy() for name, records in rows.items()}
    fixture = projections.projection_fixture_rows(rows)
    assert canonical_bytes(fixture) == canonical_bytes(expected)
    assert all(tuple(fixture[k][0]) == tuple(expected[k][0]) for k in rows)
    manifest = projections.projection_manifest(rows)
    assert {d.table: d.sha256 for d in manifest.tables} == digests
    assert projections.projection_manifest(fixture) == manifest
    for name, records in fixture.items():
        records[0].clear()
        assert rows[name] == [originals[name]]
    assert projections.projection_fixture_rows(rows) == expected


def test_dates_stay_typed_through_duplicate_check():
    table = "focus.SnapshotHoldingRevocation"
    row = {
        "SnapshotId": SID,
        "PersonId": "A",
        "CertId": "B",
        "RevokedAtUtc": "2026-11-01T01:30:00-04:00",
    }
    duplicate = row | {"RevokedAtUtc": "2026-11-01T05:30:00Z"}
    with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
        projections.projection_manifest({table: [row, duplicate]})
    stored = projections.projection_fixture_rows({table: [row]})
    assert stored[table][0]["RevokedAtUtc"] == "2026-11-01T05:30:00Z"
    assert projections.projection_manifest(stored) == projections.projection_manifest({table: [row]})


@pytest.mark.parametrize(
    "change",
    [
        {"Unregistered": None},
        {"NoteSeq": True},
        {"Occurrences": 1.0},
        {"Code": "x" * 49},
        {"DatasetName": None},
        {"Detail": "\ud800"},
    ],
)
def test_invalid_input_never_becomes_a_fixture_value(change):
    table = "focus.SnapshotWorkforceNote"
    row = {c.name: _scalar(c) for c in projections._fields(table)} | change
    for fn in (projections.projection_manifest, projections.projection_fixture_rows):
        with pytest.raises(SqlError):
            fn({table: [row]})


def test_first_insert_requires_nonempty_valid_state_and_uses_one_encoding(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    calls = []

    def count(value):
        calls.append(value)
        return canonical_bytes(value)

    monkeypatch.setattr(fixture_store, "encode_plain", count)
    with store.transaction(SCOPE) as state:
        state.update(transient=1)
        state.clear()
    assert calls == [] and store.revision_id(SCOPE) is None
    with pytest.raises(SqlError, match="FIXTURE_INVALID_DATA"), store.transaction(SCOPE) as state:
        state["bad"] = [Decimal(5)]
    assert calls == [] and store.revision_id(SCOPE) is None
    with store.transaction(SCOPE) as state:
        state["values"] = [True, 0, None, 2**63, "A\nB  ", "\U0001f6eb"]
    assert len(calls) == 1 and calls[0]["schema"] == "FixtureRevision"
    folder = store._folder(SCOPE)
    head = strict_loads((folder / "HEAD").read_bytes())
    digest = sha256(canonical_bytes(calls[0])).hexdigest()
    raw = (folder / (head["display"]["projection"]["sha"] + ".display")).read_bytes()
    index = strict_loads(raw)
    assert index["revision"] == digest and index["slot"] == SCOPE
    assert index["headers"]["Snapshot"]["SnapshotId"] == SID
    assert "values" not in index
    display = {"projection": {"sha": sha256(raw).hexdigest(), "bytes": len(raw)}}
    assert head == {
        "version": 1,
        "sha": digest,
        "display": display,
        "display_sha": sha256(canonical_bytes([SCOPE, 1, digest, display])).hexdigest(),
    }
    with store.transaction(SCOPE) as state:
        state["values"][0] = 1
    assert store.revision_id(SCOPE)[0] == 2
    assert type(store.get(SCOPE)["values"][0]) is int


@pytest.mark.parametrize("suffix", [b" ", b"\n", b"\r\n"])
def test_rehashed_noncanonical_revision_is_rejected(tmp_path, suffix):
    store = fixture_store.FixtureStore(tmp_path)
    with store.transaction(SCOPE) as state:
        state["clock"] = datetime(2026, 11, 1, tzinfo=UTC).isoformat()
    folder = store._folder(SCOPE)
    head = strict_loads((folder / "HEAD").read_bytes())
    changed = (folder / (head["sha"] + ".json")).read_bytes() + suffix
    digest = sha256(changed).hexdigest()
    (folder / (digest + ".json")).write_bytes(changed)
    (folder / "HEAD").write_bytes(canonical_bytes(head | {"sha": digest}))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store.get(SCOPE)
