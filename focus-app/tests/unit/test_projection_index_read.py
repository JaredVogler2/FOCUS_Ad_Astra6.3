"""Indexed SQL reads must reproduce the original byte-ordered table manifest."""

from dataclasses import replace

import pytest

from focus.data import projections as p
from focus.data.sql import SqlError
from tests.unit.test_projection_manifest_speed import SID, _records
from tests.unit.test_snapshot_projection_bulk import _db_wire

EDGE = "focus.SnapshotEdge"
KEYS = {
    EDGE: ("EdgeId", "EDG"),
    "focus.SnapshotPhase": ("PhaseId", "PHS"),
    "focus.SnapshotJob": ("JobId", "JOB"),
}


class _Cursor:
    """Refuse another query until the prior result has reached EOF."""

    def __init__(self, *results):
        self.results = iter(results)
        self.done = True
        self.queries = []

    def execute(self, sql, params):
        assert self.done
        assert params == (SID,) and SID not in sql and " WHERE SnapshotId=%s" in sql
        self.queries.append(sql)
        self.rows = next(self.results)
        self.done = False

    def __iter__(self):
        yield from self.rows
        self.done = True


def _stored(table, rows):
    fields = p._fields(table)
    return [
        tuple(
            v.encode("utf-16-le") if v is not None and c.sql_type == "nvarchar(max)" else v
            for c, v in zip(fields, row, strict=True)
        )
        for row in _db_wire(table, rows)
    ]


def _case(table=EDGE):
    key, prefix = KEYS[table]
    base = _records(table)[0]
    if table == EDGE:
        base["EvidenceRefsJson"] = '["' + "🛩" * 5000 + '"]  '
    rows = [base | {key: f"{prefix}-{i:064x}"} for i in (9, 10, 15, 16)]
    item = p.projection_manifest({table: rows[::-1]}).tables[0]
    return item, _stored(table, rows)


@pytest.mark.parametrize("table", KEYS)
def test_indexed_and_binary_queries_verify_the_same_columns_and_digest(table):
    item, rows = _case(table)
    cur = _Cursor(rows, rows)
    assert p._verify_projection_table(cur, p._catalog(), SID, item)
    assert not p._verify_projection_table(cur, p._catalog(), SID, item, indexed=False)
    assert cur.done
    column = KEYS[table][0]
    names = p._stored_layout(table)[0]
    query = f"SELECT {names} FROM {p._catalog().resolve(table)} WHERE SnapshotId=%s ORDER BY "
    assert cur.queries == [query + f"[{column}]", query + f"CONVERT(varbinary(max),[{column}])"]


@pytest.mark.parametrize("table", KEYS)
def test_inversion_drains_all_rows_then_verifies_a_fresh_binary_read(table):
    item, rows = _case(table)
    cur = _Cursor([rows[1], rows[0], *rows[2:]], rows)
    assert not p._verify_projection_table(cur, p._catalog(), SID, item)
    assert cur.done and len(cur.queries) == 2
    column = KEYS[table][0]
    assert cur.queries[0].endswith(f"ORDER BY [{column}]")
    assert cur.queries[1].endswith(f"ORDER BY CONVERT(varbinary(max),[{column}])")


@pytest.mark.parametrize("bad", ["missing", "altered", "reversed"])
def test_binary_fallback_still_compares_every_stored_value_and_count(bad):
    item, rows = _case()
    changed = {
        "missing": rows[:-1],
        "altered": [*rows[:-1], (*rows[-1][:-1], rows[-1][-1][:-2])],
        "reversed": rows[::-1],
    }[bad]
    cur = _Cursor(rows[::-1], changed)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        p._verify_projection_table(cur, p._catalog(), SID, item)
    assert cur.done and len(cur.queries) == 2


@pytest.mark.parametrize(
    "bad",
    [
        "missing",
        "extra",
        "duplicate",
        "changed",
        "other_snapshot",
        "other_prefix",
        "uppercase_hex",
        "wrong_hash",
        "inversion_bad_count",
        "inversion_bad_utf16",
    ],
)
def test_corruption_cannot_trigger_a_second_read(bad):
    item, rows = _case()
    cur = _Cursor(rows, rows.copy())
    if bad == "missing":
        rows.pop()
    elif bad == "extra":
        item = replace(item, rows=item.rows - 1)
    elif bad == "duplicate":
        rows[1] = rows[0]
    elif bad == "changed":
        rows[1] = (*rows[1][:-1], rows[1][-1][:-2])  # one trailing space removed
    elif bad == "other_snapshot":
        rows[1] = ("SNP-" + "b" * 64, *rows[1][1:])
    elif bad == "other_prefix":
        rows[1] = (SID, "JOB-" + "1" * 64, *rows[1][2:])
    elif bad == "uppercase_hex":
        rows[1] = (SID, rows[1][1].upper(), *rows[1][2:])
    elif bad == "wrong_hash":
        item = replace(item, sha256="0" * 64)
    elif bad == "inversion_bad_count":
        rows.reverse()
        rows.pop()
    elif bad == "inversion_bad_utf16":
        rows.reverse()
        rows[-1] = (*rows[-1][:-1], b"\x00\xd8")
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        p._verify_projection_table(cur, p._catalog(), SID, item)
    assert len(cur.queries) == 1


def test_all_other_keys_retain_original_order_including_utf16_and_composites():
    for table in p._keys().keys() - KEYS.keys():
        rows = _records(table)
        item = p.projection_manifest({table: rows}).tables[0]
        cur = _Cursor(_stored(table, p._ordered_records(table, rows)))
        assert not p._verify_projection_table(cur, p._catalog(), SID, item)
        keys = p._key_fields(table)[1:]
        order = ",".join(
            f"CONVERT(varbinary(max),{c.quoted})" if "char" in c.sql_type else c.quoted for c in keys
        )
        assert cur.done and len(cur.queries) == 1
        assert cur.queries[0].partition(" ORDER BY ")[2] == order


def test_schema_drift_cannot_select_the_indexed_query(monkeypatch):
    item, rows = _case()
    first, second = p._key_fields(EDGE)
    monkeypatch.setattr(
        p, "_key_fields", lambda table: (first, replace(second, sql_type="nvarchar(80)"))
    )
    cur = _Cursor(rows)
    assert not p._verify_projection_table(cur, p._catalog(), SID, item)
    assert cur.queries[0].endswith("ORDER BY CONVERT(varbinary(max),[EdgeId])")


@pytest.mark.parametrize("fault", ["none", "empty", "deferred", "digest", "truncated", "header"])
def test_count_trial_reuses_verified_nonempty_counts_only(fault):
    from unittest.mock import Mock

    item, rows = _case()
    empty = p.projection_manifest({"focus.SnapshotPhase": []}).tables[0]
    if fault == "digest":
        empty = replace(empty, sha256="0" * 64)
    manifest = p.ProjectionManifest(
        (item, empty), tuple(sorted(set(p._keys()) - {item.table, empty.table}))
    )
    counts = {name: 0 for name in p._keys() if name != item.table}
    if fault == "empty":
        counts[empty.table] = 1
    if fault == "deferred":
        counts[manifest.deferred_tables[-1]] = 1
    if fault == "truncated":
        rows.pop()
    cursor = Mock()
    cursor.fetchone.side_effect = [
        (manifest.sha256, "SCENARIO" if fault == "header" else "BASE"),
        tuple(counts.values()),
    ]
    cursor.__iter__ = Mock(return_value=iter(rows))
    with p.stream_projection_trial(scalars=False, readback=True):
        if fault != "none":
            with pytest.raises(SqlError, match="READBACK_MISMATCH"):
                p._verify_sql(cursor, p._catalog(), SID, manifest)
            return
        p._verify_sql(cursor, p._catalog(), SID, manifest)
    queries = [call.args[0] for call in cursor.execute.call_args_list]
    assert len(queries) == 3
    assert queries[1].count("COUNT_BIG") == 34
    assert p._catalog().resolve(EDGE) not in queries[1]
    assert all(p._catalog().resolve(name) in queries[1] for name in counts)
    assert p._catalog().resolve(EDGE) in queries[2]
