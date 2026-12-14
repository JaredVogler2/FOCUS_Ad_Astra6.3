"""Offline shape controls and independent checks of the disposable worker's receipt."""

from contextlib import nullcontext
from datetime import UTC, date, datetime
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

import pytest

from focus.codec import require_hashes, strict_loads
from focus.data.sql import SqlError

study = import_module("evidence.30.typed_sql.compare")
ROOT = Path(__file__).parent
SID = "SNP-" + "a" * 64


def example(field, i):
    """Give text and numeric columns position-specific values."""
    kind = field.sql_type.partition("(")[0]
    if kind == "bit":
        return i % 2 == 0
    if kind in ("smallint", "int"):
        return i
    if kind == "date":
        return date(2026, 1, i)
    if kind == "datetime2":
        return datetime(2026, 10, 26, 12, i, tzinfo=UTC)
    if kind == "char":
        return "Y"
    return ("Δ" if kind == "nvarchar" else "x") + str(i)


@pytest.mark.parametrize("name", study._TABLES)
@pytest.mark.parametrize("mode", study.ORDER)
def test_strict_paths_and_complete_binding(name, mode):
    layout = study._Layout(study.p._catalog(), name)
    fields = layout.fields
    statement, values, batch = study.variant(layout, mode)
    named = mode.startswith("key")
    assert batch == (1024 if mode.endswith("_1024") else 10000)
    command = statement(layout.target, fields, shared=True)
    assert command.count("'strict $") == len(fields) - 1
    assert command.count("%s") == 2
    for i, field in enumerate(fields[1:]):
        path = f"'strict $.k{i}'" if named else f"'strict $[{i}]'"
        assert command.count(f"{field.quoted} {field.sql_type} {path}") == 1
        command = command.replace(path, f"'strict $[{i}]'")
    assert command == study.BASE(layout.target, fields, shared=True)

    form = [(f.name, f.nullable, study.sql._converter(f)) for f in fields[1:]]
    row = {f.name: example(f, i) for i, f in enumerate(fields[1:], 1)}
    row["SnapshotId"] = SID
    sparse = {f.name: None if f.nullable else row[f.name] for f in fields}

    def bind(items):
        if name in study.p._STREAM_TABLES:
            items = study.sql._ScalarRows(
                name, fields, [tuple(r[f.name] for f in fields) for r in items]
            )
        return list(values(items, fields, name, SID, form))

    for source, actual in zip((row, sparse), bind([row, sparse]), strict=True):
        expected = [
            convert(source[key]) if source[key] is not None else None for key, _, convert in form
        ]
        if named:
            assert actual == {f"k{i}": v for i, v in enumerate(expected)}
        else:
            assert list(actual) == expected

    with pytest.raises(SqlError, match="BATCH_SCOPE_MISMATCH"):
        bind([row, row | {"SnapshotId": "SNP-" + "b" * 64}])
    with pytest.raises(SqlError, match="REQUIRED_VALUE_MISSING"):
        bind([row | {fields[1].name: None}])
    with pytest.raises(SqlError, match="INVALID_INTEGER"):
        bind([row | {"LineNumber": True}])
    with pytest.raises(SqlError, match="INVALID_LENGTH"):
        bind([row | {fields[1].name: "x" * 81}])
    with pytest.raises(SqlError, match="ROW_SHAPE_MISMATCH"):
        list(values([row | {"ExtraField": 1}], fields, name, SID, form))
    with pytest.raises(ValueError):
        list(values([row], fields, name, None, form))
    with pytest.raises(ValueError):
        list(values([row], fields[::-1], name, SID, form))


@pytest.mark.parametrize("name", study._TABLES)
def test_other_layouts_and_bad_modes_fail_closed(name):
    layout = study._Layout(study.p._catalog(), name)
    with pytest.raises(ValueError):
        study.variant(layout, "key_extra")
    with pytest.raises(ValueError):
        study._Layout(study.p._catalog(), "focus.SnapshotAircraft")
    for mode in study.ORDER:
        statement, _, _ = study.variant(layout, mode)
        with pytest.raises(ValueError):
            statement(layout.target, layout.fields, shared=False)
        with pytest.raises(ValueError):
            statement(layout.target, layout.fields, shared=True, compressed=True)
        with pytest.raises(ValueError):
            statement(layout.target, layout.fields[:-1], shared=True)
        with pytest.raises(ValueError):
            statement("[focus].[Other]", layout.fields, shared=True)


@pytest.mark.parametrize("replacement", ["'lax $[0]'", "'strict $[0]' 'strict $[0]'"])
def test_missing_or_repeated_path_rejected(monkeypatch, replacement):
    layout = study._Layout(study.p._catalog(), "focus.SnapshotEdge")
    command = study.BASE(layout.target, layout.fields, shared=True)
    monkeypatch.setattr(
        study, "BASE", lambda *args, **kwargs: command.replace("'strict $[0]'", replacement)
    )
    statement, _, _ = study.variant(layout, "key")
    with pytest.raises(ValueError):
        statement(layout.target, layout.fields, shared=True)


@pytest.mark.parametrize("fault", ["none", "residual", "transaction", "session"])
def test_refuse_failed_cleanup_even_after_successful_readback(monkeypatch, fault):
    """Inject a changed transaction or count during the post-rollback checks."""
    table = "focus.SnapshotJob"
    rows = study._TABLES[table]
    owner = (31, 1, 1)
    events = []

    class Cursor:
        rolled_back = False

        def execute(self, query, args=()):
            if query.startswith("SELECT COUNT_BIG"):
                assert args == (SID,)
                self.result = [(int(self.rolled_back and fault == "residual"),)]
                events.append("count")
            elif query == "SELECT CURRENT_TRANSACTION_ID()":
                self.result = [(12 if self.rolled_back and fault == "transaction" else 11,)]
                events.append("transaction")
            elif query == "SAVE TRANSACTION ShapeTrial":
                events.append("save")
            else:
                assert query == "ROLLBACK TRANSACTION ShapeTrial"
                self.rolled_back = True
                events.append("rollback")

        def fetchall(self):
            return self.result

    def insert(*args, **kwargs):
        events.append("insert")
        measurements.append({})
        counts.update(inserts=1, rows=rows, batch_bytes=10000)
        study.snapshot_progress.table_observer(table)(rows, 1, 10000, 1)
        return SimpleNamespace(rows=rows, batches=1, json_bytes=10000)

    def checked(*args):
        events.append("readback")
        return rows, "c" * 64

    measurements, counts = [], {}
    monkeypatch.setattr(
        study, "_owner", lambda cur: (34, 1, 1) if cur.rolled_back and fault == "session" else owner
    )
    monkeypatch.setattr(study.sql, "observe_bulk_inserts", lambda: nullcontext(measurements))
    monkeypatch.setattr(study.sql, "binary_insert_trial", lambda: nullcontext(counts))
    monkeypatch.setattr(study.sql, "bulk_insert", insert)
    monkeypatch.setattr(study, "_readback", checked)
    args = (
        Cursor(),
        study.p._catalog(),
        SimpleNamespace(table=table, rows=rows),
        [],
        SID,
        "array",
        (owner, 11),
    )
    if fault == "none":
        assert study.sample(*args)["after_rollback"] == 0
    else:
        with pytest.raises(ValueError):
            study.sample(*args)
    assert events[:8] == [
        "transaction",
        "count",
        "save",
        "insert",
        "transaction",
        "readback",
        "rollback",
        "count",
    ]
    assert events[8:] == ([] if fault == "residual" else ["transaction"])


def test_archive_checks_and_timings():
    doc = strict_loads((ROOT / "receipt.json").read_bytes())
    assert doc["study_sha256"] == sha256((ROOT / "compare.py").read_bytes()).hexdigest()
    assert doc["synthetic"] is True and doc["seed"] == 2601027
    assert doc["fleet"]["aircraft"] == 1
    assert [doc["fleet"][k] for k in ("all_jobs", "phases", "edges")] == [4688, 10248, 22004]
    modes = ("array", "key", "key_1024", "array_1024")
    assert study.MODES == modes + modes[::-1]
    tables = doc["tables"]
    committed = {r["table"]: r for r in doc["committed_tables"]}
    assert tables.keys() == committed.keys() == study._TABLES.keys()
    assert len(doc["committed_tables"]) == 3 and sum(study._TABLES.values()) == 36940
    assert doc["committed_binary"]["rows"] == 109688
    assert doc["committed_binary"]["inserts"] == 45
    assert doc["peak_mib"] == 421
    for table, series in tables.items():
        assert tuple(row["mode"] for row in series) == study.MODES
        assert len({row["sha256"] for row in series}) == 1
        require_hashes(series[0]["sha256"])
        for i, row in enumerate(series):
            assert row["rows"] == committed[table]["rows"] == study._TABLES[table]
            assert row["after_rollback"] == 0 and type(row["after_rollback"]) is int
            assert 0 < row["driver_ns"] <= row["wall_ns"]
            assert min(row[k] for k in ("cpu_ns", "verify_ns", "rollback_ns")) > 0
            ends = row["batch_ends"]
            assert ends == series[-1 - i]["batch_ends"]
            prev_count, prev_size = 0, 0
            limit = 1024 if row["mode"].endswith("_1024") else 10000
            for count, size in ends:
                assert 0 < count - prev_count <= limit and 0 < size - prev_size <= 4 << 20
                prev_count, prev_size = count, size
            assert prev_count == row["rows"]
            if row["mode"] == "array":
                assert len(ends) == committed[table]["batches"]
                assert prev_size == committed[table]["json_bytes"]
    trials = list(zip(*tables.values(), strict=True))
    assert [sum(len(r["batch_ends"]) for r in t) for t in trials[:4]] == [9, 9, 38, 38]
    assert [sum(r["batch_ends"][-1][1] for r in t) for t in trials[:4]] == [
        28131226,
        32378346,
        32378375,
        28131255,
    ]
    for field, expected in (
        ("wall_ns", [5.676, 6.513, 6.798, 5.422]),
        ("driver_ns", [4.761, 5.688, 6.233, 5.015]),
    ):
        sums = [sum(r[field] for r in t) for t in trials]
        assert [round(mean([sums[i], sums[-1 - i]]) / 1e9, 3) for i in range(4)] == expected
