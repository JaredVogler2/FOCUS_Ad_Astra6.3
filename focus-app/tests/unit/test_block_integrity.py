"""A resealed dictionary must be the only valid spelling of the block."""

import random
import zlib
from base64 import b64encode
from hashlib import sha256

import pytest

from focus.codec import CodecError, canonical_bytes
from focus.data import dense_snapshot as d


def _reference(raw):
    # Original reference construction, retained for an independent comparison.
    ids = {}

    def token(match):
        if match[2] not in ids:
            ids[match[2]] = b"\xff" + len(ids).to_bytes(3, "little")
        return match[1] + ids[match[2]]

    stream = d._HASH.sub(token, raw)
    return bytes.fromhex(b"".join(ids).decode("ascii")), stream


def _read(raw, keys, stream):
    record = canonical_bytes(
        {
            "dictionary": b64encode(keys).decode("ascii"),
            "packed": b64encode(zlib.compress(stream, 1)).decode("ascii"),
            "offset": 0,
            "raw_bytes": len(raw),
            "raw_sha256": sha256(raw).hexdigest(),
        }
    )
    frame = d._FRAME.fullmatch(record)
    assert frame
    return d._unpack(frame)


def test_token_boundaries_and_ordinal_ff():
    rng = random.Random(2601027)
    keys = [sha256(str(i).encode()).hexdigest().encode() for i in range(1024)]
    mixed = b"".join(
        rng.choice((b'"', b'""', b"---", b"0-", b"----", b" "))
        + rng.choice(keys)[: rng.choice((63, 64, 64, 64))]
        + rng.choice((b"0", b"!", b""))
        for _ in range(4096)
    )
    for raw in (b" ", b"-" + keys[0], mixed, b"".join(b"-" + k for k in keys)):
        ids, stream = _reference(raw)
        assert d._digest_tokens(raw) == (ids, stream)
        assert _read(raw, ids, stream) == raw
    assert b"-\xff\xff\x00\x00" in stream


def test_resealed_partial_substitution_order_and_uniqueness():
    a, b = b"a" * 64, b"b" * 64
    ref0, ref1 = b"-\xff\0\0\0", b"-\xff\1\0\0"
    two = b"-" + a + b"-" + b
    keys, stream = _reference(two)
    assert stream == ref0 + ref1
    for raw, dictionary, spelling in (
        (two, keys[:32], ref0 + b"-" + b),
        (two, keys[32:], b"-" + a + ref0),
        (two, keys[32:] + keys[:32], ref1 + ref0),
        (two, keys, ref0 + b"-" + b),
        (b"-" + a + b"-" + a, keys[:32] * 2, stream),
        (b"-" + a + b"-" + a, keys, ref0 * 2),
        (b"-" + a, keys[:32], ref0 + b"-\xff"),
        (b"-" + a + b"!", keys[:32], ref0),
        (b"-" + a + a, keys[:32], ref0 + ref0[1:]),
    ):
        with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
            _read(raw, dictionary, spelling)
