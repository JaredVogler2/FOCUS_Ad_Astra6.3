"""Bulk projection integrity, transaction and size boundaries. No driver imports."""

from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.data.catalog import Column
from focus.data.sql import SqlCatalog, SqlError, _converter, bulk_insert

TARGET = "focus.PlanJobDisposition"
DATA = {
    "PlanId": "PLN-" + "f" * 64,
    "JobId": "JOB-" + "c" * 64,
    "LineNumber": 1301,
    "Soi": "Demo #3  ",
    "Team": None,
    "Disposition": "BLOCKED",
    "ReasonCode": "WAIT",
    "ReasonDetail": "O'Brien's 50% — 野",
    "ReleaseUtc": datetime(2026, 3, 1, 0, 1, 2, 123456, tzinfo=UTC),
}


@pytest.fixture(scope="module")
def catalog():
    return SqlCatalog(Path(__file__).resolve().parents[2])


class Cursor:
    def __init__(self, *, transaction=(1, 1), reported=None):
        self.transaction = transaction
        self.reported = reported
        self.batches = []

    def execute(self, sql, params=()):
        if not params:
            assert sql == "SELECT @@TRANCOUNT, XACT_STATE()"
            self.answer = self.transaction
            return
        assert sql.startswith("INSERT INTO [focus].[PlanJobDisposition]")
        assert "OPENJSON(%s)" in sql and sql.count("%s") == 1
        assert "O'Brien" not in sql and len(params) == 1
        assert "strict $[8]" in sql
        self.batches.append(params[0])
        self.answer = (self.reported if self.reported is not None else len(strict_loads(params[0])),)

    def fetchone(self):
        return self.answer


def test_json_batches_are_bounded_and_bound_to_the_declared_column_order(catalog):
    cur = Cursor()
    one = bulk_insert(cur, catalog, TARGET, [dict(reversed(DATA.items()))])
    assert one.rows == one.batches == 1
    assert one.json_bytes == len(cur.batches[0].encode())
    assert strict_loads(cur.batches[0]) == [[*list(DATA.values())[:-1], "2026-03-01T00:01:02.123456"]]
    many = bulk_insert(cur, catalog, TARGET, (DATA for _ in range(5)), batch_rows=2)
    assert (many.rows, many.batches) == (5, 3)
    split = bulk_insert(cur, catalog, TARGET, [DATA, DATA], max_json_bytes=one.json_bytes)
    assert split.batches == 2
    with pytest.raises(SqlError, match="ROW_TOO_LARGE"):
        bulk_insert(cur, catalog, TARGET, [DATA], max_json_bytes=one.json_bytes - 1)
    assert bulk_insert(cur, catalog, TARGET, []).batches == 0


@pytest.mark.parametrize(
    "row",
    [
        {**DATA, "Soi": "too long" * 10},
        {**DATA, "Soi": "野"},
        {**DATA, "Soi": "a\x00b"},
        {**DATA, "Team": "😀" * 41},
        {**DATA, "Team": "\ud800"},
        {**DATA, "JobId": None},
        {**DATA, "ReleaseUtc": datetime(2026, 1, 1)},
        {**DATA, "LineNumber": True},
        {**DATA, "LineNumber": 200.5},
        {**DATA, "Soi": "", "extra": "bad"},
        {k: v for k, v in DATA.items() if k != "Team"},
        {**{k: v for k, v in DATA.items() if k != "Team"}, "TEAM": None},
    ],
)
def test_no_truncation_implicit_rounding_or_malformed_row(catalog, row):
    cursor = Cursor()
    with pytest.raises(SqlError):
        bulk_insert(cursor, catalog, TARGET, [row])
    assert not cursor.batches


def test_no_autocommit_or_incorrect_write_counts(catalog):
    for tx in ((0, 0), (1, -1)):
        with pytest.raises(SqlError, match="TRANSACTION_REQUIRED"):
            bulk_insert(Cursor(transaction=tx), catalog, TARGET, [DATA])
    with pytest.raises(SqlError, match="INSERT_COUNT_MISMATCH"):
        bulk_insert(Cursor(reported=0), catalog, TARGET, [DATA])
    for limits in ({"batch_rows": 0}, {"batch_rows": 10001}, {"max_json_bytes": 0}):
        with pytest.raises(SqlError):
            bulk_insert(Cursor(), catalog, TARGET, [DATA], **limits)


def test_conversion_of_dates_bytes_and_exact_projections():
    def convert(kind, value):
        return _converter(Column("Value", kind, False))(value)

    assert convert("varbinary(max)", b"\x00\xff") == "00ff"
    assert convert("decimal(19,2)", Decimal("58282.43")) == "58282.43"
    assert convert("date", date(2026, 3, 8)) == "2026-03-08"
    assert convert("bit", False) is False
    assert convert("nvarchar(4)", "😀😀") == "😀😀"
    for kind, v in (
        ("binary(32)", b"one"),
        ("decimal(19,2)", "1.001"),
        ("decimal(19,2)", 0.1),
        ("decimal(4,1)", "1000"),
        ("decimal(5,3)", "3e3"),
        ("char(3)", "ab"),
        ("datetime2(0)", DATA["ReleaseUtc"]),
        ("tinyint", 256),
        ("bit", 1),
    ):
        with pytest.raises(SqlError):
            convert(kind, v)
