"""Byte-level transport tests. Database procedure parity belongs to the SQL integration suite."""

import gzip
import sys
import zlib
from base64 import b64decode
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256

import pytest

from focus.codec import CodecError
from focus.data.payloads import (
    Payload,
    PayloadError,
    decode_base64,
    decode_gzip,
    decode_payload,
    encode_payload,
    verify_readback,
)


@dataclass(frozen=True)
class Example:
    line: int
    label: str
    rate: Decimal
    share: Fraction


def test_payload_bytes_survive_round_trip():
    source = Example(1301, "Montreal · Montréal ✈", Decimal("58282.4300"), Fraction(2, 3))
    payload = encode_payload(source)
    raw = '{"label":"Montreal · Montréal ✈","line":1301,"rate":"58282.4300","share":{"den":3,"num":2}}'.encode()
    assert payload.raw == raw
    assert payload.content_sha == "b6960014449b156f08adc80502647ecc48d6bc7ae129b516d0861a46cbedb7d7"
    assert source.label not in repr(payload)
    assert gzip.decompress(payload.payload_gzip) == b64decode(payload.payload_b64) == raw
    assert decode_base64(payload.payload_b64, payload.content_sha, max_bytes=len(raw)) == raw
    assert decode_gzip(payload.payload_gzip, payload.content_sha, max_bytes=len(raw)) == raw
    assert verify_readback(payload.payload_gzip, raw) == raw
    assert decode_payload(raw, payload.content_sha, Example) == source


def test_mapping_order_does_not_change_wire_bytes():
    first = encode_payload({"z": {"b": False, "a": None}, "a": [1, 2]})
    second = encode_payload({"a": [1, 2], "z": {"a": None, "b": False}})
    assert first == second
    assert first.payload_b64 == second.payload_b64
    assert first.payload_gzip == second.payload_gzip == gzip.compress(first.raw, mtime=0)
    assert first.payload_gzip[4:8] == bytes(4)
    assert decode_payload(first.raw, first.content_sha)["a"] == (1, 2)


@pytest.mark.parametrize("raw", [b"", b"\xef\xbb\xbfA,B\r\n", b'{"line":1}\n{"line":2}\n'])
def test_binary_transport_preserves_empty_captures_bom_and_newlines(raw):
    data = Payload(raw)
    assert decode_gzip(data.payload_gzip, data.content_sha, max_bytes=len(raw)) == raw
    assert decode_base64(data.payload_b64, data.content_sha, max_bytes=len(raw)) == raw


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (b'{"x":1,"x":1}', "DUPLICATE_JSON_KEY"),
        (b'{"x":1.0}', "FLOAT_NOT_ALLOWED"),
        (b'{"x":NaN}', "NONFINITE_NUMBER"),
        (b'"\xff"', "INVALID_JSON"),
        ('{"x":1}'.encode("utf-16-le"), "INVALID_JSON"),
        (b'{"x": 1}', "NONCANONICAL_PAYLOAD"),
        (b'{"z":1,"a":2}', "NONCANONICAL_PAYLOAD"),
        (b'"\\u00e9"', "NONCANONICAL_PAYLOAD"),
    ],
)
def test_verified_digest_does_not_excuse_invalid_json(raw, code):
    with pytest.raises((CodecError, PayloadError)) as caught:
        decode_payload(raw, sha256(raw).hexdigest())
    assert caught.value.code == code


def test_verify_before_decode_and_validate_schema():
    with pytest.raises(PayloadError, match="PAYLOAD_SHA_MISMATCH"):
        decode_payload(b"not JSON", "0" * 64)
    with pytest.raises(CodecError, match="INVALID_SHA256"):
        decode_payload(b"{}", "x")
    data = encode_payload({"line": 1301, "unexpected": True})
    with pytest.raises(CodecError, match="UNKNOWN_FIELD"):
        decode_payload(data.raw, data.content_sha, Example)
    with pytest.raises(PayloadError, match="PAYLOAD_BYTES_REQUIRED"):
        Payload(bytearray(data.raw))


def test_transport_digest_always_covers_raw_bytes():
    data = encode_payload({"line": 1301})
    with pytest.raises(PayloadError, match="PAYLOAD_SHA_MISMATCH"):
        decode_gzip(data.payload_gzip, sha256(data.payload_gzip).hexdigest(), max_bytes=len(data.raw))
    with pytest.raises(PayloadError, match="PAYLOAD_SHA_MISMATCH"):
        decode_base64(
            data.payload_b64, sha256(data.payload_b64.encode()).hexdigest(), max_bytes=len(data.raw)
        )


@pytest.mark.parametrize("text", ["e30", "e30=\n", "e30==", "!e30=", "e31=", "é30="])
def test_base64_rejects_alternative_spelling_and_non_ascii(text):
    with pytest.raises(PayloadError, match="INVALID_BASE64"):
        decode_base64(text, sha256(b"{}").hexdigest(), max_bytes=32)


def test_corrupt_truncated_or_concatenated_gzip_rejected():
    data = encode_payload({"id": 7})
    blob = data.payload_gzip
    crc_damage = blob[:-8] + bytes([blob[-8] ^ 1]) + blob[-7:]
    for bad in (b"", blob[:-1], crc_damage, blob + b"\x00", blob + blob, zlib.compress(data.raw)):
        with pytest.raises(PayloadError, match="INVALID_GZIP"):
            decode_gzip(bad, data.content_sha, max_bytes=len(data.raw))


@pytest.mark.parametrize("count", [2, 3, 1_000_000])
def test_limits_checked_before_returning_oversized_bytes(count):
    payload = Payload(b"x" * count)
    with pytest.raises(PayloadError, match="PAYLOAD_TOO_LARGE"):
        decode_gzip(payload.payload_gzip, payload.content_sha, max_bytes=1)
    with pytest.raises(PayloadError, match="PAYLOAD_TOO_LARGE"):
        decode_base64(payload.payload_b64, payload.content_sha, max_bytes=1)


@pytest.mark.parametrize("limit", [-1, True, None, sys.maxsize])
def test_invalid_limits_rejected_before_decompression(limit):
    with pytest.raises(PayloadError, match="INVALID_PAYLOAD_LIMIT"):
        decode_gzip(b"", "0" * 64, max_bytes=limit)


@pytest.mark.parametrize("changed", [b'{"id":8}', b"{}", b'{"id": 7}'])
def test_staged_bytes_must_equal_validated_bytes(changed):
    with pytest.raises(PayloadError, match="READBACK_BYTES_DIFFER"):
        verify_readback(gzip.compress(changed, mtime=0), b'{"id":7}')
