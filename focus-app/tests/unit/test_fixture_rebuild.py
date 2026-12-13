"""Every rebuild owns one fresh set of fixture metadata and rechecks every capture."""

from collections import Counter
from dataclasses import replace
from unittest.mock import Mock

import pytest

from focus.data import snapshot_builder as builder
from focus.data.source_store import Sources, _rebuild_reader
from focus.data.sql import SqlError
from focus.ids import digest_id
from tests.unit.test_snapshot_replay import _replay
from tests.unit.test_snapshot_replay import admitted as replay_fixture


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    return replay_fixture.__wrapped__(tmp_path_factory)


def rebuild(admitted):
    deps, req, stored = admitted
    return builder.rebuild_from_run(
        stored.source_run_id,
        deps.repo,
        deps.policy_set.planning,
        req.code_ref,
        settings=deps.settings,
        policy_set=deps.policy_set,
    )


def test_rebuild_reads_once_without_sharing_a_previous_revision_or_blob(admitted, monkeypatch):
    deps, _, snap = admitted
    slot = "source:" + snap.source_run_id
    get = deps.repo.store.get
    state = get(slot)
    blobs = {
        "capture:" + entry["dataset"]["id"] + ":" + entry["gzip_sha"]
        for entry in state["datasets"].values()
        if entry["gzip_sha"]
    }
    assert blobs and state["gaps"]
    expected = Counter({slot, *blobs})
    calls = Counter()

    def counted(key):
        calls[key] += 1
        return get(key)

    monkeypatch.setattr(deps.repo.store, "get", counted)
    for _ in range(2):
        calls.clear()
        rebuilt = rebuild(admitted)
        assert calls == expected
        assert rebuilt.payload.raw == snap.payload.raw
        assert rebuilt.counts == snap.counts
        assert tuple(deps.repo.read_gaps(snap.source_run_id)) == rebuilt.gaps
        assert calls[slot] == 2
    # Verified replay must still authorize and read a final seal independently.
    calls.clear()
    assert _replay(admitted, "verified").payload == snap.payload
    assert calls[slot] == 3


def test_rebuild_binds_one_metadata_revision_and_a_new_call_sees_corruption(admitted, monkeypatch):
    deps, _, snap = admitted
    run_id = snap.source_run_id
    slot = "source:" + run_id
    get = deps.repo.store.get
    calls = 0

    def changed(key):
        nonlocal calls
        state = get(key)
        if key == slot:
            calls += 1
            if calls > 1:
                state["manifest"]["code_ref"] = "corrupt"
        return state

    monkeypatch.setattr(deps.repo.store, "get", changed)
    assert rebuild(admitted).payload == snap.payload
    assert calls == 1
    with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
        rebuild(admitted)
    with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
        deps.repo.read_evidence(run_id)
    assert calls == 3


def test_final_seal_remains_independent_if_metadata_changes_after_rebuild(admitted, monkeypatch):
    deps, _, snap = admitted
    slot = "source:" + snap.source_run_id
    get = deps.repo.store.get
    saw_capture = False

    def changed(key):
        nonlocal saw_capture
        state = get(key)
        if key.startswith("capture:"):
            saw_capture = True
        if key == slot and saw_capture:
            state["manifest"]["code_ref"] = "corrupt"
        return state

    monkeypatch.setattr(deps.repo.store, "get", changed)
    with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
        _replay(admitted, "verified")


def test_changed_blob_still_fails_before_admission(admitted, monkeypatch):
    deps, _, _ = admitted
    get = deps.repo.store.get

    def changed(key):
        state = get(key)
        if key.startswith("capture:"):
            state["gzip"] = "YQ=="
        return state

    monkeypatch.setattr(deps.repo.store, "get", changed)
    monkeypatch.setattr(builder, "_admit_readback", lambda *_: pytest.fail("invalid capture admitted"))
    with pytest.raises(SqlError, match="DATASET_HASH_MISMATCH"):
        rebuild(admitted)


def test_bound_metadata_never_substitutes_for_another_run_or_fresh_seal(admitted, monkeypatch):
    deps, _, snap = admitted
    run_id = snap.source_run_id
    reader = _rebuild_reader(deps.repo, run_id)
    assert reader.read_run(run_id) == deps.repo.read_run(run_id)
    assert tuple(reader.read_gaps(run_id)) == tuple(deps.repo.read_gaps(run_id))
    foreign = digest_id("RUN", (snap.scope, "other"))
    with pytest.raises(SqlError, match="SOURCE_RUN_NOT_FOUND"):
        reader.read_run(foreign)
    get = deps.repo.store.get

    def broken(key):
        state = get(key)
        if key == "source:" + run_id:
            state["manifest"]["code_ref"] = "corrupt"
        return state

    monkeypatch.setattr(deps.repo.store, "get", broken)
    with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
        reader.read_for_seal(run_id)


def test_sql_and_custom_readers_keep_their_own_contract(admitted):
    deps, req, snap = admitted
    run_id = snap.source_run_id
    sql = Sources(Mock())
    assert _rebuild_reader(sql, run_id) is sql
    sql.store.get.assert_not_called()

    class Changed(Sources):
        def read_run(self, identity):
            return replace(
                super().read_run(identity), status="CAPTURING", manifest_sha=None, capture_end=None
            )

    custom = Changed(deps.repo.store)
    assert _rebuild_reader(custom, run_id) is custom
    with pytest.raises(builder.AdmissionError, match="SNAPSHOT_REBUILD_MISMATCH"):
        rebuild((replace(deps, repo=custom), req, snap))
