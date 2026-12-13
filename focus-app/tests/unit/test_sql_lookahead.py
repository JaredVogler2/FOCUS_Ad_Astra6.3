"""Exercise bounded snapshot parameter preparation without a SQL connection."""

import gzip
from dataclasses import replace
from threading import Event, current_thread
from unittest.mock import Mock

import pytest

from focus.data import projections as p
from focus.data import sql
from tests.unit.test_dense_sql_binding import Capture, _raw, _submit
from tests.unit.test_fixture_projection_fastpath import SID
from tests.unit.test_scalar_manifest import TABLE, _edge


def _insert(cursor, records, **kwargs):
    source = replace(_raw([]), records=records)
    return sql.bulk_insert(cursor, p._catalog(), TABLE, source, common_id=SID, **kwargs)


@pytest.mark.parametrize("lookahead", [False, True])
@pytest.mark.parametrize("adaptive", [False, True])
def test_exact_json_scope_and_boundaries(lookahead, adaptive):
    rows = [_edge(i) | {"FromJobId": None, "Basis": "O'Brien  "} for i in range(9)]
    one = _submit(TABLE, rows[:1])[0].json_bytes
    for limit in (one, 2 * one - 1, 8 * one):
        bounds = {"max_json_bytes": limit, "batch_rows": 4}
        reference, plain = _submit(TABLE, rows, **bounds)
        with sql.snapshot_insert_trial(lookahead=lookahead, adaptive_gzip=adaptive):
            result, trial = _submit(TABLE, _raw(rows), **bounds)
        assert result == reference
        for (command, args), (control, expected) in zip(trial, plain, strict=True):
            assert args[0] == expected[0] == SID
            if type(args[1]) is bytes:
                assert adaptive
                assert "DECOMPRESS(" in command
                assert gzip.decompress(args[1]) == expected[1].encode("ascii")
            else:
                assert (command, args) == (control, expected)
    if adaptive:
        assert [type(params[1]) for _, params in trial] == [bytes, bytes, str]
    with sql.snapshot_insert_trial(lookahead=lookahead, adaptive_gzip=adaptive):
        assert _submit(TABLE, _raw([])) == (sql.BulkResult(0, 0, 0), [])
        with pytest.raises(sql.SqlError, match="ROW_TOO_LARGE"):
            _submit(TABLE, _raw(rows), max_json_bytes=one - 1)


def test_adaptive_gzip_requires_strict_savings_including_sql_and_quoting():
    text = """[["O'Brien","O'Brien"]]""" * 9
    packed = gzip.compress(text.encode("ascii"), compresslevel=1, mtime=0)
    equal = 3 + len(text) + text.count("'") - (2 + 2 * len(packed))
    assert sql._adaptive_payload(text, equal) == text
    assert sql._adaptive_payload(text, equal - 1) == packed


def test_only_one_batch_ahead_and_all_sql_and_reporting_on_owner(monkeypatch):
    owner = current_thread()
    started = Event()
    producers = []
    consumers = []
    reports = []
    source = _raw([_edge(i) for i in range(12)])

    def produce():
        for row in source.records:
            producers.append(current_thread())
            # The fifth row marks the boundary after the second two-row batch.
            if len(producers) == 5:
                started.set()
            yield row

    class Cursor(Capture):
        def execute(self, stmt, params=()):
            consumers.append(current_thread())
            if params and not self.calls:
                assert started.wait(5)
                assert len(producers) == 5
            super().execute(stmt, params)

        def fetchone(self):
            consumers.append(current_thread())
            return super().fetchone()

    def observe(*values):
        consumers.append(current_thread())
        reports.append(values)

    monkeypatch.setattr(sql.snapshot_progress, "table_observer", lambda _: observe)
    cursor = Cursor()
    with sql.snapshot_insert_trial(lookahead=True), sql.observe_bulk_inserts() as log:
        result = _insert(cursor, produce(), batch_rows=2)
    assert set(consumers) == {owner}
    assert len(set(producers)) == 1 and producers[0] is not owner and not producers[0].is_alive()
    assert [(row[0], row[1]) for row in reports] == [(i * 2, i) for i in range(1, 7)]
    assert log[0]["json_bytes"] == result.json_bytes == reports[-1][2]
    assert log[0]["rows"] == result.rows == len(producers) == 12


@pytest.mark.parametrize("case", ["scope", "type", "count"])
def test_late_source_error_aborts_and_never_reports_success(case):
    source = _raw([_edge(i) for i in range(4)])
    cursor = Capture()
    workers = set()

    def produce():
        workers.add(current_thread())
        yield from source.records
        if case == "count":
            raise sql.SqlError("PROJECTION_KEY_MISMATCH")
        change = {"SnapshotId": SID + " "} if case == "scope" else {"LagMinutes": True}
        yield _raw([_edge(4) | change]).records[0]

    expected = {
        "scope": "BATCH_SCOPE_MISMATCH",
        "type": "INVALID_INTEGER",
        "count": "PROJECTION_KEY_MISMATCH",
    }
    with (
        sql.snapshot_insert_trial(lookahead=True, adaptive_gzip=True),
        sql.observe_bulk_inserts() as log,
        pytest.raises(sql.SqlError, match=expected[case]),
    ):
        _insert(cursor, produce(), batch_rows=2)
    assert len(cursor.calls) == 1 and not log
    assert workers and not any(thread.is_alive() for thread in workers)


@pytest.mark.parametrize(
    "failure,code",
    [
        ("transaction", "TRANSACTION_REQUIRED"),
        ("count", "INSERT_COUNT_MISMATCH"),
        ("driver", "SQL_UNAVAILABLE"),
        ("interrupt", None),
    ],
)
def test_owner_failure_joins_producer_and_never_retries(failure, code):
    seen = []
    row = _raw([_edge(0)]).records[0]

    def produce():
        for _ in range(30):
            seen.append(current_thread())
            yield row

    class Cursor(Capture):
        def execute(self, statement, args=()):
            super().execute(statement, args)
            if not args:
                if failure == "transaction":
                    self.result = (1, -1)
            elif failure == "driver":
                raise RuntimeError("failed")
            elif failure == "interrupt":
                raise KeyboardInterrupt
            else:
                self.result = (0,)

    cursor = Cursor()
    with (
        sql.snapshot_insert_trial(lookahead=True, adaptive_gzip=True),
        sql.observe_bulk_inserts() as log,
        pytest.raises(sql.SqlError if code else KeyboardInterrupt, match=code),
    ):
        _insert(cursor, produce(), batch_rows=2)
    assert len(cursor.calls) == (0 if failure == "transaction" else 1)
    assert not log and 3 <= len(seen) <= 5 and not any(thread.is_alive() for thread in seen)


def test_opt_in_does_not_leak_or_change_other_sql_calls(monkeypatch):
    rows = [_edge(i) for i in range(8)]
    normal = _submit(TABLE, rows)
    compressed = _submit(TABLE, rows, compressed=True)
    pool = Mock(side_effect=AssertionError("unexpected producer"))
    monkeypatch.setattr(sql, "ThreadPoolExecutor", pool)
    with sql.snapshot_insert_trial(lookahead=True, adaptive_gzip=True):
        assert _submit(TABLE, rows) == normal
        assert _submit(TABLE, _raw(rows), compressed=True) == compressed
        with sql.snapshot_insert_trial():
            assert _submit(TABLE, _raw(rows)) == normal
        with sql.snapshot_insert_trial(adaptive_gzip=True):
            assert _submit(TABLE, _raw(rows)) == compressed
    assert _submit(TABLE, _raw(rows)) == normal
    pool.assert_not_called()
    for flags in ({"lookahead": 1}, {"adaptive_gzip": "yes"}):
        with (
            pytest.raises(ValueError, match="INVALID_SNAPSHOT_INSERT_TRIAL"),
            sql.snapshot_insert_trial(**flags),
        ):
            pytest.fail("accepted invalid flags")
