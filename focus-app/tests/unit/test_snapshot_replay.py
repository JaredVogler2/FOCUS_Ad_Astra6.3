"""V1 replay is an exact independent reconstruction, never a trusted payload shortcut."""

from base64 import b64encode
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data import snapshot_builder as builder
from focus.data import snapshot_store as store
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.policy import load_policy_set
from tests.unit.test_snapshot_streaming import _document


@pytest.fixture(scope="module")
def admitted(tmp_path_factory):
    cfg = load_settings({"FOCUS_ROLE": "app"})
    fixture = FixtureStore(tmp_path_factory.mktemp("snapshot-replay"))
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(fixture, clock=FIXTURE_CLOCK), store.Snapshots(fixture)
    )
    req = AcquireRequest(
        "FIXTURE", cfg.scope_key, datetime(2026, 10, 26, 10, tzinfo=UTC), "exact-replay"
    )
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED"
    stored = deps.snapshots.get_scoped(cfg.scope_key, result.snapshot_id)
    return deps, req, stored


def _replay(admitted, path="scoped", *, scope=None, repo=None):
    deps, req, stored = admitted
    scope = stored.scope if scope is None else scope
    repo = repo or deps.snapshots
    args = {"policies": deps.policy_set, "settings": replace(deps.settings, scope_key=scope)}
    if path == "run":
        return repo.replay_run(scope, stored.source_run_id, deps.repo, **args)
    if path == "verified":
        return repo.replay_verified(stored.source_run_id, deps.repo, req.code_ref, **args)
    return repo.replay_scoped(scope, stored.id, deps.repo, **args)


@pytest.mark.parametrize("path", ["scoped", "run", "verified"])
def test_reconstruct_once_without_decoding_stored_document(admitted, path, monkeypatch):
    deps, _, snapshot = admitted
    reads = []
    get = deps.repo.store.get

    def counted(identity):
        reads.append(identity)
        return get(identity)

    def no_snapshot_parse(raw):
        assert raw != snapshot.payload.raw
        return strict_loads(raw)

    monkeypatch.setattr(deps.repo.store, "get", counted)
    monkeypatch.setattr(store, "strict_loads", no_snapshot_parse)
    rebuilt = _replay(admitted, path)
    assert rebuilt.payload == snapshot.payload
    assert reads.count("artifact:" + snapshot.id) == 1
    assert rebuilt.counts == snapshot.counts
    assert rebuilt.source_manifest_sha == deps.repo.read_run(snapshot.source_run_id).manifest_sha


@pytest.mark.parametrize("path", ["scoped", "run", "verified"])
def test_replay_wrong_scope_never_inflates_or_reads_capture_rows(admitted, path, monkeypatch):
    deps, _, snapshot = admitted

    def forbid(*args, **kwargs):
        pytest.fail("scope must precede data or payload retrieval")

    monkeypatch.setattr(store.Snapshots, "_inflate", forbid)
    monkeypatch.setattr(deps.repo, "read_datasets", forbid)
    for scope in (snapshot.scope.swapcase(), snapshot.scope + " ", ""):
        if path == "run":
            assert _replay(admitted, path, scope=scope) is None
        else:
            with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
                _replay(admitted, path, scope=scope)


@pytest.mark.parametrize(
    "key,value,code",
    [
        ("ProjectionManifestSha", "0" * 64, "PROJECTION_READBACK_MISMATCH"),
        ("CensusJobs", 1, "SNAPSHOT_REBUILD_MISMATCH"),
        ("BlockedJobs", False, "SNAPSHOT_REBUILD_MISMATCH"),
        ("PolicyId", "POL-" + "1" * 64, "SNAPSHOT_REBUILD_MISMATCH"),
        ("Namespace", "SCENARIO", "SNAPSHOT_REBUILD_MISMATCH"),
    ],
)
def test_replay_detects_tampered_storage_metadata(admitted, monkeypatch, key, value, code):
    deps, _, snapshot = admitted
    get = deps.repo.store.get

    def changed(identity):
        state = get(identity)
        if identity == "artifact:" + snapshot.id:
            state["fields"][key] = value
        return state

    monkeypatch.setattr(deps.repo.store, "get", changed)
    with pytest.raises(SqlError, match=code):
        _replay(admitted)


def test_replay_preserves_projection_verification_and_payload_limit(admitted, monkeypatch):
    deps, _, snapshot = admitted
    small = store.Snapshots(deps.repo.store, max_payload_bytes=len(snapshot.payload.raw) - 1)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        _replay(admitted, repo=small)
    get = deps.repo.store.get

    def changed(identity):
        state = get(identity)
        if identity == "artifact:" + snapshot.id:
            state["rows"]["focus.SnapshotJob"].pop()
        return state

    monkeypatch.setattr(deps.repo.store, "get", changed)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        _replay(admitted, "verified")


def test_replay_rejects_resealed_noncanonical_document(admitted, monkeypatch):
    deps, _, snapshot = admitted
    changed = Payload(snapshot.payload.raw + b" ")
    sid = "SNP-" + changed.content_sha
    get = deps.repo.store.get

    def resealed(identity):
        if identity == "artifact:" + sid:
            state = get("artifact:" + snapshot.id)
            state["gzip"] = b64encode(changed.payload_gzip).decode("ascii")
            return state
        state = get(identity)
        if identity == "source:" + snapshot.source_run_id:
            state["manifest"]["snapshot"]["content_sha"] = changed.content_sha
            state["run"]["manifest_sha"] = sha256(canonical_bytes(state["manifest"])).hexdigest()
        return state

    monkeypatch.setattr(deps.repo.store, "get", resealed)
    for path in ("scoped", "run"):
        with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _replay((deps, admitted[1], replace(snapshot, id=sid)), path)


def test_replay_requires_exact_same_source_metadata(admitted, monkeypatch):
    deps, _, snapshot = admitted
    read = deps.repo.read_run

    def swapped(identity):
        run = read(identity)
        return replace(run, datasets=run.datasets[:-1])

    monkeypatch.setattr(deps.repo, "read_run", swapped)
    with pytest.raises(builder.AdmissionError, match="SNAPSHOT_REBUILD_MISMATCH"):
        _replay(admitted)
    assert deps.snapshots.get(snapshot.id) == snapshot


def test_streaming_replay_compares_through_eof_and_reuses_immutable_bytes():
    document = _document(4100)
    raw = builder._snapshot_payload(document).raw
    assert len(raw) > 1 << 20
    assert builder._snapshot_payload(document, expected_raw=raw).raw is raw
    for invalid in (raw[:-1], raw + b" ", raw[:-1] + b"]", bytearray(raw)):
        with pytest.raises(builder.AdmissionError, match="SNAPSHOT_REBUILD_MISMATCH"):
            builder._snapshot_payload(document, expected_raw=invalid)
    with pytest.raises(builder.AdmissionError, match="PAYLOAD_TOO_LARGE"):
        builder._snapshot_payload(document, expected_raw=raw, max_bytes=len(raw) - 1)
