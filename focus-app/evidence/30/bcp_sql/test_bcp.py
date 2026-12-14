"""Check bounds, scope, null semantics and the synthetic SQL evidence."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import mean
from unittest.mock import Mock, call

import pytest

from focus.codec import require_hashes, strict_loads
from focus.data import projections as p
from focus.data import sql
from tests.unit.test_fixture_projection_fastpath import SID, _scalar
from tests.unit.test_scalar_manifest import TABLE, _edge

study = import_module("evidence.30.bcp_sql.compare")
HERE = Path(__file__).resolve().parent


def source(layout, rows):
    if layout.name not in p._STREAM_TABLES:
        return rows
    return sql._ScalarRows(
        layout.name,
        layout.fields,
        (tuple(row[f.name] for f in layout.fields) for row in rows),
    )


@pytest.mark.parametrize("table", study._TABLES)
def test_exact_bounded_binding(table):
    layout = study._Layout(p._catalog(), table)
    row = {c.name: _scalar(c) for c in layout.fields}
    sparse = {c.name: None if c.nullable else row[c.name] for c in layout.fields}
    items = [row, sparse, row]
    batches = list(study.batches(layout, source(layout, items), SID, count=2))
    assert [len(values) for values, _ in batches] == [2, 1]
    _, limit = batches[-1]
    with pytest.raises(ValueError, match="ROW_TOO_LARGE"):
        list(study.batches(layout, source(layout, items), SID, limit=limit - 1))
    for values, raw in zip([v for b, _ in batches for v in b], items, strict=True):
        for c, value in zip(layout.fields[1:], values, strict=True):
            data = raw[c.name]
            if data is None:
                assert value is None
            elif type(data) is str:
                assert value == data + "#"
            else:
                assert value == sql._converter(c)(data)


@pytest.mark.parametrize("value", [None, "", "#", "trailing  ", "a#", " # "])
def test_nullable_text_and_scope(value):
    layout = study._Layout(p._catalog(), TABLE)
    row = _edge(1) | {"FromJobId": value}
    (([bound], _),) = study.batches(layout, source(layout, [row]), SID)
    indexed = dict(zip([f.name for f in layout.fields[1:]], bound, strict=True))
    assert indexed["FromJobId"] == (None if value is None else value + "#")
    assert indexed["EvidenceRefsJson"] == row["EvidenceRefsJson"] + "#"
    wrong = row | {"SnapshotId": "SNP-" + "b" * 64}
    with pytest.raises(sql.SqlError, match="BATCH_SCOPE_MISMATCH"):
        list(study.batches(layout, source(layout, [row, wrong]), SID))


@pytest.mark.parametrize(
    "key,value,code",
    [
        ("LagMinutes", True, "INVALID_INTEGER"),
        ("IsHard", 1, "INVALID_BIT"),
        ("EdgeType", "abc\0", "INVALID_TEXT"),
        ("EdgeType", "é", "UNVERIFIED_CODEPAGE"),
        ("FromJobId", "a" * 81, "INVALID_LENGTH"),
        ("FromNodeId", None, "REQUIRED_VALUE_MISSING"),
    ],
)
def test_no_placeholder_or_cast_can_relax_original_schema(key, value, code):
    layout = study._Layout(p._catalog(), TABLE)
    with pytest.raises(sql.SqlError, match=code):
        list(study.batches(layout, source(layout, [_edge(1), _edge(2) | {key: value}]), SID))


def test_driver_limited_to_private_heaps_and_resets_session_state():
    cur = Mock()
    rows = [(1, "a#")]
    for target in ("focus.SnapshotEdge", "focus.SourceHead", "#other"):
        with pytest.raises(ValueError):
            study.send(cur, target, rows)
    assert cur.mock_calls == []
    study.send(cur, study.HEAP, rows)
    assert cur.mock_calls == [
        call.execute("SET NOCOUNT OFF"),
        call.connection.bulk_copy("#FocusSet", rows, batch_size=10000),
        call.execute("SET NOCOUNT ON"),
    ]
    cur.connection.bulk_copy.side_effect = RuntimeError("connection interrupted")
    with pytest.raises(RuntimeError, match="connection interrupted"):
        study.send(cur, study.HEAP, rows)


guard = import_module("evidence.30.bcp_sql.guarded")


@pytest.mark.parametrize("text", ["", "a ", "ab\n", "ab\t", " ", "a\u2003"])
def test_unsafe_text_requests_clean_rollback_after_valid_prior_batch(text):
    layout = study._Layout(p._catalog(), TABLE)
    records = [_edge(1), _edge(2) | {"EvidenceRefsJson": text}]
    batches = guard.batches(layout, source(layout, records), SID, count=1)
    (first,), _ = next(batches)
    assert first[-1] == records[0]["EvidenceRefsJson"]
    with pytest.raises(guard.UseArray):
        next(batches)


def test_guarded_retry_starts_from_original_records_and_fails_closed(monkeypatch):
    cur, catalog, entry, records, owner = Mock(), p._catalog(), Mock(), [_edge(1)], (31, 1, 1)
    worker = Mock(side_effect=[guard.UseArray, {"mode": "array"}])
    monkeypatch.setattr(guard, "SAMPLE", worker)
    monkeypatch.setattr(study.base, "transaction", lambda cursor: owner)
    args = (cur, catalog, entry, records, SID)
    assert guard.sample(*args, "bcp", owner) == {"mode": "array", "fallback": True}
    assert worker.call_args_list == [call(*args, "bcp", owner), call(*args, "array", owner)]
    cur.execute.assert_called_once_with("ROLLBACK TRANSACTION BcpTrial")
    worker.reset_mock()
    worker.side_effect = sql.SqlError("SQL_UNAVAILABLE")
    with pytest.raises(sql.SqlError, match="SQL_UNAVAILABLE"):
        guard.sample(*args, "bcp", owner)
    worker.assert_called_once_with(*args, "bcp", owner)
    worker.reset_mock()
    worker.side_effect = guard.UseArray
    monkeypatch.setattr(study.base, "transaction", lambda cursor: (32, 1, 1))
    with pytest.raises(ValueError):
        guard.sample(*args, "bcp", owner)
    worker.assert_called_once_with(*args, "bcp", owner)


def verify_archive(filename):
    doc = strict_loads((HERE / filename).read_bytes())
    assert doc["study_sha256"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    if filename == "guarded.json":
        assert doc["guard_sha256"] == sha256((HERE / "guarded.py").read_bytes()).hexdigest()
    assert doc["synthetic"] is True and doc["seed"] == 2601027
    assert doc["hardware"]["packages"]["pymssql"] == "2.4.7"
    assert doc["probe"] == {
        "cases": 6,
        "raw_empty_preserved": False,
        "raw_space_preserved": False,
        "protected_all": True,
    }
    assert doc["fleet"]["aircraft"] == 1
    assert [doc["fleet"][k] for k in ("all_jobs", "phases", "edges")] == [4688, 10248, 22004]
    committed = {r["table"]: r for r in doc["committed_tables"]}
    assert doc["tables"].keys() == committed.keys() == study._TABLES.keys()
    assert len(doc["committed_tables"]) == 3 and doc["committed_binary"]["rows"] == 109688
    for table, series in doc["tables"].items():
        assert len(series) == 4
        assert len({row["sha256"] for row in series}) == 1
        require_hashes(series[0]["sha256"])
        for mode, row in zip(study.MODES, series, strict=True):
            assert row["mode"] == ("array" if row.get("fallback") else mode)
            assert not row.get("fallback") or mode == "bcp"
            assert row["rows"] == committed[table]["rows"] == study._TABLES[table]
            assert row["after_rollback"] == 0 and type(row["after_rollback"]) is int
            assert 0 < row["driver_ns"] + row.get("flush_ns", 0) <= row["wall_ns"]
            assert ("flush_ns" in row) == (row["mode"] == "bcp")
            assert min(row[k] for k in ("cpu_ns", "verify_ns", "rollback_ns")) > 0
            assert row["batch_ends"] == series[0]["batch_ends"]
            prev_count, prev_size = 0, 0
            for count, size in row["batch_ends"]:
                assert 0 < count - prev_count <= 10000 and 0 < size - prev_size <= 4 << 20
                prev_count, prev_size = count, size
            assert prev_count == row["rows"] and prev_size == committed[table]["json_bytes"]
    totals = list(zip(*doc["tables"].values(), strict=True))
    assert all(sum(len(r["batch_ends"]) for r in trial) == 9 for trial in totals)
    assert all(sum(r["batch_ends"][-1][1] for r in trial) == 28131226 for trial in totals)
    return doc["tables"], [sum(s["wall_ns"] for s in trial) for trial in totals]


def test_padded_readback_and_elapsed():
    _, times = verify_archive("receipt.json")
    first, second, third, last = times
    assert mean((first, last)) == 5771380797
    assert mean((second, third)) == 6819374406


@pytest.mark.parametrize(
    "fault", ["none", "bcp_count", "copy_count", "options", "transaction", "residual"]
)
def test_bcp_fails_on_loss_of_rows_session_or_cleanup(monkeypatch, fault):
    """The driver returns no count. SQL must acknowledge every row before rollback."""
    from types import SimpleNamespace

    table = "focus.SnapshotJob"
    owner = (31, 1, 1), 50
    entry = SimpleNamespace(table=table, rows=1)
    captured = []

    class Cursor:
        connection = Mock()
        rolled_back = False

        def execute(self, text, args=()):
            captured.append(text)
            if text.startswith("SELECT COUNT_BIG(*) FROM"):
                assert args == (SID,)
                self.result = [(int(self.rolled_back and fault == "residual"),)]
            elif text.startswith("SELECT COUNT_BIG(*),"):
                self.result = [
                    (int(fault != "bcp_count"), *owner[0], owner[1], 0 if fault == "options" else 512)
                ]
            elif text.startswith("INSERT INTO"):
                assert args == (SID,)
                self.result = [(int(fault != "copy_count"), *owner[0], owner[1])]
            elif text == "ROLLBACK TRANSACTION BcpTrial":
                self.rolled_back = True
            else:
                assert text.startswith(
                    ("CREATE TABLE ", "SAVE TRANSACTION ", "SET NOCOUNT ", "DROP TABLE ")
                )

        def fetchall(self):
            return self.result

        def nextset(self):
            return False

    monkeypatch.setitem(study._TABLES, table, 1)
    monkeypatch.setattr(study, "_readback", lambda *args: (1, "a" * 64))
    monkeypatch.setattr(study, "batches", lambda *args: [([()], 19)])
    monkeypatch.setattr(
        study.base,
        "transaction",
        lambda c: (owner[0], 51) if c.rolled_back and fault == "transaction" else owner,
    )
    args = (Cursor(), p._catalog(), entry, [], SID, "bcp", owner)
    if fault != "none":
        with pytest.raises(ValueError):
            study.sample(*args)
        return
    row = study.sample(*args)
    assert row["rows"] == 1 and row["after_rollback"] == 0
    assert any(s.startswith("DROP TABLE") for s in captured)
    assert captured[-2] == "ROLLBACK TRANSACTION BcpTrial"


@pytest.mark.parametrize("text", [None, "Δ#", "😀", "   x", '["z "]'])
def test_guard_passes_safe_text_without_rewriting(text):
    layout = study._Layout(p._catalog(), TABLE)
    row = _edge(1) | {"EvidenceRefsJson": text or "[]"}
    if text is None:
        row["FromJobId"] = None
    (([bound], _),) = guard.batches(layout, source(layout, [row]), SID)
    indexed = dict(zip([f.name for f in layout.fields[1:]], bound, strict=True))
    assert indexed == {k: v for k, v in row.items() if k != "SnapshotId"}
    for c in layout.fields[1:]:
        definition, expression, _ = guard.field(c)
        assert definition == f"{c.quoted} {c.sql_type}" and expression == c.quoted


def test_guard_does_not_translate_invalid_data_into_retry():
    layout = study._Layout(p._catalog(), TABLE)
    row = _edge(1) | {"FromJobId": None, "ToNodeId": None}
    with pytest.raises(sql.SqlError, match="REQUIRED_VALUE_MISSING"):
        list(guard.batches(layout, source(layout, [row]), SID))


def test_guarded_readback_elapsed_and_no_fallback_in_comparison():
    tables, times = verify_archive("guarded.json")
    assert all(row["fallback"] is False for series in tables.values() for row in series)
    first, second, third, last = times
    assert mean((first, last)) == 6440489490
    assert mean((second, third)) == 6481906262
