"""Offline checks of the session-private heap study."""

from importlib import import_module
from unittest.mock import Mock

import pytest

from focus.data import projections as p
from focus.data import sql, sql_binary
from tests.unit.test_fixture_projection_fastpath import SID
from tests.unit.test_scalar_manifest import TABLE, _edge

study = import_module("evidence.30.set_insert.compare")


@pytest.mark.parametrize("name", study._TABLES)
def test_heap_retains_entire_typed_json_layout(name):
    cat = p._catalog()
    layout = study._Layout(cat, name)
    cur = Mock()
    layout.create(cur)
    columns = ",".join(c.quoted for c in cat.bulk_columns(name))
    assert cur.execute.call_args.args == (
        f"SELECT TOP (0) {columns} INTO [#FocusSet] FROM {cat.resolve(name)}",
    )
    heap = sql._insert_statement(layout.resolve(name), layout.bulk_columns(name), shared=True)
    direct = sql._insert_statement(cat.resolve(name), cat.bulk_columns(name), shared=True)
    assert heap == direct.replace(cat.resolve(name), "[#FocusSet]")
    assert heap.count("%s") == 2
    for invalid in ("focus.SnapshotPerson", "focus.SnapshotEdge; --"):
        with pytest.raises(ValueError):
            study._Layout(cat, invalid)
        with pytest.raises(ValueError):
            layout.resolve(invalid)


@pytest.mark.parametrize("error", ["short", "extra", "owner", "type", "state"])
def test_bad_insert_proof_is_fatal(error):
    cur = Mock()
    row = (3, 50, 1, 1)
    cur.fetchall.return_value = [
        {
            "short": (2, *row[1:]),
            "owner": (3, 51, 1, 1),
            "type": (3.5, *row[1:]),
            "state": (3, 50, 1, -1),
        }.get(error, row)
    ]
    cur.nextset.return_value = error == "extra"
    with pytest.raises(ValueError, match="SET_INSERT_MISMATCH"):
        study._Layout(p._catalog(), TABLE).flush(cur, 3, row[1:])


@pytest.mark.parametrize("mode", ["direct", "heap"])
def test_single_batch_round_trip(monkeypatch, mode):
    records = [_edge(i) for i in range(3)]
    fields = p._fields(TABLE)
    stored = [
        tuple(
            r[c.name].encode("utf-16-le") if c.sql_type == "nvarchar(max)" else r[c.name]
            for c in fields
        )
        for r in records
    ]
    (entry,) = p.projection_manifest({TABLE: records}).tables
    owner = (50, 1, 1)
    guard = [(*owner, 1, 0, 0, "FOCUS_VERIFY", None)]
    cur = Mock()
    cur.fetchall.side_effect = [
        guard,
        [(0,)],
        *([[(3, *owner)]] if mode == "heap" else []),
        guard,
        [(0,)],
        guard,
    ]
    cur.fetchone.return_value = (1, 1)
    cur.nextset.return_value = None
    cur.__iter__ = Mock(return_value=iter(stored))
    monkeypatch.setitem(study._TABLES, TABLE, 3)
    bound = Mock()
    monkeypatch.setattr(sql_binary, "_rpc", bound)
    with sql.binary_insert_trial() as real, sql.observe_bulk_inserts() as committed:
        trial = study._trial(cur, p._catalog(), entry, records, SID, mode, owner)
    assert real["rows"] == 0 and not committed
    assert trial["sha256"] == entry.sha256 and trial["rows"] == 3 and trial["after_rollback"] == 0
    assert bound.call_args.args[3:] == (SID, 3)
    statements = [c.args[0] for c in cur.execute.call_args_list]
    assert all(SID not in s for s in statements)
    assert statements.count("ROLLBACK TRANSACTION SetTrial") == 1
    assert statements.count("DROP TABLE [#FocusSet]") == int(mode == "heap")
    assert sum(s.startswith("INSERT INTO [focus].[SnapshotEdge]") for s in statements) == int(
        mode == "heap"
    )


def test_archived_comparison_uses_all_rows_and_full_wall_time():
    from hashlib import sha256
    from pathlib import Path

    from focus.codec import strict_loads

    path = Path(__file__).parent
    data = strict_loads((path / "paired.json").read_bytes())
    assert data["synthetic"] and not data["dirty"]
    assert data["study_sha256"] == sha256((path / "compare.py").read_bytes()).hexdigest()
    assert data["fleet"]["aircraft"] == 1 and data["seed"] == 2601027
    assert study.summarize(data["tables"]) == data["summary"]
    assert {r["table"]: r["rows"] for r in data["committed_tables"]} == study._TABLES
    assert data["committed_binary"]["rows"] == 109688
    assert sum(study._TABLES.values()) == 36940
    assert data["summary"]["direct"]["median_ns"] == 8410096436
    assert data["summary"]["heap"]["median_ns"] == 8389718138
