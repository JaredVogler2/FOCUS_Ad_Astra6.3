"""The dense SQL route must retain every source, field, scope and byte check."""

import gzip
import json
from dataclasses import replace
from functools import partial
from unittest.mock import Mock

import pytest

from focus.data import projections as p
from focus.data import sql
from tests.unit import test_dense_projection_stream as dense_fixture
from tests.unit.test_fixture_projection_fastpath import SID
from tests.unit.test_scalar_manifest import TABLE, _edge
from tests.unit.test_work_projection import JOB

cut = dense_fixture.cut


class Capture:
    def __init__(self):
        self.calls = []

    def execute(self, statement, args=()):
        if not args:
            assert statement == "SELECT @@TRANCOUNT, XACT_STATE()"
            self.result = (1, 1)
            return
        self.calls.append((statement, args))
        text = gzip.decompress(args[1]) if type(args[1]) is bytes else args[1]
        self.result = (len(json.loads(text)),)

    def fetchone(self):
        return self.result


def _submit(table, rows, sid=SID, **kwargs):
    capture = Capture()
    result = sql.bulk_insert(capture, p._catalog(), table, rows, common_id=sid, **kwargs)
    return result, capture.calls


def _raw(rows):
    fields = p._fields(TABLE)
    return sql._ScalarRows(TABLE, fields, [tuple(row[c.name] for c in fields) for row in rows])


@pytest.mark.parametrize("compressed", [False, True])
def test_dense_sql_uses_complete_ddl_and_same_payloads(cut, compressed):
    tables = p.projection_rows(cut)
    for table in dense_fixture.STREAMED:
        records = tables[table]
        direct = p._insert_rows(table, records, cut.id)
        assert isinstance(direct, sql._ScalarRows) == (table != JOB)
        kwargs = {"batch_rows": 2, "compressed": compressed}
        expected = _submit(table, p._bound_rows(table, records, cut.id), cut.id, **kwargs)
        assert _submit(table, direct, cut.id, **kwargs) == expected


@pytest.mark.parametrize("compressed", [True, False])
def test_nullable_unicode_json_and_exact_limits(compressed):
    rows = [_edge(n) | {"FromJobId": None, "Basis": 'a"],[" '} for n in range(7)]
    one, _ = _submit(TABLE, rows[:1])
    for byte_cap in (one.json_bytes, 2 * one.json_bytes - 1, 4 * one.json_bytes):
        kwargs = {"max_json_bytes": byte_cap, "batch_rows": 3, "compressed": compressed}
        assert _submit(TABLE, _raw(rows), **kwargs) == _submit(TABLE, rows, **kwargs)
    with pytest.raises(sql.SqlError, match="ROW_TOO_LARGE"):
        _submit(TABLE, _raw(rows), max_json_bytes=one.json_bytes - 1, compressed=compressed)


@pytest.mark.parametrize(
    "changed,code",
    [
        ({"SnapshotId": "SNP-" + "0" * 64}, "BATCH_SCOPE_MISMATCH"),
        ({"LineNumber": True}, "INVALID_INTEGER"),
        ({"LagMinutes": 1.0}, "INVALID_INTEGER"),
        ({"LagMinutes": 2**31}, "INVALID_INTEGER"),
        ({"IsHard": 0}, "INVALID_BIT"),
        ({"EdgeType": "z" * 17}, "INVALID_LENGTH"),
        ({"Basis": "é"}, "UNVERIFIED_CODEPAGE"),
        ({"Basis": None}, "REQUIRED_VALUE_MISSING"),
        ({"EvidenceRefsJson": "\0"}, "INVALID_TEXT"),
    ],
)
def test_malformed_repeated_record_stops_binding_before_execute(changed, code):
    cursor = Mock()
    source = _raw([_edge(1), _edge(2) | changed])
    with pytest.raises(sql.SqlError, match=code):
        sql.bulk_insert(cursor, p._catalog(), TABLE, source, common_id=SID)
    cursor.execute.assert_not_called()


def test_private_tuple_layout_requires_matching_target_fields_width_and_scope():
    source = _raw([_edge(1)])
    row = source.records[0]
    failures = (
        replace(source, target="focus.SnapshotPhase"),
        replace(source, fields=source.fields[::-1]),
        replace(source, records=[row[:-1]]),
        replace(source, records=[list(row)]),
        [row],  # no general acceptance of arbitrary positional input
    )
    for rows in failures:
        with pytest.raises(sql.SqlError, match="ROW_SHAPE_MISMATCH"):
            _submit(TABLE, rows)
    with pytest.raises(sql.SqlError, match="ROW_SHAPE_MISMATCH"):
        _submit(TABLE, source, sid=None)
    with pytest.raises(sql.SqlError, match="ROW_SHAPE_MISMATCH"):
        _submit(TABLE, source, columns=p._layout(TABLE)[0])
    with pytest.raises(sql.SqlError, match="ROW_SHAPE_MISMATCH"):
        _submit(JOB, sql._ScalarRows(JOB, p._fields(JOB), []))


@pytest.mark.parametrize("same_width", [True, False])
def test_dense_binding_fails_on_second_pass_column_or_count_drift(cut, same_width):
    source = p.projection_rows(cut)[TABLE]
    assert len(source) > 0
    _, keys, provider, columns = source.read.args

    def damaged(snapshot):
        for suffix, record in provider.records(snapshot):
            if same_width:
                del record["FromJobId"]
            yield suffix, record | {"Unknown": 1}

    bad = replace(provider, records=damaged)
    reader = partial(p._complete_rows, cut, keys, bad, columns)
    for records, code in (
        (replace(source, read=reader), "PROJECTION_COLUMN_MISMATCH"),
        (replace(source, size=len(source) + 1), "PROJECTION_KEY_MISMATCH"),
    ):
        with pytest.raises(sql.SqlError, match=code):
            _submit(TABLE, p._insert_rows(TABLE, records, cut.id), cut.id)


def test_changed_catalog_layout_uses_mapping_by_name(cut):
    source = p.projection_rows(cut)[TABLE]
    catalog = Mock()
    catalog.bulk_columns.return_value = p._fields(TABLE)[::-1]
    candidate = p._insert_rows(TABLE, source, cut.id, catalog)
    assert not isinstance(candidate, sql._ScalarRows)
    assert list(candidate) == list(source)


@pytest.mark.parametrize(
    "answers,expected",
    [
        ([(0, 0)], "TRANSACTION_REQUIRED"),
        ([(1, 1), (0,)], "INSERT_COUNT_MISMATCH"),
    ],
)
def test_direct_insert_retains_transaction_and_response_checks(answers, expected):
    cursor = Mock()
    cursor.fetchone.side_effect = answers
    with pytest.raises(sql.SqlError, match=expected):
        sql.bulk_insert(cursor, p._catalog(), TABLE, _raw([_edge(1)]), common_id=SID)
    assert cursor.execute.call_count == len(answers)


def test_direct_write_detects_value_drift_after_manifest_check(cut):
    source = p.projection_rows(cut)[TABLE]
    manifest = p.projection_manifest({TABLE: source})
    lag = p._layout(TABLE)[0].index("LagMinutes")

    def drift(*, ordered, sql_scope=None):
        for row in source.read(ordered=ordered, sql_scope=sql_scope):
            if sql_scope is not None:
                row = row[:lag] + (False,) + row[lag + 1 :]
            yield row

    cursor = Mock()
    with pytest.raises(sql.SqlError, match="INVALID_INTEGER"):
        p.write_projections(cursor, cut.id, {TABLE: replace(source, read=drift)}, manifest)
    cursor.execute.assert_not_called()
