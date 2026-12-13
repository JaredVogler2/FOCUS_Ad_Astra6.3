"""V3 is bounded, lossless across prefix collisions and bound by the seal."""

from base64 import b64decode, b64encode
from dataclasses import replace

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.data import digest_window as window
from focus.data import snapshot_builder as builder
from focus.data import snapshot_store as store
from focus.data.sql import SqlError
from tests.unit.test_snapshot_replay import _replay, admitted


def test_window_checks_every_byte_and_replaces_on_collision():
    first = bytes(32)
    other = b"\x00\x00\x03" + bytes(29)
    last = b"\xff" * 32
    raw = first + first + other + first + last + last
    packed = window.DigestWindow().pack(raw)
    assert (
        packed == b"\0" + first + b"\x80\0\0\0" + other + b"\0" + first + b"\0" + last + b"\xbf\xff\xff"
    )
    assert window.DigestWindow().unpack(packed, 6) == raw
    with pytest.raises(CodecError):
        window.DigestWindow().unpack(packed, 5)


@pytest.mark.parametrize(
    "raw", [b"\x80\0\0", b"\x80", b"\xbf\xff", b"\xc0\0\0", b"\x01\0\0", bytes(32), bytes(66)]
)
def test_malformed_nonminimal_and_forward_window_entries(raw):
    with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
        window.DigestWindow().unpack(raw, 10)


def test_shared_full_stream_detects_wrong_marker_and_forged_late_references(monkeypatch):
    monkeypatch.setattr(dense, "_BLOCK", 512)
    value = {"key": [f"ID-{(idx % 3) << 240:064x}" for idx in range(600)]}
    raw = canonical_bytes(value)
    wire = dense.encode(value, shared=True)
    old = dense.encode(value)
    assert len(wire) < len(old)
    assert b"".join(dense.blocks(wire)) == raw
    assert dense.encode(value, shared=True, expected=wire) is wire
    packet = strict_loads(wire)
    assert canonical_bytes(packet) == wire
    rows = packet["frames"]
    assert len(rows) > 10
    reference = b64decode(rows[2]["dictionary"])
    assert reference[0] >= 128

    def corrupt(encoded):
        return canonical_bytes(
            dict(
                packet,
                frames=rows[:2] + [dict(rows[2], dictionary=b64encode(encoded).decode())] + rows[3:],
            )
        )

    for invalid in (
        old.replace(dense.START, dense.SHARED_START),
        wire.replace(dense.SHARED_START, dense.START),
        wire.replace(b'"schema_version":3', b'"schema_version":2'),
        corrupt(reference[:-1]),
        corrupt(b"\xbf\xff\xff" + reference[3:]),
    ):
        with pytest.raises(CodecError):
            list(dense.blocks(invalid))
    with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
        dense.encode(value, shared=True, limit=len(wire) - 1)
    with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
        dense.encode(value, shared=True, expected=old)


def test_legacy_v2_and_v3_keep_distinct_identity_across_threshold_changes(
    monkeypatch, tmp_path_factory
):
    monkeypatch.setattr(builder, "_DENSE_JOBS", 1)
    monkeypatch.setattr(builder, "_SHARED_JOBS", 1)
    monkeypatch.setattr(dense, "_BLOCK", 65536)
    case = admitted.__wrapped__(tmp_path_factory)
    deps, _, snapshot = case
    seal = store._seal(deps.repo, deps.repo.read_run(snapshot.source_run_id))
    assert seal.encoding == dense.SHARED
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        store._validate(snapshot, replace(seal, encoding=dense.NAME), seal.projection_sha)
    monkeypatch.setattr(builder, "_SHARED_JOBS", 10**7)
    for method in ("scoped", "run", "verified"):
        assert _replay(case, method).payload.raw == snapshot.payload.raw
    case = admitted.__wrapped__(tmp_path_factory)
    assert dense.wire_encoding(case[2].payload.raw) == dense.NAME
    monkeypatch.setattr(builder, "_SHARED_JOBS", 1)
    assert _replay(case, "verified").payload.raw == case[2].payload.raw
