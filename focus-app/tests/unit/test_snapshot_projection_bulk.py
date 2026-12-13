"""Check the exact SQL-bound row bytes and independent readback on every snapshot layout."""

from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from threading import Thread

import pytest

from focus.codec import strict_loads
from focus.data import projections as p
from focus.data.sql import SqlError, bulk_insert, observe_bulk_inserts
from tests.unit.test_projection_manifest_speed import SID, _records


class _Capture:
    def __init__(self):
        self.commands = []

    def execute(self, sql, params=()):
        if not params:
            assert sql == "SELECT @@TRANCOUNT, XACT_STATE()"
            self.answer = (1, 1)
            return
        assert "OPENJSON(%s)" in sql and SID not in sql and params[0] == SID
        self.commands.append((sql, params))
        self.answer = (len(strict_loads(params[1])),)

    def fetchone(self):
        return self.answer


def _control(table, row):
    typed = p._typed(table, row, SID)
    for col in p._fields(table):
        if col.sql_type.startswith("datetime2(") and col.name.endswith("Local"):
            value = typed[col.name]
            if value is not None:
                typed[col.name] = datetime.fromisoformat(value).replace(tzinfo=UTC)
    return typed


def _db_wire(table, rows):
    # Represent SQL datetime2 as a naive clock (UTC instant or wall clock),
    # decimals as Decimal, and uniqueidentifier as text as returned by pymssql.
    fields = p._fields(table)
    for row in rows:
        bound = _control(table, row)
        for c in fields:
            value = bound[c.name]
            if value is not None:
                if c.sql_type.startswith("datetime2("):
                    bound[c.name] = value.astimezone(UTC).replace(tzinfo=None)
                elif c.sql_type.startswith("decimal("):
                    bound[c.name] = Decimal(value)
                elif c.sql_type == "uniqueidentifier":
                    bound[c.name] = str(value)
        yield tuple(bound.values())


@pytest.mark.parametrize("nullable", [False, True])
def test_old_and_new_bound_json_and_stored_hashes_match_for_all_layouts(nullable):
    rows = {name: _records(name, nullable) for name in p._keys()}
    wire_rows = p.projection_fixture_rows(rows)
    expected = p.projection_manifest(rows)
    reference = _Capture()
    for table, records in rows.items():
        bulk_insert(
            reference,
            p._catalog(),
            table,
            (_control(table, row) for row in records),
            batch_rows=10000,
            common_id=SID,
        )
    for source in (rows, wire_rows):
        actual = _Capture()
        with observe_bulk_inserts() as log:
            p.write_projections(actual, SID, source, expected)
        assert reference.commands == actual.commands
        assert [entry["table"] for entry in log] == list(p._keys())
        assert all(
            entry["rows"] == len(rows[entry["table"]]) and entry["batches"] == 1 for entry in log
        )
        assert all(entry["elapsed_ns"] > 0 and Decimal(entry["rows_per_second"]) > 0 for entry in log)
        assert p.projection_manifest(source) == expected
    for table, records in rows.items():
        stored = tuple(_db_wire(table, records))
        _, converters = p._layout(table)
        old = sha256()
        for row in stored:
            old.update(p._wire(c(v, True) for c, v in zip(converters, row, strict=True)))
        assert p._digest_sql_rows(stored, table) == (len(stored), old.hexdigest())
        for invalid in (stored[0][:-1], stored[0] + (None,), (None, *stored[0][1:])):
            with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
                p._digest_sql_rows([invalid], table)


def test_complete_text_and_integer_rows_avoid_duplicate_mapping_and_keep_validation():
    table = "focus.SnapshotEdge"
    row = p._typed(table, _records(table)[0], SID)
    assert next(p._bound_rows(table, [row], SID)) is row
    assert all(k in p._column_names(table) for k in row)
    for changed, code in (
        ({"SnapshotId": "SNP-" + "0" * 64}, "PROJECTION_READBACK_MISMATCH"),
        ({"Extra": None}, "COLUMN_NOT_ALLOWLISTED"),
        ({"FromNodeId": "☄"}, "UNVERIFIED_CODEPAGE"),
        ({"LineNumber": False}, "INVALID_INTEGER"),
        ({"IsHard": 1}, "INVALID_BIT"),
        ({"LagMinutes": None}, "REQUIRED_VALUE_MISSING"),
        ({"ToNodeId": "A" * 2000}, "INVALID_LENGTH"),
    ):
        cursor = _Capture()
        with pytest.raises(SqlError, match=code):
            bulk_insert(
                cursor, p._catalog(), table, p._bound_rows(table, [row | changed], SID), common_id=SID
            )
        assert not cursor.commands


def test_bulk_observer_context_does_not_leak_rows_across_workers():
    table = "focus.SnapshotPhase"
    row = p._typed(table, _records(table)[0], SID)

    def submit(n):
        return bulk_insert(_Capture(), p._catalog(), table, [row] * n, batch_rows=2, common_id=SID)

    with observe_bulk_inserts() as outer:
        first = submit(5)
        thread = Thread(target=submit, args=(3,))
        thread.start()
        thread.join()
        with observe_bulk_inserts() as inner:
            submit(0)
            with pytest.raises(SqlError):
                bulk_insert(_Capture(), p._catalog(), table, [{}])
        submit(1)
    submit(2)
    assert [v["rows"] for v in outer] == [5, 1]
    assert [v["rows_per_second"] for v in inner] == [None]
    assert first.json_bytes == outer[0]["json_bytes"]
    assert outer[0]["batches"] == first.batches == 3
    assert SID not in repr((outer, inner))
    assert set(outer[0]) == {"rows", "table", "batches", "json_bytes", "elapsed_ns", "rows_per_second"}
