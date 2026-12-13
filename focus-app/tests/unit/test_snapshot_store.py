"""A snapshot must remain tied to the exact sealed run across restarts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.projections import projection_manifest
from focus.data.repositories import Repositories
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.policy import load_policy_set


@pytest.fixture
def sealed(tmp_path, monkeypatch):
    store = FixtureStore(tmp_path)
    settings = load_settings({})
    repos = Repositories.bind(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(settings, load_policy_set(settings), repos.sources, repos.snapshots)
    req = AcquireRequest(
        "FIXTURE", settings.scope_key, datetime(2026, 10, 26, 10, tzinfo=UTC), "atomic"
    )
    captured = []

    def stop(snapshot, rows, manifest):
        captured.append((snapshot, rows, manifest))
        raise RuntimeError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(repos.snapshots, "insert_with_projections", stop)
        with pytest.raises(RuntimeError, match="interrupted"):
            acquire_admit(req, deps)
    return store, captured[0]


def test_competing_replays_commit_one_revision(sealed):
    store, (snapshot, rows, manifest) = sealed
    repo = Snapshots(store)
    assert repo.for_run(snapshot.source_run_id) is None
    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(lambda _: repo.insert_with_projections(snapshot, rows, manifest), range(3)))
    assert ids == [snapshot.id] * 3
    assert repo.for_run(snapshot.source_run_id) == repo.get(snapshot.id)
    assert repo.get(snapshot.id).payload.raw == snapshot.payload.raw
    repo.verify(snapshot.id, manifest)
    assert Repositories.bind(store).sources.head(snapshot.scope) is None


def test_inconsistent_projection_seal_cannot_be_replaced(sealed):
    store, (snapshot, rows, manifest) = sealed
    repo = Snapshots(store)
    other = {"focus.SnapshotJob": []}
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.insert_with_projections(snapshot, other, projection_manifest(other))
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.insert_with_projections(snapshot, other, manifest)
    assert repo.get(snapshot.id) is None
    repo.insert_with_projections(snapshot, rows, manifest)
    with store.transaction("artifact:" + snapshot.id) as state:
        state["fields"]["ProjectionManifestSha"] = "0" * 64
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.verify(snapshot.id, manifest)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.for_run(snapshot.source_run_id)


def test_corrupt_or_oversize_snapshot_is_never_returned(sealed):
    store, (snapshot, rows, manifest) = sealed
    repo = Snapshots(store)
    small = Snapshots(store, max_payload_bytes=len(snapshot.payload.raw) - 1)
    with pytest.raises(SqlError, match="PAYLOAD_TOO_LARGE"):
        small.insert_with_projections(snapshot, rows, manifest)
    assert repo.get(snapshot.id) is None
    repo.insert_with_projections(snapshot, rows, manifest)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        small.get(snapshot.id)
    with store.transaction("artifact:" + snapshot.id) as state:
        state["fields"]["CensusJobs"] += 1
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        repo.get(snapshot.id)
    with store.transaction("artifact:" + snapshot.id) as state:
        state["fields"]["CensusJobs"] -= 1
        state["gzip"] = "e30="
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        repo.for_run(snapshot.source_run_id)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        repo.insert_with_projections(snapshot, rows, manifest)


def test_verified_read_uses_one_artifact_revision_and_checks_rows(sealed, monkeypatch):
    store, (snapshot, rows, manifest) = sealed
    repo = Snapshots(store)
    assert repo.get_verified(snapshot.id, manifest) is None
    repo.insert_with_projections(snapshot, rows, manifest)
    key = "artifact:" + snapshot.id
    reads = []
    original = store.get

    def tracked(scope):
        reads.append(scope)
        return original(scope)

    with monkeypatch.context() as patch:
        patch.setattr(store, "get", tracked)
        checked = repo.get_verified(snapshot.id, manifest)
    assert reads.count(key) == 1
    assert checked.payload.raw == snapshot.payload.raw
    assert checked.projection_manifest_sha == manifest.sha256
    empty = projection_manifest({"focus.SnapshotJob": []})
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.get_verified(snapshot.id, empty)
    with store.transaction(key) as state:
        state["rows"]["focus.SnapshotJob"].pop()
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.get_verified(snapshot.id, manifest)
