"""Synthetic snapshot transport. Disk bytes are separate from display and revision data."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from random import Random

import pytest

from focus import demo_bootstrap
from focus.codec import strict_loads
from focus.data import dense_snapshot, fixture_gzip, fixture_store, snapshot_builder, snapshot_store
from focus.data.payloads import Payload, PayloadError, decode_gzip
from focus.data.plan_store import Plans
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from tests.unit.test_snapshot_replay import _replay, admitted

SCOPE = "DEMO"
RAW = b'{"value":"' + b"abc" * 8192 + b'"}'
SHA = sha256(RAW).hexdigest()
SLOT = "artifact:SNP-" + SHA


def _publish(store):
    with store.transaction(SLOT, snapshot_payload=RAW) as state:
        if not state:
            state.update(scope=SCOPE, fields={}, rows={})
        else:
            assert Snapshots(store)._fixture_raw(state, SHA) == RAW


def _path(store):
    return store._folder(SLOT) / (SHA + ".gz")


def _head(store):
    return strict_loads((store._folder(SLOT) / "HEAD").read_bytes())


@pytest.mark.parametrize("encoding", (None, dense_snapshot.NAME, dense_snapshot.SHARED))
def test_v1_v2_v3_admit_replay_and_legacy_reader_without_inline_gzip(
    encoding, tmp_path_factory, monkeypatch
):
    monkeypatch.setattr(fixture_gzip, "THRESHOLD", 1)
    if encoding:
        monkeypatch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
    if encoding == dense_snapshot.SHARED:
        monkeypatch.setattr(snapshot_builder, "_SHARED_JOBS", 1)
    monkeypatch.setattr(
        snapshot_store, "b64encode", lambda *_: pytest.fail("inline snapshot transport")
    )
    case = admitted.__wrapped__(tmp_path_factory)
    deps, _, snapshot = case
    raw, sid = snapshot.payload.raw, snapshot.id
    store = deps.repo.store
    assert dense_snapshot.wire_encoding(raw) == encoding
    slot = "artifact:" + sid
    record = store.get(slot)
    assert "gzip" not in record
    ref = record[fixture_gzip.TAG]
    assert ref["raw_sha"] == sid[4:] and ref["raw_bytes"] == len(raw)
    compressed = (store._folder(slot) / (sid[4:] + ".gz")).read_bytes()
    assert ref["sha"] == sha256(compressed).hexdigest() and ref["bytes"] == len(compressed)
    assert decode_gzip(compressed, sid[4:], max_bytes=len(raw)) == raw
    if encoding:
        revision = next(store._folder(slot).glob("*.json"))
        assert revision.stat().st_size < len(raw)
    # A deployment's current threshold cannot change an already sealed artifact.
    monkeypatch.setattr(fixture_gzip, "THRESHOLD", len(raw) + 1)
    assert Plans(store).read_snapshot(snapshot.scope, sid) == raw
    rebuilt = _replay(case, "verified")
    assert rebuilt.payload.raw == raw
    rows = snapshot_store.projections.projection_rows(rebuilt)
    manifest = snapshot_store.projections.projection_manifest(rows)
    assert deps.snapshots.insert_with_projections(rebuilt, rows, manifest) == sid
    assert store.revision_id(slot)[0] == 1


def test_metadata_scope_and_limit_checks_never_open_gzip(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    _publish(store)
    monkeypatch.setattr(fixture_gzip, "_verify", lambda *_: pytest.fail("unexpected gzip read"))
    sid = "SNP-" + SHA
    index = store.display_index(SLOT, SCOPE)
    assert "snapshot_gzip" not in str(index) and ".gz" not in str(index)
    assert store.get(SLOT)["scope"] == SCOPE and store.revision_id(SLOT)[0] == 1
    assert Snapshots(store).projection_counts(sid) == {}
    with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
        Plans(store).read_snapshot(SCOPE.lower(), sid)
    with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
        Snapshots(store).get_scoped(SCOPE.lower(), sid)
    with pytest.raises(PayloadError, match="PAYLOAD_TOO_LARGE"):
        Plans(store, max_payload_bytes=len(RAW) - 1).read_snapshot(SCOPE, sid)


@pytest.mark.parametrize("damage", ["removed", "symlink", "truncated", "append", "flip"])
def test_corrupt_sidecar_cannot_replay_or_survive_purge(tmp_path, damage):
    store = fixture_store.FixtureStore(tmp_path)
    _publish(store)
    path = _path(store)
    original = path.read_bytes()
    head = _head(store)
    if damage == "removed":
        path.unlink()
    elif damage == "symlink":
        shadow = tmp_path / "outside"
        path.rename(shadow)
        path.symlink_to(shadow)
    elif damage == "truncated":
        path.write_bytes(original[:-1])
    elif damage == "append":
        path.write_bytes(original + b"\x00")
    else:
        path.write_bytes(original[:-1] + bytes((original[-1] ^ 1,)))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        Plans(store).read_snapshot(SCOPE, "SNP-" + SHA)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"), store.transaction(SLOT) as state:
        state["retention"] = {"purged": True}
    assert _head(store) == head


def test_bad_descriptors_fail_closed_and_cannot_replace_payload(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    _publish(store)
    head = _head(store)
    state = store.get(SLOT)
    tag = fixture_gzip.TAG
    ref = state[tag]
    monkeypatch.setattr(fixture_gzip, "_verify", lambda *_: pytest.fail("opened an untrusted path"))
    for change in (
        {"sha": "../unsafe"},
        {"raw_sha": "0" * 64},
        {"raw_bytes": True},
        {"schema_version": True},
        {"bytes": -1},
        {"bytes": 1 << 40},
        {"extra": None},
    ):
        with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
            store.read_snapshot_gzip({tag: ref | change}, SHA, len(RAW))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store.read_snapshot_gzip({tag: ref, "gzip": "ambiguous"}, SHA, len(RAW))
    with pytest.raises(SqlError, match="FIXTURE_INVALID_DATA"), store.transaction(SLOT) as tx:
        tx[tag]["sha"] = "0" * 64
    with pytest.raises(SqlError, match="FIXTURE_INVALID_DATA"), store.transaction(SLOT) as tx:
        del tx[tag]
    assert _head(store) == head


def test_resealed_transport_rejects_trailing_members_overflow_and_digest_mismatch(tmp_path):
    store = fixture_store.FixtureStore(tmp_path)
    _publish(store)
    path, ref = _path(store), store.get(SLOT)[fixture_gzip.TAG]
    original = path.read_bytes()
    for compressed, update in (
        (original, {"sha": "0" * 64}),
        (original, {"raw_bytes": len(RAW) - 1}),
        (original, {"raw_bytes": len(RAW) + 1}),
        (original[:-1], {}),
        (original + original, {}),
        (original + b"\x00", {}),
        (Payload(RAW.replace(b"a", b"b")).payload_gzip, {}),
    ):
        path.write_bytes(compressed)
        altered = ref | {"bytes": len(compressed), "sha": sha256(compressed).hexdigest()} | update
        with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
            store.read_snapshot_gzip({fixture_gzip.TAG: altered}, SHA, len(RAW) + 1)


def test_atomic_interruption_recovery_and_marked_demo_rotation(tmp_path, monkeypatch):
    store = fixture_store.FixtureStore(tmp_path)
    (tmp_path / demo_bootstrap._MARKER).write_bytes(demo_bootstrap._TAG)

    def interrupted(raw):
        yield b"first block"
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(fixture_gzip, "_blocks", interrupted)
        with pytest.raises(SqlError, match="REPOSITORY_UNAVAILABLE"):
            _publish(store)
    assert not store._folder(SLOT).exists() and demo_bootstrap._owned(tmp_path)
    with (
        pytest.raises(SqlError, match="FIXTURE_CORRUPT"),
        store.transaction(SLOT, snapshot_payload=RAW + b"x") as tx,
    ):
        tx.update(scope=SCOPE, fields={})
    assert not store._folder(SLOT).exists() and demo_bootstrap._owned(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(_publish, (store, store)))
    assert _head(store)["version"] == 1
    assert demo_bootstrap._owned(tmp_path)
    _path(store).with_name("unexpected.gz").touch()
    assert not demo_bootstrap._owned(tmp_path)
    with store.transaction(SLOT) as tx:
        tx["retention"] = {"deleted": 0}
    assert _head(store)["version"] == 2
    assert Plans(store).read_snapshot(SCOPE, "SNP-" + SHA) == RAW


def test_inflation_never_requests_the_full_input_or_output(tmp_path, monkeypatch):
    original = fixture_gzip.zlib.decompressobj
    lengths = []

    class Checked:
        def __init__(self, **kwargs):
            self.decoder = original(**kwargs)

        def decompress(self, data, max_length):
            lengths.append((len(data), max_length))
            return self.decoder.decompress(data, max_length)

        def __getattr__(self, name):
            return getattr(self.decoder, name)

    monkeypatch.setattr(fixture_gzip.zlib, "decompressobj", Checked)
    monkeypatch.setattr(fixture_gzip, "_BLOCK", 4096)
    store = fixture_store.FixtureStore(tmp_path)
    for raw in (Random(2601027).randbytes(100_003), b"x" * 100_003):
        sid = "SNP-" + sha256(raw).hexdigest()
        with store.transaction("artifact:" + sid, snapshot_payload=raw) as state:
            state.update(scope=SCOPE, fields={})
        assert Plans(store).read_snapshot(SCOPE, sid) == raw
    assert max(size for size, _ in lengths) == 4096
    assert max(limit for _, limit in lengths) == 4096
    assert min(limit for _, limit in lengths) > 0


def test_foreign_scopes_and_other_artifact_types_cannot_follow_snapshot_references(
    tmp_path, monkeypatch
):
    store = fixture_store.FixtureStore(tmp_path)
    _publish(store)
    descriptor = store.get(SLOT)[fixture_gzip.TAG]
    monkeypatch.setattr(fixture_gzip, "_verify", lambda *_: pytest.fail("unscoped snapshot read"))
    with pytest.raises(SqlError, match="FIXTURE_INVALID_DATA"), store.transaction(SLOT) as tx:
        tx["scope"] = "foreign"
    for slot in ("publication:foreign", "artifact:CND-" + SHA):
        # Other documents can use unrelated keys with the same spelling.
        with store.transaction(slot) as doc:
            record = {"scope": "foreign", "sha": SHA, fixture_gzip.TAG: descriptor, "gzip": ""}
            if slot.startswith("publication:"):
                doc["stages"] = {"STG-" + SHA: record}
            else:
                doc.update(record)
    with pytest.raises(PayloadError, match="INVALID_GZIP"):
        Plans(store).read_stage("foreign", "STG-" + SHA)
    with pytest.raises(PayloadError, match="INVALID_GZIP"):
        Plans(store).read_candidate("foreign", "CND-" + SHA)
