"""Lossless, fail-closed snapshot framing, selective readback and historical replay."""

import zlib
from base64 import b64encode
from dataclasses import replace
from hashlib import sha256

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.data import snapshot_builder as builder
from focus.data import snapshot_store as store
from focus.data.sql import SqlError
from tests.unit.test_snapshot_replay import _replay, admitted
from tests.unit.test_snapshot_streaming import _document


def _wire(raw):
    return (
        dense.START
        + dense._pack(raw, 0)
        + (
            b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":2}'
            % (len(raw), sha256(raw).hexdigest().encode())
        )
    )


@pytest.mark.parametrize(("block", "read"), [(257, 11), (65536, 5), (1024, 512), (500000, 1024)])
def test_all_bytes_are_preserved_across_boundaries(monkeypatch, block, read):
    monkeypatch.setattr(dense, "_BLOCK", block)
    monkeypatch.setattr(dense, "_READ", read)
    doc = _document(50)
    doc["sections"]["economics"] = [None, False, 0, 7128243, -333, "0011", '\n"\\"', "-" + "a" * 64]
    raw = canonical_bytes(doc)
    wire = dense.encode(doc)
    assert canonical_bytes(strict_loads(wire)) == wire
    assert b"".join(dense.blocks(wire)) == raw
    assert dense.document(wire, keep={("sections",)}) == strict_loads(raw)
    assert dense.encode(doc, expected=wire, limit=len(wire)) is wire
    with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
        dense.encode(doc, limit=len(wire) - 1)
    for invalid in (wire + b"\n", wire[:-1], wire.replace(b'"offset":0', b'"offset":1', 1)):
        with pytest.raises(CodecError):
            dense.encode(doc, expected=invalid)
        with pytest.raises(CodecError):
            dense.document(invalid, keep=set())


def test_ordered_map_and_array_batches_including_empty_containers(monkeypatch):
    monkeypatch.setattr(dense, "_BATCH", 3)
    doc = _document(7)
    items = doc["sections"]
    items["quality"] = {"phases": list(range(8)), "ignored": [777], "inspections": {"triggers": {}}}
    items["graph"] = {"edges": [], "rework_links": [1], "job_edges": {"attributes": [1, 2, 3]}}
    items["pools"] = {"book": {"member_rows": [[1], [2], [3]], "other": True}}
    items["incumbent"] = {"FORECAST": None, "EXECUTABLE": None}
    received = {}

    class Batch:
        paths = frozenset(
            ("sections", *k.split("."))
            for k in (
                "metadata",
                "quality.phases",
                "quality.inspections.triggers",
                "graph.edges",
                "pools.book.member_rows",
            )
        )

        def __call__(self, path, group):
            assert len(group) <= 3
            received.setdefault(".".join(path[1:]), []).append(group)

    keep = {("sections", "incumbent"), ("sections", "pools", "book")}
    body = dense.document(dense.encode(doc), keep=keep, batch=Batch())
    assert received["quality.phases"] == [[0, 1, 2], [3, 4, 5], [6, 7]]
    assert received["pools.book.member_rows"] == [[[1], [2], [3]]]
    assert received["quality.inspections.triggers"] == [{}]
    assert received["graph.edges"] == [[]]
    assert [key for rows in received["metadata"] for key in rows] == sorted(items["metadata"])
    sections = body["sections"]
    assert "ignored" not in sections["quality"]
    assert "rework_links" not in sections["graph"]
    assert sections["incumbent"] == items["incumbent"]
    assert sections["pools"]["book"] == {"member_rows": [], "other": True}
    assert len(body["census"]["jobs"]) == 7


@pytest.mark.parametrize(
    "raw",
    [
        b'{"j":0, "k":0}',
        b'{"a":{ "r":0}}',
        b'{"a":-0}',
        b'{"a":true}{}',
        b'{"a":1,"a":2}',
        b'{"x":0,"a":0}',
        b'{"a":1,}',
        b'{"a":1.0}',
        b'{"a":"\\u0041"}',
        b'{"a":"\\ud800"}',
        b'{"a":"\xf0"}',
        b'{"a":NaN}',
        b'{"a":',
        b'{"sections":{"x":{"unused":[{"a":2,"a":3}]}}}',
        b'{"sections":{"x":{"unused":{"c":1,"a":2}}}}',
    ],
)
def test_resealed_noncanonical_bytes_rejected_even_in_unused_sections(raw):
    with pytest.raises(CodecError):
        dense.document(_wire(raw), keep=set())


def test_reject_reordered_repeated_shortened_and_resealed_frames(monkeypatch):
    monkeypatch.setattr(dense, "_BLOCK", 1024)
    packet = strict_loads(dense.encode(_document(40)))
    pieces = packet["frames"]
    assert len(pieces) > 2
    for invalid in (pieces[::-1], pieces + pieces[-1:], pieces[1:], pieces[:-1], []):
        with pytest.raises(CodecError):
            dense.document(canonical_bytes(dict(packet, frames=invalid)), keep=set())
    for bad in ({"raw_sha256": "0" * 64}, {"schema_version": 1}, {"raw_bytes": True}, {"extra": 0}):
        with pytest.raises(CodecError):
            dense.document(canonical_bytes(dict(packet, **bad)), keep=set())


def test_invalid_references_expansion_bombs_and_changed_payload(monkeypatch):
    raw = b'{"id":"' + b"a" * 64 + b'"}'
    packet = strict_loads(_wire(raw))
    (frame,) = packet["frames"]
    for invalid in (
        b'{"id":"\xff\x01\x00\x00"}',
        b'{"id":"\xff\x00',
        b'{"id":\xff\x00\x00\x00"}',
        b"x" * 50000,
        raw,
    ):
        bad = dict(frame, packed=b64encode(zlib.compress(invalid, 1)).decode())
        with pytest.raises(CodecError):
            dense.document(canonical_bytes(dict(packet, frames=[bad])), keep=set())
    for update in (
        {"dictionary": ""},
        {"dictionary": "ZZ=="},
        {"raw_sha256": "1" * 64},
        {"dictionary": b64encode(b"a" * 64).decode()},
        {"packed": "eA=="},
        {"raw_bytes": 0},
        {"raw_bytes": 999999999},
    ):
        with pytest.raises(CodecError):
            dense.document(canonical_bytes(dict(packet, frames=[dict(frame, **update)])), keep=set())
    monkeypatch.setattr(dense, "_MAX_LOGICAL", len(raw) - 1)
    with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
        dense.document(_wire(raw), keep=set())
    with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
        dense.encode(strict_loads(raw))


def test_unexpected_format_does_not_fall_back():
    for marker in (None, 2, True, "v1", "focus-digest-4"):
        with pytest.raises(CodecError):
            dense.encoding({"encoding": marker})
    assert dense.encoding({}) is None
    assert dense.encoding({"encoding": dense.NAME}) == dense.NAME
    assert dense.encoding({"encoding": dense.SHARED}) == dense.SHARED


def test_legacy_identity_survives_lower_threshold(admitted, monkeypatch):
    monkeypatch.setattr(builder, "_DENSE_JOBS", 1)
    for method in ("scoped", "run", "verified"):
        assert _replay(admitted, method).payload.raw == admitted[2].payload.raw


def test_dense_promotion_store_and_replay_bind_the_encoding(tmp_path_factory, monkeypatch):
    monkeypatch.setattr(builder, "_DENSE_JOBS", 1)
    case = admitted.__wrapped__(tmp_path_factory)
    deps, _, snapshot = case
    assert snapshot.payload.raw.startswith(dense.START)
    seal = store._seal(deps.repo, deps.repo.read_run(snapshot.source_run_id))
    assert seal.encoding == dense.NAME
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        store._validate(snapshot, replace(seal, encoding=None), seal.projection_sha)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        store._validate(snapshot, seal, "e" * 64)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        store._validate(replace(snapshot, counts={}), seal, seal.projection_sha)
    monkeypatch.setattr(builder, "_DENSE_JOBS", 10**6)
    for method in ("scoped", "run", "verified"):
        rebuilt = _replay(case, method)
        assert rebuilt.payload.raw == snapshot.payload.raw
        assert rebuilt.source_manifest_sha == seal.run.manifest_sha
