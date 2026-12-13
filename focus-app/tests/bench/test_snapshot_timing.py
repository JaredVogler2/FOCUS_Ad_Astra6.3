"""A killed SQL transaction can leave acknowledgements, never a completion claim."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.codec import canonical_bytes
from focus.data import projections, snapshot_progress, snapshot_store, sql
from focus.simulation import snapshot_timing as timing
from tests.unit.test_dense_sql_binding import Capture
from tests.unit.test_fixture_projection_fastpath import SID
from tests.unit.test_scalar_manifest import TABLE, _edge
from tests.unit.test_snapshot_sql_insert import _Connection, _insert
from tools.benchmark_cycle import ACQUISITION_STAGES, _interrupted_source, _source_timer


def _timer(tmp_path):
    save = _source_timer(tmp_path, {})
    for key in ACQUISITION_STAGES[:6]:
        save(key, 1)
    timer = timing.StorageTimer(tmp_path)
    for name in timing._PHASES[:5]:
        timer.phase(name)
    return timer


def _read(tmp_path):
    return _interrupted_source(tmp_path, 10000)["snapshot_storage"]


def test_rollback_during_upload_keeps_only_acknowledged_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot_store, "_SQL_CHUNK_BYTES", 4)
    conn = _Connection("interrupted")
    with snapshot_progress.observe(_timer(tmp_path)), pytest.raises(RuntimeError, match="interrupted"):
        _insert(conn, b"secret-content")
    assert conn.rolled_back and not conn.committed
    info = _read(tmp_path)
    assert info["phase"] == "upload" and info["uploaded_bytes"] == 4
    assert not info["acknowledged"]
    assert "secret" not in str(info)
    assert not timing.valid(info, 10000, [])


def test_no_insert_before_manifest_confirmation(tmp_path):
    timer = _timer(tmp_path)
    with snapshot_progress.observe(timer):
        _insert(_Connection(), b"abcdef")
        snapshot_progress.phase("manifest")
        bad = projections.projection_manifest({TABLE: [_edge(1)]})
        with pytest.raises(sql.SqlError):
            projections.write_projections(Capture(), SID, {TABLE: [_edge(2)]}, bad)
    assert _read(tmp_path)["phase"] == "manifest"
    assert not _read(tmp_path)["acknowledged"]
    assert snapshot_progress.table_observer(TABLE) is None


def test_storage_completes_only_after_transaction_exit(tmp_path, monkeypatch):
    from contextlib import contextmanager

    source = SimpleNamespace(
        payload=SimpleNamespace(raw=b"payload", payload_gzip=b"compressed"),
        source_run_id="run",
        namespace="FIXTURE",
        counts={},
        policy_id="policy",
        id=SID,
    )
    rows = {TABLE: [_edge(i) for i in range(3)]}
    manifest = projections.projection_manifest(rows)
    cur = Capture()
    fault = True

    @contextmanager
    def transaction():
        yield cur
        assert _read(tmp_path)["phase"] == "commit"
        if fault:
            raise RuntimeError("commit failed")

    repo = snapshot_store.Snapshots(
        SimpleNamespace(transaction=transaction, catalog=projections._catalog())
    )
    monkeypatch.setattr(snapshot_store, "_seal", Mock(return_value=SimpleNamespace(content_sha="sha")))
    monkeypatch.setattr(snapshot_store, "_validate", Mock())
    monkeypatch.setattr(repo, "_sql_read", lambda *a, **kw: None)
    monkeypatch.setattr(repo, "_sql_insert", lambda *a: snapshot_progress.uploaded(len(a[-1])))
    _timer(tmp_path)
    with sql.observe_bulk_inserts() as inserts:
        with snapshot_progress.observe(timing.StorageTimer(tmp_path)), pytest.raises(RuntimeError):
            repo.insert_with_projections(source, rows, manifest)
        assert not timing.valid(_read(tmp_path), 10000, inserts)
    fault = False
    with (
        sql.observe_bulk_inserts() as inserts,
        snapshot_progress.observe(timing.StorageTimer(tmp_path)),
    ):
        repo.insert_with_projections(source, rows, manifest)
    detail = _read(tmp_path)
    assert detail["phase"] == "stored" and detail["uploaded_bytes"] == 10
    assert timing.valid(detail, 10000, inserts)
    assert not timing.valid(detail, 10000, [])
    inserts[0]["rows"] += 1
    assert not timing.valid(detail, 10000, inserts)


def test_partial_batch_and_invalid_counters(tmp_path):
    timer = _timer(tmp_path)
    with snapshot_progress.observe(timer):
        snapshot_progress.uploaded(60)
        snapshot_progress.phase("manifest")
        snapshot_progress.phase("projections")

        def interrupted():
            yield from (_edge(i) for i in range(4))
            raise RuntimeError("interrupted")

        with pytest.raises(RuntimeError, match="interrupted"):
            sql.bulk_insert(
                Capture(), projections._catalog(), TABLE, interrupted(), common_id=SID, batch_rows=2
            )
    data = _read(tmp_path)
    assert data["acknowledged"][TABLE]["rows"] == 2
    assert not timing.valid(data, 10000, [])
    assert not timing.read(tmp_path, {}, 10000)
    assert not (tmp_path / "storage.writing").exists()
    corrupt = [
        data | {"phase": "stored"},
        data | {"phase": "arbitrary text"},
        data | {"completed_ms": {}},
        data | {"uploaded_bytes": True},
        data | {"uploaded_bytes": 2**31},
        data | {"detail": "untrusted"},
        data | {"acknowledged": {"other": {}}},
        data | {"acknowledged": []},
        data | {"completed_ms": data["completed_ms"] | {"seal": 10000}},
    ]
    for k, v in (
        ("rows", 10001),
        ("batches", False),
        ("batches", -1),
        ("json_bytes", 1),
        ("elapsed_ms", 10000),
        ("driver_ms", 10001),
        ("raw", "never leak"),
    ):
        bad = deepcopy(data)
        bad["acknowledged"][TABLE][k] = v
        corrupt.append(bad)
    for raw in [b"[]", b"{", b" " * 20000 + canonical_bytes(data), *map(canonical_bytes, corrupt)]:
        timer.path.write_bytes(raw)
        assert "snapshot_storage" not in _interrupted_source(tmp_path, 10000)
