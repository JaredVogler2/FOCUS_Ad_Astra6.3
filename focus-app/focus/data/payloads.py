"""SQL transport for exact bytes. Only the uncompressed bytes determine ContentSha."""

import gzip
import sys
import zlib
from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from hashlib import sha256
from typing import Any

from focus.codec import canonical_bytes, decode_canonical, require_hashes

# Large snapshots and plans spend less CPU at level 3 (evidence/15/storage).
# This threshold selects the transport only. All limits and hashes use raw bytes.
_LARGE_PAYLOAD_BYTES = 1 << 20


class PayloadError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _require_bytes(data: bytes) -> None:
    if type(data) is not bytes:
        raise PayloadError("PAYLOAD_BYTES_REQUIRED")


@dataclass(frozen=True, slots=True)
class Payload:
    """Wrap already serialized bytes, including exact CSV and JSON Lines captures.

    Use encode_payload for a JSON value. Compute only the transport requested
    by the procedure, without retaining additional copies of a large snapshot.
    """

    raw: bytes = field(repr=False)
    content_sha: str = field(init=False)
    # Keep the exact immutable object bound to its digest. No extra copy, no
    # global cache, and no cross-request trust of an externally supplied SHA.
    _binding: tuple[bytes, str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _require_bytes(self.raw)
        digest = sha256(self.raw).hexdigest()
        object.__setattr__(self, "content_sha", digest)
        object.__setattr__(self, "_binding", (self.raw, digest))

    @property
    def payload_b64(self) -> str:
        return b64encode(self.raw).decode("ascii")

    @property
    def payload_gzip(self) -> bytes:
        if len(self.raw) >= _LARGE_PAYLOAD_BYTES:
            return gzip.compress(self.raw, compresslevel=3, mtime=0)
        return gzip.compress(self.raw, mtime=0)


def payload_digest(payload: Payload) -> str:
    """Reuse only the digest computed here from this very bytes object.

    Readback, decoding and source/plan comparisons remain independent. Unknown
    wrapper types or a changed byte reference must take the full hashing path.
    """
    raw = payload.raw
    if type(payload) is Payload and payload._binding[0] is raw:
        return payload._binding[1]
    return sha256(raw).hexdigest()


def encode_payload(value: object) -> Payload:
    return Payload(canonical_bytes(value))


def _verify(raw: bytes, expected_sha: str) -> bytes:
    require_hashes(expected_sha)
    if sha256(raw).hexdigest() != expected_sha:
        raise PayloadError("PAYLOAD_SHA_MISMATCH")
    return raw


def decode_payload(raw: bytes, expected_sha: str, schema: Any = object) -> Any:
    """Verify before decoding and reject alternative spellings of the same JSON."""
    _require_bytes(raw)
    value = decode_canonical(_verify(raw, expected_sha), schema)
    if canonical_bytes(value) != raw:
        raise PayloadError("NONCANONICAL_PAYLOAD")
    return value


def _check_limit(max_bytes: int) -> None:
    # The caller supplies a trusted limit. Reserve one byte for overflow detection.
    if type(max_bytes) is not int or not 0 <= max_bytes < sys.maxsize:
        raise PayloadError("INVALID_PAYLOAD_LIMIT")


def decode_base64(text: str, expected_sha: str, *, max_bytes: int) -> bytes:
    """Require padded standard base64 and verify the exact decoded bytes."""
    _check_limit(max_bytes)
    if not isinstance(text, str):
        raise PayloadError("INVALID_BASE64")
    if len(text) > 4 * ((max_bytes + 2) // 3):
        raise PayloadError("PAYLOAD_TOO_LARGE")
    try:
        raw = b64decode(text, validate=True)
    except ValueError:
        raise PayloadError("INVALID_BASE64") from None
    if len(raw) > max_bytes:
        raise PayloadError("PAYLOAD_TOO_LARGE")
    # validate=True permits nonzero unused pad bits in the final quartet.
    if b64encode(raw).decode("ascii") != text:
        raise PayloadError("INVALID_BASE64")
    return _verify(raw, expected_sha)


def _inflate(data: bytes, max_bytes: int) -> bytes:
    """Accept one complete gzip member, including its CRC and length trailer."""
    _require_bytes(data)
    _check_limit(max_bytes)
    stream = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
    try:
        raw = stream.decompress(data, max_bytes + 1)
    except zlib.error:
        raise PayloadError("INVALID_GZIP") from None
    if len(raw) > max_bytes:
        raise PayloadError("PAYLOAD_TOO_LARGE")
    if not stream.eof or stream.unused_data or stream.unconsumed_tail:
        raise PayloadError("INVALID_GZIP")
    return raw


def decode_gzip(data: bytes, expected_sha: str, *, max_bytes: int) -> bytes:
    return _verify(_inflate(data, max_bytes), expected_sha)


def verify_readback(data: bytes, expected_raw: bytes) -> bytes:
    """Stage 19 compares the readback directly to the bytes validated before staging."""
    _require_bytes(expected_raw)
    try:
        raw = _inflate(data, len(expected_raw))
    except PayloadError as exc:
        if exc.code != "PAYLOAD_TOO_LARGE":
            raise
        raise PayloadError("READBACK_BYTES_DIFFER") from None
    if raw != expected_raw:
        raise PayloadError("READBACK_BYTES_DIFFER")
    return raw
