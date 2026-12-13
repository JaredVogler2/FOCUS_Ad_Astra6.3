"""Direct protocol-3 restore trial. Corruption fails closed, never triggers fallback."""

import zlib
from base64 import b64encode
from hashlib import sha256
from random import Random
from unittest.mock import patch

import pytest

from focus.codec import CodecError, canonical_bytes
from focus.data import dense_snapshot as dense
from focus.data.digest_window import DigestWindow
from focus.native import PROTOCOL


@pytest.fixture(scope="module")
def kernel():
    wheel = pytest.importorskip("focus_native")
    assert type(wheel.PROTOCOL) is int and wheel.PROTOCOL == PROTOCOL == 3
    if not hasattr(wheel, "restore_digest_tokens"):
        pytest.skip("Installed wheel lacks the optional restore_digest_tokens trial")
    return wheel


def trial_unpack(module, frame, *, window=None):
    """Mirror _unpack's outer checks and require the native dictionary verifier."""
    expected = int(frame[4])
    width = 33 if window is not None else 32
    capacity = min(expected // 65, dense._MAX_IDS)
    dense._limit(
        expected <= dense._BLOCK
        and (frame.end(1) - frame.start(1)) <= 4 * ((capacity * width + 2) // 3)
    )
    dense._limit((frame.end(3) - frame.start(3)) <= 4 * ((expected + (expected >> 10) + 64) // 3))
    packed = dense._binary(frame[3])
    reader = zlib.decompressobj()
    try:
        stream = reader.decompress(packed, expected + 1)
    except zlib.error:
        raise CodecError("SNAPSHOT_REBUILD_MISMATCH") from None
    dense._require(
        len(stream) <= expected and reader.eof and not reader.unused_data and not reader.unconsumed_tail
    )
    dictionary = dense._binary(frame[1])
    if window is not None:
        dictionary = window.unpack(dictionary, capacity)
    dense._require(len(dictionary) % 32 == 0 and len(dictionary) // 32 <= capacity)
    try:
        raw = module.restore_digest_tokens(dictionary, stream, expected)
    except ValueError as exc:
        raise CodecError(str(exc)) from None
    assert type(raw) is bytes, "native verification required for this trial"
    dense._require(len(raw) == expected and sha256(raw).hexdigest().encode() == frame[5])
    dense._require(zlib.compress(stream, 1) == packed)
    return raw


def _frame(dictionary, stream, raw, *, packed=None):
    encoded = canonical_bytes(
        {
            "dictionary": b64encode(dictionary).decode(),
            "offset": 0,
            "packed": b64encode(zlib.compress(stream, 1) if packed is None else packed).decode(),
            "raw_bytes": len(raw),
            "raw_sha256": sha256(raw).hexdigest(),
        }
    )
    frame = dense._FRAME.fullmatch(encoded)
    assert frame
    return frame


_FIRST = bytes(range(32))
_SECOND = bytes(range(32, 64))
_KEY = b"-" + _FIRST.hex().encode()
_NEXT = b'"' + _SECOND.hex().encode()
_REF = b"-\xff\0\0\0"
_OTHER = b'"\xff\1\0\0'


@pytest.mark.parametrize(
    ("dictionary", "stream", "raw"),
    [
        (_FIRST[:-1], _REF, _KEY),
        (_FIRST + b"x", _REF, _KEY),
        (_FIRST * 2, _REF + _OTHER, _KEY + b'"' + _KEY[1:]),
        (_FIRST + _SECOND, _OTHER + _REF, _NEXT + _KEY),
        (_FIRST + _SECOND, _REF * 2, _KEY * 2),
        (_FIRST, _OTHER, _NEXT),
        (_FIRST, b"-\xff\xff\xff\xff", _KEY),
        (_FIRST, b"X\xff\0\0\0", b"X" + _KEY[1:]),
        (_FIRST, b"\xff\0\0\0-", _KEY),
        (_FIRST, b"--\xff\0\0", _KEY),
        (_FIRST, b"---\xff\0", _KEY),
        (_FIRST, b"----\xff", _KEY),
        (_FIRST, _REF + _REF, _KEY + b"abcde"),
        (_FIRST, _REF + b"abcde", _KEY * 2),
        (_FIRST, _REF + _REF[1:], _KEY + _KEY[1:] + b"X"),
        (_FIRST, _REF + b"X", _KEY),
        (_FIRST, _REF, _KEY + b"X"),
        (b"", _KEY, _KEY),
        (_FIRST, _REF + _NEXT, _KEY + _NEXT),
        (_FIRST, _NEXT + _REF, _NEXT + _KEY),
        (_FIRST, _REF + _NEXT + _REF, _KEY + _NEXT + _KEY),
        (_FIRST, _REF + b"-" + b"a" * 65, _KEY + b"-" + b"a" * 65),
    ],
)
def test_malformed_dictionary_or_stream_rejected_by_both_paths(kernel, dictionary, stream, raw):
    # For noncanonical but lossless encodings, resealing the SHA must not help.
    with pytest.raises(ValueError, match="SNAPSHOT_REBUILD_MISMATCH"):
        kernel.restore_digest_tokens(dictionary, stream, len(raw))
    frame = _frame(dictionary, stream, raw)
    with pytest.raises(CodecError) as reference:
        dense._unpack(frame)
    with pytest.raises(CodecError) as trial:
        trial_unpack(kernel, frame)
    assert reference.value.code == trial.value.code


def test_unsupported_abi_types_are_distinct_from_corruption(kernel):
    class Other(bytes):
        pass

    for args in (
        (Other(_FIRST), _REF, 65),
        (_FIRST, bytearray(_REF), 65),
        (_FIRST, _REF, True),
        (_FIRST, _REF, 65.0),
        (None, _REF, 65),
    ):
        assert kernel.restore_digest_tokens(*args) is None


def test_exact_frame_limit_and_oversize_rejection(kernel):
    assert dense._BLOCK == 96 << 20
    padding = dense._BLOCK - len(_KEY)
    stream = b"x" * padding + _REF
    restored = kernel.restore_digest_tokens(_FIRST, stream, dense._BLOCK)
    assert len(restored) == dense._BLOCK and restored.endswith(_KEY) and restored.count(b"x") == padding
    del restored, stream
    for size in (dense._BLOCK + 1, 1 << 100, -1):
        with pytest.raises(ValueError, match="PAYLOAD_TOO_LARGE"):
            kernel.restore_digest_tokens(b"", b"", size)
    with pytest.raises(ValueError, match="PAYLOAD_TOO_LARGE"):
        kernel.restore_digest_tokens(b"", b"x" * (dense._BLOCK + 1), dense._BLOCK)
    with pytest.raises(ValueError, match="PAYLOAD_TOO_LARGE"):
        kernel.restore_digest_tokens(b"x" * (dense._MAX_IDS * 32 + 1), b"", dense._BLOCK)
    with pytest.raises(ValueError, match="SNAPSHOT_REBUILD_MISMATCH"):
        kernel.restore_digest_tokens(b"", b"", 0)


def test_random_prefixes_repeats_and_partial_digests(kernel):
    rng = Random(2601027)
    keys = [sha256(str(i).encode()).hexdigest().encode() for i in range(64)]
    for _ in range(500):
        raw = (
            b"".join(
                rng.choice((b"-", b'"', b"--", b'"-"', b"", b":", b"\xf0\x9f"))
                + rng.choice(keys)[: rng.choice((0, 1, 23, 63, 64, 64, 64))]
                + rng.choice((b"", b"a", b"0", b"A", b"\x00"))
                for _ in range(rng.randint(1, 60))
            )
            or b"0"
        )
        dictionary, stream = dense._digest_tokens(raw)
        assert kernel.restore_digest_tokens(dictionary, stream, len(raw)) == raw
        assert trial_unpack(kernel, _frame(dictionary, stream, raw)) == raw


def test_all_three_index_bytes_and_marker_values(kernel):
    raw = b"".join(b"-" + f"{i:064x}".encode() for i in range(65538)) + _KEY * 2
    dictionary, stream = dense._digest_tokens(raw)
    assert b"-\xff\xff\xff\0" in stream and b"-\xff\1\0\1" in stream
    assert kernel.restore_digest_tokens(dictionary, stream, len(raw)) == raw


def test_primary_checks_still_reject_changed_digest_and_stream_shape(kernel):
    for frame in (
        _frame(_FIRST, _REF, _NEXT),
        _frame(_FIRST, _REF, _KEY, packed=zlib.compress(_REF, 9)),
        _frame(_FIRST, _REF, _KEY, packed=zlib.compress(_REF, 1) + b"junk"),
    ):
        for read in (dense._unpack, lambda f: trial_unpack(kernel, f)):
            with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
                read(frame)


def test_v3_prior_window_shared_keys_and_resealed_corruption(kernel, monkeypatch):
    # Use a small deterministic slot space, retaining real cross-frame slots and collisions.
    monkeypatch.setattr("focus.data.digest_window._SLOTS", 256)
    monkeypatch.setattr("focus.data.digest_window._slot", lambda key: key[0])
    previous = _KEY + _NEXT
    current = _NEXT + _KEY + _NEXT
    writer = DigestWindow()
    first = dense._FRAME.fullmatch(dense._pack(previous, 0, window=writer))
    second = dense._FRAME.fullmatch(dense._pack(current, len(previous), window=writer))
    assert len(dense._binary(second[1])) == 6
    for read in (dense._unpack, lambda f, window: trial_unpack(kernel, f, window=window)):
        with pytest.raises(CodecError):
            read(second, window=DigestWindow())
        window = DigestWindow()
        assert read(first, window=window) == previous
        assert read(second, window=window) == current
        # Even valid shared references cannot repeat a local dictionary key.
        shared = dense._binary(second[1])[:3]
        with pytest.raises(CodecError):
            read(_frame(shared * 2, _REF + _OTHER, b"-" + _NEXT[1:] + _NEXT), window=window)


def test_outer_offsets_sha_and_json_canonicality_remain_python_checks(kernel):
    raw = canonical_bytes({"a": _KEY.decode(), "b": _NEXT.decode()})
    expected = dense.encode({"a": _KEY.decode(), "b": _NEXT.decode()})
    with patch.object(
        dense, "_unpack", lambda frame, window: trial_unpack(kernel, frame, window=window)
    ):
        assert b"".join(dense.blocks(expected)) == raw
        with pytest.raises(CodecError):
            tuple(dense.blocks(expected.replace(b'"offset":0', b'"offset":1')))
        bad = b'{"key": 1}'
        wire = b"".join(dense.framed_parts([bad], dense.START, dense._BLOCK))
        with pytest.raises(CodecError):
            dense.document(wire, keep=set())
