"""V3 sealed sources replay the same projections without retaining wide row tables."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from focus.codec import strict_loads
from focus.data import dense_snapshot, fixture_pages, snapshot_builder
from focus.data import projections as p
from focus.data.duration_projection import duration_job_columns
from focus.data.phase_projection import EDGE, PHASE
from focus.data.sql import SqlError
from focus.ids import digest_id
from tests.unit.test_work_projection import JOB, REWORK
from tests.unit.test_work_projection import snapshot as work_snapshot

STREAMED = {JOB, REWORK, EDGE, PHASE, "focus.SnapshotRoleDemand", "focus.SnapshotJobRequirement"}


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
        patch.setattr(snapshot_builder, "_SHARED_JOBS", 1)
        result = work_snapshot.__wrapped__(tmp_path_factory)
    assert dense_snapshot.wire_encoding(result.payload.raw) == dense_snapshot.SHARED
    return result


@pytest.fixture(scope="module")
def eager(cut):
    # Use the same admission and snapshot identity to compare every field and hash.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(dense_snapshot, "SHARED_START", b"disabled")
        return p.projection_rows(cut)


def test_ordered_and_sql_passes_keep_all_columns_and_independent_indexes(cut, eager):
    rows = p.projection_rows(cut)
    assert rows.keys() == eager.keys()
    assert {k for k, v in rows.items() if isinstance(v, p._DenseRows)} == STREAMED
    assert all(isinstance(records, list) for records in eager.values())
    for table in STREAMED:
        source, expected = rows[table], eager[table]
        assert len(source) == len(expected)
        assert list(source) == expected
        assert [tuple(r) for r in source] == [tuple(r) for r in expected]
        assert list(p._ordered_records(table, source)) == sorted(
            expected, key=p._manifest_layout(table)[1]
        )
        assert source[1:3] == expected[1:3]
        assert source[::-2] == expected[::-2]
        if expected:
            first = iter(source)
            next(first).clear()
            assert source[0] == expected[0] and source[-1] == expected[-1]
            assert p._projection_cache.get() is None
            assert list(first) == expected[1:]
    assert p.projection_manifest(rows) == p.projection_manifest(eager)
    p.verify_projections(rows, cut.id, p.projection_manifest(eager))


class _Capture:
    """Capture the actual OPENJSON inserts, including table order and batch payloads."""

    def __init__(self):
        self.commands = []

    def execute(self, sql, params=()):
        if not params:
            assert sql == "SELECT @@TRANCOUNT, XACT_STATE()"
            self.answer = (1, 1)
            return
        self.commands.append((sql, params))
        self.answer = (len(strict_loads(params[1])),)

    def fetchone(self):
        return self.answer


def test_sql_commands_and_paged_files_are_identical_without_sorting_row_dicts(
    cut, eager, tmp_path, monkeypatch
):
    manifest = p.projection_manifest(eager)
    slot = "artifact:" + cut.id
    state = {"fields": {"Namespace": cut.namespace, "ProjectionManifestSha": manifest.sha256}}
    reference = _Capture()
    p.write_projections(reference, cut.id, eager, manifest)
    control = fixture_pages.stage(tmp_path, slot, state, eager, manifest)["rows"].index()

    def guard(values, *args, **kwargs):
        assert not isinstance(values, p._DenseRows)
        return sorted(values, *args, **kwargs)

    for module in (p, fixture_pages):
        monkeypatch.setattr(module, "sorted", guard, raising=False)
    rows = p.projection_rows(cut)
    actual = _Capture()
    p.write_projections(actual, cut.id, rows, manifest)
    assert actual.commands and actual.commands == reference.commands
    pages = fixture_pages.stage(tmp_path, slot, state, rows, manifest)["rows"]
    assert pages.index() == control
    p.verify_projections(pages, cut.id, manifest)


@pytest.mark.parametrize("damage", ["duplicate", "endpoint"])
def test_bad_edges_fail_ordered_and_source_reads_and_stop_sql(cut, eager, damage):
    graph = cut.sections["graph"]
    edge = graph.edges[-1]
    if damage == "endpoint":
        missing = "PHS-" + "0" * 64
        ident = digest_id("EDG", (edge.pred, missing, edge.type, edge.lag_minutes, edge.rule))
        edge = replace(edge, id=ident, succ=missing)
        reason = "PROJECTION_KEY_MISMATCH"
    else:
        reason = "DUPLICATE_PROJECTION_KEY"
    damaged = replace(graph, edges=(*graph.edges, edge))
    rows = p.projection_rows(replace(cut, sections=dict(cut.sections, graph=damaged)))
    with pytest.raises(SqlError, match=reason):
        list(rows[EDGE])
    cursor = Mock()
    with pytest.raises(SqlError, match=reason):
        p.write_projections(cursor, cut.id, rows, p.projection_manifest(eager))
    cursor.execute.assert_not_called()


@pytest.mark.parametrize("damage", ["missing", "extra", "key", "column"])
def test_late_component_drift_fails_on_the_first_complete_pass(cut, monkeypatch, damage):
    original = duration_job_columns.iter_rows
    calls = []

    def damaged(snapshot, ids):
        for i, (key, row) in enumerate(original(snapshot, ids)):
            calls.append(i)
            if i == len(ids) - 1:
                if damage == "missing":
                    return
                if damage == "extra":
                    yield key, row
                if damage == "key":
                    key = (key[0], ids[0])
                if damage == "column":
                    del row["DurationBasis"]
            yield key, row

    monkeypatch.setattr(duration_job_columns, "iter_rows", damaged)
    rows = p.projection_rows(cut)
    assert len(rows[JOB]) == len(cut.census.jobs) and not calls
    expected = "PROJECTION_COLUMN_MISMATCH" if damage == "column" else "PROJECTION_KEY_MISMATCH"
    with pytest.raises(SqlError, match=expected):
        p.projection_manifest(rows)
    assert calls == list(range(len(rows[JOB])))


def test_missing_census_record_and_wrong_declared_length_are_detected(cut):
    ids = dict(cut.census.by_id)
    ids.popitem()
    census = replace(cut.census, by_id=ids)
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        p.projection_manifest(p.projection_rows(replace(cut, census=census)))
    rows = p.projection_rows(cut)
    rows[EDGE] = replace(rows[EDGE], size=len(rows[EDGE]) + 1)
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        p.projection_manifest(rows)
