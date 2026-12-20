"""Check the exact SQL input in key order, with rollback on any incomplete proof."""

import gzip
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.codec import strict_loads
from focus.data import projections as p
from focus.data import sql
from focus.data.sql_store import SqlStore
from tests.unit import test_dense_projection_stream as dense
from tests.unit.test_dense_sql_binding import Capture
from tests.unit.test_fixture_projection_fastpath import SID
from tests.unit.test_scalar_manifest import TABLE, _edge
from tests.unit.test_work_projection import JOB

cut = dense.cut
SCALAR = dense.STREAMED - {JOB}


def _stream(records):
    def produce(*, ordered, sql_scope=None):
        assert ordered and sql_scope == SID
        yield from records

    return p._DenseRows(SID, len(records), produce, TABLE)


def _tuples(rows):
    fields = p._fields(TABLE)
    return [tuple(row[c.name] for c in fields) for row in rows]


@pytest.mark.parametrize("lookahead", [False, True])
@pytest.mark.parametrize("gzip_enabled", [False, True])
def test_single_ordered_pass_over_the_five_dense_providers(cut, lookahead, gzip_enabled):
    rows = p.projection_rows(cut)
    expected = p.projection_manifest(rows)
    assert {k for k, v in rows.items() if getattr(v, "scalar_table", None)} == SCALAR
    visits = []

    def track(table, read):
        def observed(*, ordered, sql_scope=None):
            visits.append((table, ordered, sql_scope))
            return read(ordered=ordered, sql_scope=sql_scope)

        return observed

    tracked = {k: replace(v, read=track(k, v.read)) if k in SCALAR else v for k, v in rows.items()}
    cursor = Capture()
    with (
        p.stream_projection_trial(),
        sql.snapshot_insert_trial(lookahead=lookahead, adaptive_gzip=gzip_enabled),
    ):
        p.write_projections(cursor, cut.id, tracked, expected)
    assert visits == [(k, True, cut.id) for k in p._keys() if k in SCALAR]
    # Rebuild the scalar manifest from the exact SQL parameters, including
    # the separately bound snapshot ID. No provider objects are reused here.
    for table in SCALAR:
        target = p._catalog().resolve(table)
        stored = []
        for command, (sid, payload) in cursor.calls:
            if not command.startswith(f"INSERT INTO {target} "):
                continue
            raw = gzip.decompress(payload) if type(payload) is bytes else payload.encode("ascii")
            stored.extend((sid, *values) for values in strict_loads(raw))
        entry = next(item for item in expected.tables if item.table == table)
        assert p._digest_sql_rows(stored, table) == (entry.rows, entry.sha256)
    assert p.projection_manifest(rows) == expected


def test_trial_is_nested_and_reference_path_remains_unchanged(cut):
    source = p.projection_rows(cut)[TABLE]
    manifest = p.projection_manifest({TABLE: source})
    calls = []

    def observe(*, ordered, sql_scope=None):
        calls.append((ordered, sql_scope))
        return source.read(ordered=ordered, sql_scope=sql_scope)

    def write():
        calls.clear()
        p.write_projections(Capture(), cut.id, {TABLE: replace(source, read=observe)}, manifest)
        return calls

    normal = [(True, None), (False, cut.id)]
    assert write() == normal
    with p.stream_projection_trial():
        with p.stream_projection_trial():
            assert write() == [(True, cut.id)]
        assert write() == [(True, cut.id)]
    assert write() == normal


@pytest.mark.parametrize(
    "damage", ["nonstream", "inventory", "order", "duplicate", "deferred", "size", "scope"]
)
def test_inventory_and_nonstreamed_digests_checked_before_first_batch(cut, damage):
    rows = p.projection_rows(cut)
    manifest = p.projection_manifest(rows)
    if damage == "nonstream":
        # SnapshotJob is dense but contains temporal fields and must stay on
        # the original complete validation path.
        tables = tuple(
            replace(entry, sha256="0" * 64) if entry.table == JOB else entry
            for entry in manifest.tables
        )
        manifest = replace(manifest, tables=tables)
    elif damage == "inventory":
        rows.pop(TABLE)
    elif damage == "order":
        manifest = replace(manifest, tables=manifest.tables[::-1])
    elif damage == "duplicate":
        manifest = replace(manifest, tables=manifest.tables + manifest.tables[:1])
    elif damage == "deferred":
        manifest = replace(manifest, deferred_tables=(TABLE,))
    elif damage == "size":
        rows[TABLE] = replace(rows[TABLE], size=rows[TABLE].size + 1)
    else:
        rows[TABLE] = replace(rows[TABLE], sid=SID)
    cursor = Mock()
    with p.stream_projection_trial(), pytest.raises(sql.SqlError, match="PROJECTION_READBACK_MISMATCH"):
        p.write_projections(cursor, cut.id, rows, manifest)
    cursor.execute.assert_not_called()


@pytest.mark.parametrize(
    ("damage", "code"),
    [
        ("reversed", "DUPLICATE_PROJECTION_KEY"),
        ("duplicate", "DUPLICATE_PROJECTION_KEY"),
        ("unicode", "PROJECTION_READBACK_MISMATCH"),
        ("scope", "BATCH_SCOPE_MISMATCH"),
        ("short", "PROJECTION_KEY_MISMATCH"),
        ("extra", "PROJECTION_KEY_MISMATCH"),
        ("width", "ROW_SHAPE_MISMATCH"),
        ("list", "ROW_SHAPE_MISMATCH"),
        ("boolean", "INVALID_INTEGER"),
    ],
)
def test_ordered_source_cannot_substitute_rows(damage, code):
    rows = [_edge(1), _edge(2)]
    manifest = p.projection_manifest({TABLE: rows})
    records = _tuples(rows)
    if damage == "reversed":
        records.reverse()
    if damage == "duplicate":
        records[1] = records[0]
    if damage == "unicode":
        records[1] = (*records[1][:-1], '["😀"]')
    if damage == "scope":
        records[1] = (SID + " ", *records[1][1:])
    if damage == "width":
        records[1] = records[1][:-1]
    if damage == "list":
        records[1] = list(records[1])
    if damage == "boolean":
        records[1] = _tuples([_edge(2) | {"LagMinutes": True}])[0]
    source = _stream(records)
    if damage == "short":
        records.pop()
    if damage == "extra":
        records.extend(_tuples([_edge(3)]))
    with p.stream_projection_trial(), pytest.raises(sql.SqlError, match=code):
        p.write_projections(Capture(), SID, {TABLE: source}, manifest)


@pytest.mark.parametrize("consumed", [0, 1, 2])
def test_returned_row_count_without_exhaustion_cannot_complete(monkeypatch, consumed):
    rows = [_edge(1), _edge(2)]
    manifest = p.projection_manifest({TABLE: rows})

    def fake(cursor, catalog, table, values, **kwargs):
        for _ in range(consumed):
            next(values.records)
        return sql.BulkResult(2, 1, 100)

    monkeypatch.setattr(p, "bulk_insert", fake)
    with p.stream_projection_trial(), pytest.raises(sql.SqlError, match="PROJECTION_READBACK_MISMATCH"):
        p.write_projections(Capture(), SID, {TABLE: _stream(_tuples(rows))}, manifest)


def test_empty_stream_requires_eof_and_the_empty_hash(monkeypatch):
    manifest = p.projection_manifest({TABLE: []})
    rows = {TABLE: _stream([])}
    with p.stream_projection_trial():
        p.write_projections(Capture(), SID, rows, manifest)
        bad = replace(manifest.tables[0], sha256="0" * 64)
        with pytest.raises(sql.SqlError, match="PROJECTION_READBACK_MISMATCH"):
            p.write_projections(Capture(), SID, rows, replace(manifest, tables=(bad,)))
        monkeypatch.setattr(p, "bulk_insert", Mock(return_value=sql.BulkResult(0, 0, 0)))
        with pytest.raises(sql.SqlError, match="PROJECTION_READBACK_MISMATCH"):
            p.write_projections(Capture(), SID, rows, manifest)


@pytest.mark.parametrize("lookahead", [False, True])
def test_late_manifest_mismatch_rolls_back_acknowledged_sql_batches(monkeypatch, lookahead):
    rows = [_edge(i) for i in range(8)]
    manifest = p.projection_manifest({TABLE: rows})
    rows[-1]["LagMinutes"] += 1
    source = _stream(_tuples(rows))
    connection = Mock()
    cursor = Capture()
    cursor.close = Mock()
    execute = cursor.execute
    cursor.execute = lambda stmt, args=(): None if stmt.startswith("SET ") else execute(stmt, args)
    connection.cursor.return_value = cursor
    factory = SimpleNamespace(
        settings=SimpleNamespace(sql_driver="pymssql"), connect=lambda: connection
    )
    store = SqlStore(factory, p._catalog())

    def small_batches(*args, **kwargs):
        return sql.bulk_insert(*args, **kwargs | {"batch_rows": 2})

    monkeypatch.setattr(p, "bulk_insert", small_batches)
    with (
        p.stream_projection_trial(),
        sql.snapshot_insert_trial(lookahead=lookahead, adaptive_gzip=True),
        pytest.raises(sql.SqlError, match="PROJECTION_READBACK_MISMATCH"),
        store.transaction() as cur,
    ):
        p.write_projections(cur, SID, {TABLE: source}, manifest)
    assert len(cursor.calls) == 3
    connection.rollback.assert_called_once()
    connection.commit.assert_not_called()
    connection.close.assert_called_once()


@pytest.mark.parametrize("lookahead", [False, True])
def test_job_trial_hashes_exact_bindings_once_without_reordering_providers(cut, lookahead):
    source = p.projection_rows(cut)[JOB]
    ordered = list(source.iter_rows(ordered=True))
    # Different representations of the same SQL values must produce identical bytes.
    ordered[0].update(
        Description="🛩 É漢字  ",
        EffectiveFromDate="2026-01-01",
        ActualStartUtc="2026-11-01T05:30:00.012345+00:00",
        Revision=None,
    )
    witness = p.projection_manifest({JOB: ordered})
    direct = Capture()
    p.write_projections(direct, cut.id, {JOB: ordered}, witness)
    seen = []

    def observe(*, ordered, values=ordered):
        seen.append(ordered)
        yield from values

    cursor = Capture()
    with (
        p.stream_projection_trial(jobs=True, scalars=False),
        sql.snapshot_insert_trial(lookahead=lookahead),
    ):
        p.write_projections(cursor, cut.id, {JOB: replace(source, read=observe)}, witness)
    assert seen == [True]
    assert direct.calls == cursor.calls
    assert ordered[0]["Description"].endswith("  ")
    assert ordered[0]["ActualStartUtc"].endswith("+00:00")


@pytest.mark.parametrize(
    "damage,code",
    [
        ("duplicate", "DUPLICATE_PROJECTION_KEY"),
        ("reversed", "DUPLICATE_PROJECTION_KEY"),
        ("late", "PROJECTION_READBACK_MISMATCH"),
        ("scope", "BATCH_SCOPE_MISMATCH"),
        ("missing", "ROW_SHAPE_MISMATCH"),
        ("foreign", "ROW_SHAPE_MISMATCH"),
        ("short", "PROJECTION_KEY_MISMATCH"),
        ("extra", "PROJECTION_KEY_MISMATCH"),
        ("invalid", "INVALID_INTEGER"),
    ],
)
def test_job_trial_rejects_substitution_at_eof(cut, damage, code):
    source = p.projection_rows(cut)[JOB]
    expected = p.projection_manifest({JOB: source})
    records = list(source.iter_rows(ordered=True))
    if damage == "duplicate":
        records[-1] = records[-2]
    elif damage == "reversed":
        records.reverse()
    elif damage == "scope":
        records[-1]["SnapshotId"] += " "
    elif damage == "late":
        records[-1]["Description"] = "🙂  "
    elif damage == "missing":
        records[-1].pop("Revision")
    elif damage == "foreign":
        records[-1]["NotRevision"] = records[-1].pop("Revision")
    elif damage == "invalid":
        records[-1]["LineNumber"] = True
    elif damage == "short":
        records.pop()
    elif damage == "extra":
        records.append(records[-1] | {"JobId": "Z"})
    rows = {JOB: replace(source, read=lambda *, ordered: iter(records))}
    with p.stream_projection_trial(jobs=True), pytest.raises(sql.SqlError, match=code):
        p.write_projections(Capture(), cut.id, rows, expected)


def test_job_trial_requires_eof_after_final_acknowledgement(cut, monkeypatch):
    rows = {JOB: p.projection_rows(cut)[JOB]}
    manifest = p.projection_manifest(rows)
    count = len(rows[JOB])

    def fake(cursor, catalog, table, values, **kwargs):
        iterator = iter(values)
        for _ in range(count):
            next(iterator)
        return sql.BulkResult(count, 1, 100)

    monkeypatch.setattr(p, "bulk_insert", fake)
    with p.stream_projection_trial(jobs=True), pytest.raises(sql.SqlError, match="READBACK_MISMATCH"):
        p.write_projections(Capture(), cut.id, rows, manifest)


def test_job_trial_uses_full_preflight_for_another_schema(cut):
    rows = {JOB: p.projection_rows(cut)[JOB]}
    witness = p.projection_manifest(rows)
    catalog = Mock(wraps=p._catalog(), spec_sha256="0" * 64)
    with p.stream_projection_trial(jobs=True):
        assert p._stream_checks(rows, witness, cut.id, catalog) == {}
        catalog.spec_sha256 = p._catalog().spec_sha256
        catalog.bulk_columns.return_value = p._fields(JOB)[:-1]
        assert p._stream_checks(rows, witness, cut.id, catalog) == {}
        catalog.bulk_columns.return_value = p._fields(JOB)
        assert JOB in p._stream_checks(rows, witness, cut.id, catalog)


def test_direct_dense_readers_use_the_manifest_layout_and_must_reach_verified_eof(cut):
    source = p.projection_rows(cut)[TABLE]
    (entry,) = p.projection_manifest({TABLE: source}).tables
    check = p._CheckedStream(source, entry)
    assert check.layout is p._stream_layout(p._catalog().spec_sha256, TABLE)
    with pytest.raises(TypeError):
        p._CheckedStream(source, entry, check.layout)
    rows = check.rows()
    assert next(rows) and not check.verified
    assert len(list(rows)) == entry.rows - 1 and check.verified
    damaged = p._CheckedStream(source, replace(entry, sha256="0" * 64))
    with pytest.raises(sql.SqlError, match="PROJECTION_READBACK_MISMATCH"):
        list(damaged.rows())
    assert not damaged.verified
