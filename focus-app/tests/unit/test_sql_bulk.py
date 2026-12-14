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


class ParameterCursor(Cursor):
    """Inspect the actual JSON stream after optional transfer compression."""

    def execute(self, sql, params=()):
        if not params:
            return super().execute(sql)
        import gzip

        assert sql.count("%s") == len(params)
        assert "O'Brien" not in sql and DATA["PlanId"] not in sql
        compressed = "DECOMPRESS(" in sql
        assert isinstance(params[-1], bytes if compressed else str)
        data = gzip.decompress(params[-1]) if compressed else params[-1].encode("ascii")
        records = strict_loads(data)
        self.batches.append((sql, params[:-1], data, records))
        self.answer = (self.reported if self.reported is not None else len(records),)


@pytest.mark.parametrize("compressed", [False, True])
@pytest.mark.parametrize("shared", [False, True])
def test_transfer_options_preserve_every_column_and_transaction(catalog, compressed, shared):
    cur = ParameterCursor()
    config = {"common_id": DATA["PlanId"] if shared else None, "compressed": compressed}
    source = [{**DATA, "JobId": "JOB-" + f"{ix:064x}"} for ix in range(7)]
    result = bulk_insert(cur, catalog, TARGET, iter(source), batch_rows=3, **config)
    assert (result.rows, result.batches) == (7, 3)
    assert result.json_bytes == sum(len(b[2]) for b in cur.batches)
    read = []
    for statement, prefix, data, records in cur.batches:
        assert prefix == ((DATA["PlanId"],) if shared else ())
        assert data.isascii()
        assert ("strict $[7]" if shared else "strict $[8]") in statement
        assert (b"PLN-" not in data) == shared
        assert ("DECOMPRESS(" in statement) == compressed
        read.extend([*prefix, *row] for row in records)
    assert read == [[*list(row.values())[:-1], "2026-03-01T00:01:02.123456"] for row in source]

    size = len(cur.batches[-1][2])
    split = bulk_insert(cur, catalog, TARGET, source[:2], max_json_bytes=size, **config)
    assert split.batches == 2
    with pytest.raises(SqlError, match="ROW_TOO_LARGE"):
        bulk_insert(cur, catalog, TARGET, source[:1], max_json_bytes=size - 1, **config)
    with pytest.raises(SqlError, match="TRANSACTION_REQUIRED"):
        bulk_insert(ParameterCursor(transaction=(0, 0)), catalog, TARGET, source, **config)
    with pytest.raises(SqlError, match="INSERT_COUNT_MISMATCH"):
        bulk_insert(ParameterCursor(reported=0), catalog, TARGET, source, **config)


@pytest.mark.parametrize("bad_id", [None, "", DATA["PlanId"].upper(), " " + DATA["PlanId"]])
def test_scope_binding_rejects_mismatched_rows(catalog, bad_id):
    cur = ParameterCursor()
    rows = [DATA, {**DATA, "PlanId": bad_id}]
    with pytest.raises(SqlError, match="BATCH_SCOPE_MISMATCH"):
        bulk_insert(cur, catalog, TARGET, rows, common_id=DATA["PlanId"])
    assert not cur.batches


def test_scope_binding_rejects_invalid_input(catalog):
    cur = ParameterCursor()
    for common_id in ("a" * 81, "é", "bad\x00", True):
        with pytest.raises(SqlError):
            bulk_insert(cur, catalog, TARGET, [DATA], common_id=common_id)
    for fields in (["PlanId"], ["JobId", "PlanId"]):
        with pytest.raises(SqlError, match="BATCH_SCOPE_INVALID"):
            bulk_insert(cur, catalog, TARGET, [], common_id=DATA["PlanId"], columns=fields)
    with pytest.raises(SqlError, match="BATCH_COMPRESSION_INVALID"):
        bulk_insert(cur, catalog, TARGET, [], compressed=1)
    assert not cur.batches


def test_shared_snapshot_id_with_numeric_column(catalog):
    cur = ParameterCursor()
    scope = "SNP-" + "4" * 64
    records = [{"SnapshotId": scope, "LineNumber": 1301 + n} for n in range(10)]
    result = bulk_insert(
        cur,
        catalog,
        "focus.SnapshotAircraft",
        records,
        columns=("SnapshotId", "LineNumber"),
        common_id=scope,
        compressed=True,
    )
    assert result.rows == 10
    statement, params, _, rows = cur.batches[0]
    assert "CONVERT(varchar(80),%s)" in statement and "strict $[0]" in statement
    assert params == (scope,)
    assert rows == [[1301 + n] for n in range(10)]


def test_gap_run_scope_preserves_all_rows_and_explicit_column_order(catalog):
    from focus.data.source_store import _GAP_FIELDS

    scope = "RUN-" + "d" * 64
    columns = ("SourceRunId", "GapSeq", *_GAP_FIELDS)
    values = ("WAIT", "JOB", "CONDITIONAL", "A 𐐀 B  ", None, None, 1725, "A-1")
    rows = [dict(zip(columns, (scope, n, *values), strict=True)) for n in range(1, 6)]
    target = "focus.ReadinessGap"
    cur = ParameterCursor()
    control = bulk_insert(ParameterCursor(), catalog, target, rows, columns=columns, batch_rows=2)
    trial = bulk_insert(cur, catalog, target, rows, columns=columns, common_id=scope, batch_rows=2)
    assert trial.rows == 5 and trial.batches == 3
    assert control.json_bytes - trial.json_bytes == (len(scope) + 3) * len(rows)
    assert all(args == (scope,) and scope.encode() not in raw for _, args, raw, _ in cur.batches)
    assert [row for *_, batch in cur.batches for row in batch] == [[n, *values] for n in range(1, 6)]
    for bad in (None, scope.upper(), " " + scope):
        with pytest.raises(SqlError, match="BATCH_SCOPE_MISMATCH"):
            bulk_insert(
                cur, catalog, target, [rows[0] | {"SourceRunId": bad}], columns=columns, common_id=scope
            )
    with pytest.raises(SqlError, match="BATCH_SCOPE_INVALID"):
        bulk_insert(
            cur,
            catalog,
            "focus.SourceDataset",
            [],
            columns=("SourceRunId", "DatasetName"),
            common_id=scope,
        )
