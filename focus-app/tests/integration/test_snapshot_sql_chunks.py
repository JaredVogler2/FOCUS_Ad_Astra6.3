"""Disposable SQL Server check of chunk assembly, projection rollback and sealed replay."""

import os

import pytest

from focus.data import dense_snapshot, projections, snapshot_builder
from focus.data import snapshot_store as store
from focus.data.acquisition import acquire_admit
from tests.integration.test_source_run_sql import setup

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="replica required"),
]


@pytest.mark.parametrize("dense", [None, dense_snapshot.NAME, dense_snapshot.SHARED])
def test_chunked_snapshot_and_projections_roll_back_then_replay(_disposable, monkeypatch, dense):
    if dense:
        monkeypatch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
        if dense == dense_snapshot.SHARED:
            monkeypatch.setattr(snapshot_builder, "_SHARED_JOBS", 1)
    req, deps = setup(_disposable)
    # Cross SQL's 8000-byte literal boundary without requiring a fleet-scale cut.
    monkeypatch.setattr(store, "_SQL_CHUNK_BYTES", 8193)
    write = projections.write_projections
    expected = {}
    table = _disposable.resolve("focus.Snapshot")

    def interrupt(cur, sid, rows, manifest, catalog):
        write(cur, sid, rows, manifest, catalog)
        cur.execute(
            f"SELECT @@TEXTSIZE,PayloadGzip FROM {table} WHERE SnapshotId=%s",
            (sid,),
        )
        limit, compressed = cur.fetchone()
        assert limit == 2**31 - 1
        assert len(compressed) > store._SQL_CHUNK_BYTES
        expected[sid] = compressed
        raise RuntimeError("interrupted after projections")

    with monkeypatch.context() as patch:
        patch.setattr(projections, "write_projections", interrupt)
        with pytest.raises(RuntimeError, match="interrupted after projections"):
            acquire_admit(req, deps)
    (sid,) = expected
    assert deps.repo.head(req.scope) is None
    assert deps.snapshots.get(sid) is None
    with _disposable.transaction() as cur:
        assert not any(projections.sql_projection_counts(cur, _disposable.catalog, sid).values())
    result = acquire_admit(req, deps)
    assert result.replayed and result.outcome == "PROMOTED" and result.snapshot_id == sid
    snap = deps.snapshots.get_scoped(req.scope, sid)
    assert snap.payload.payload_gzip == expected[sid]
    assert dense_snapshot.wire_encoding(snap.payload.raw) == dense
    assert acquire_admit(req, deps).outcome == "ALREADY_ADMITTED"
