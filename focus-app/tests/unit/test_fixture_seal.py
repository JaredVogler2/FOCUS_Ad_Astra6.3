"""One fresh fixture run revision per seal lookup. Rebuilds retain independent reads."""

from dataclasses import replace
from hashlib import sha256
from unittest.mock import Mock

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import snapshot_store
from focus.data.fixture_store import FixtureStore
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import digest_id
from tests.unit.test_snapshot_replay import _replay
from tests.unit.test_snapshot_replay import admitted as replay_fixture
from tests.unit.test_snapshot_store import sealed as sealed_fixture


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    return replay_fixture.__wrapped__(tmp_path_factory)


def test_insert_and_committed_reads_use_fresh_revisions_each_time(tmp_path, monkeypatch):
    store, (snap, rows, manifest) = sealed_fixture.__wrapped__(tmp_path, monkeypatch)
    repo = snapshot_store.Snapshots(store)
    original = store.get
    slot = "source:" + snap.source_run_id
    seen = []

    def counted(key):
        seen.append(key)
        return original(key)

    monkeypatch.setattr(store, "get", counted)
    assert repo.insert_with_projections(snap, rows, manifest) == snap.id
    assert seen.count(slot) == 1
    seen.clear()
    assert repo.for_run(snap.source_run_id).payload == snap.payload
    assert seen == [slot, "artifact:" + snap.id]
    seen.clear()
    assert repo.get_scoped(snap.scope, snap.id).payload == snap.payload
    assert seen == ["artifact:" + snap.id, slot]
    seen.clear()
    repo.verify(snap.id, manifest)
    assert seen == ["artifact:" + snap.id]


@pytest.fixture
def revision(admitted, tmp_path):
    deps, _, snap = admitted
    store = FixtureStore(tmp_path)
    slot = "source:" + snap.source_run_id
    with store.transaction(slot) as state:
        state.update(deps.repo.store.get(slot))
    return Sources(store), snap, slot


def test_new_head_cannot_mix_run_and_evidence_during_lookup(revision, monkeypatch):
    sources, snap, slot = revision
    run_id = snap.source_run_id
    expected = sources.read_run(run_id), sources.read_evidence(run_id)
    original = sources.store.get

    def publish_new_head(key):
        old = original(key)
        with sources.store.transaction(slot) as newer:
            newer["manifest"]["snapshot"]["content_sha"] = "1" * 64
            newer["run"]["manifest_sha"] = sha256(canonical_bytes(newer["manifest"])).hexdigest()
        return old

    with monkeypatch.context() as m:
        m.setattr(sources.store, "get", publish_new_head)
        assert sources.read_for_seal(run_id) == expected
    fresh = snapshot_store._seal(sources, run_id)
    assert fresh.content_sha == "1" * 64
    assert fresh.run.manifest_sha != expected[0].manifest_sha
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        snapshot_store._seal(sources, expected[0])


def test_outer_digest_and_manifest_digest_still_checked(revision):
    sources, snap, slot = revision
    run_id = snap.source_run_id
    assert snapshot_store._seal(sources, run_id).content_sha == snap.content_sha
    with sources.store.transaction(slot) as state:
        state["manifest"]["code_ref"] = "not-the-old-code-reference"
    for check in (sources.read_evidence, sources.read_for_seal):
        with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
            check(run_id)
    with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
        snapshot_store._seal(sources, run_id)
    folder = sources.store._folder(slot)
    head = strict_loads((folder / "HEAD").read_bytes())
    path = folder / (head["sha"] + ".json")
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        snapshot_store._seal(sources, run_id)


def test_foreign_run_cannot_redirect_lookup_in_another_valid_revision(revision):
    sources, snap, _ = revision
    foreign = digest_id("RUN", (snap.scope, "foreign"))
    raw = sources.store.get("source:" + snap.source_run_id)
    with sources.store.transaction("source:" + foreign) as state:
        state.update(raw)
    with pytest.raises(SqlError, match="SOURCE_RUN_NOT_FOUND"):
        snapshot_store._seal(sources, foreign)


def test_scope_and_incomplete_checks_still_precede_manifest_open(revision):
    sources, snap, slot = revision
    run_id = snap.source_run_id
    with sources.store.transaction(slot) as state:
        state["manifest"]["corrupted"] = True
    assert sources.read_for_seal(run_id, scope=snap.scope + " ") is None
    with sources.store.transaction(slot) as state:
        state["run"].update(status="CAPTURING", capture_end=None, manifest_sha=None)
    assert snapshot_store.Snapshots(sources.store).for_run(run_id) is None
    with pytest.raises(SqlError, match="MANIFEST_HASH_MISMATCH"):
        snapshot_store._seal(sources, run_id)


def test_ordinary_public_calls_and_rebuild_do_not_reuse_a_previous_header(admitted, monkeypatch):
    deps, _, snap = admitted
    calls = []
    read = deps.repo.read_evidence

    def checked(run_id):
        calls.append(run_id)
        return read(run_id)

    monkeypatch.setattr(deps.repo, "read_evidence", checked)
    assert _replay(admitted, "verified").payload == snap.payload
    assert calls == [snap.source_run_id]


def test_sql_seal_uses_the_existing_separate_reads(admitted):
    deps, _, snap = admitted
    run = deps.repo.read_run(snap.source_run_id)
    evidence = deps.repo.read_evidence(run.id)
    sql = Sources(Mock())
    sql.read_run = Mock(return_value=run)
    sql.read_evidence = Mock(return_value=evidence)
    assert snapshot_store._seal(sql, run.id).content_sha == snap.content_sha
    sql.read_run.assert_called_once_with(run.id)
    sql.read_evidence.assert_called_once_with(run.id)
    sql.read_evidence.reset_mock()
    sql.read_run.return_value = replace(run, status="REJECTED")
    assert snapshot_store._seal(sql, run.id, optional=True) is None
    sql.read_evidence.assert_not_called()
