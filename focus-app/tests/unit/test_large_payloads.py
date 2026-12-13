"""Large snapshot and plan transport must preserve exact, bounded payloads."""

import gzip
from hashlib import sha256

import pytest

from focus.data.payloads import (
    Payload,
    PayloadError,
    decode_gzip,
    decode_payload,
    encode_payload,
    verify_readback,
)


@pytest.mark.parametrize("size", [(1 << 20) - 1, 1 << 20, (1 << 20) + 1])
def test_gzip_level_switches_only_at_one_mib(size):
    raw = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
    blob = Payload(raw).payload_gzip
    if size < 1 << 20:
        assert blob == gzip.compress(raw, mtime=0)
    else:
        assert blob == gzip.compress(raw, compresslevel=3, mtime=0)
    assert blob[4:8] == bytes(4)
    assert blob == Payload(raw).payload_gzip
    assert verify_readback(blob, raw) == raw


def test_large_canonical_payload_replays_old_and_new_gzip_with_identical_digest():
    # Cross the threshold in UTF-8 bytes, even though the character count is lower.
    value = "航" * 350_000
    expected = ('"' + value + '"').encode()
    digest = sha256(expected).hexdigest()
    payload = encode_payload(value)
    assert payload.raw == expected
    assert payload.content_sha == digest
    assert payload.payload_gzip == gzip.compress(expected, compresslevel=3, mtime=0)
    for blob in (payload.payload_gzip, gzip.compress(expected, compresslevel=9, mtime=0)):
        raw = decode_gzip(blob, digest, max_bytes=len(expected))
        assert decode_payload(raw, digest, str) == value
        assert verify_readback(blob, expected) == expected
        with pytest.raises(PayloadError, match="PAYLOAD_TOO_LARGE"):
            decode_gzip(blob, digest, max_bytes=len(expected) - 1)
        with pytest.raises(PayloadError, match="PAYLOAD_SHA_MISMATCH"):
            decode_gzip(blob, sha256(blob).hexdigest(), max_bytes=len(expected))


def test_large_gzip_rejects_corruption_trailing_members_and_different_readback():
    payload = Payload(b"F" * (1 << 20))
    blob = payload.payload_gzip
    damaged_crc = blob[:-8] + bytes([blob[-8] ^ 1]) + blob[-7:]
    for bad in (damaged_crc, blob[:-1], blob + blob):
        with pytest.raises(PayloadError, match="INVALID_GZIP"):
            decode_gzip(bad, payload.content_sha, max_bytes=len(payload.raw))
    with pytest.raises(PayloadError, match="READBACK_BYTES_DIFFER"):
        verify_readback(blob, payload.raw[:-1] + b"G")


def test_digest_reuse_is_local_to_the_exact_immutable_bytes(monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    from focus.data import payloads

    seen = []

    def measured(raw):
        seen.append(id(raw))
        return sha256(raw)

    monkeypatch.setattr(payloads, "sha256", measured)
    payload = Payload(b"immutable" * 1000)
    original = payload.content_sha
    assert payload._binding[0] is payload.raw
    for _ in range(10):
        assert payloads.payload_digest(payload) == original
    assert seen == [id(payload.raw)]
    new = replace(payload, raw=payload.raw + b" ")
    object.__setattr__(new, "content_sha", original)
    assert payloads.payload_digest(new) != new.content_sha
    assert len(seen) == 2
    object.__setattr__(payload, "raw", new.raw)
    assert payloads.payload_digest(payload) != payload.content_sha
    forged = SimpleNamespace(raw=new.raw, _binding=(new.raw, original), content_sha=original)
    assert payloads.payload_digest(forged) != original
    assert seen[2:] == [id(new.raw)] * 2
