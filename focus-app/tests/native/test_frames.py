"""Trial tokenization must preserve the Python canonical V2 transport exactly."""

import random
from hashlib import sha256

import pytest

from focus.data import dense_snapshot as dense
from focus.native import PROTOCOL


def test_rejected_input_uses_reference_dictionary():
    raw = b'["JOB-' + b"b" * 64 + b'"]'
    assert dense._pack(raw, 0, tokenizer=lambda _: None) == dense._pack(raw, 0)


def test_v2_native_frames_match_across_boundaries_and_collisions():
    kernel = pytest.importorskip("focus_native")
    assert kernel.PROTOCOL == PROTOCOL
    tokenize = kernel.digest_tokens
    rng = random.Random(2601027)
    keys = [sha256(str(i).encode()).hexdigest().encode() for i in range(1000)]
    raw = b"".join(
        rng.choice([b"-", b'"', b":", b"--", b'"""'])
        + rng.choice(keys)[: rng.choice([63, 64, 64, 64])]
        + rng.choice([b"0", b"", b"!"])
        for _ in range(20_000)
    )
    for size in (1, 64, 65, 66, 127, 256, 65536, len(raw)):
        for offset in (0, 1, 7, len(raw) - size):
            part = raw[offset : offset + size]
            assert tokenize(part) == dense._digest_tokens(part)
            assert dense._pack(part, offset, tokenizer=tokenize) == dense._pack(part, offset)
    for part in (
        b"",
        b"-" + b"B" * 64,
        b'"' + b"a" * 64,
        b'"' + b"f" * 64 + b"--" + b"f" * 64,
        b"\xfe",
        "🛫".encode(),
    ):
        assert tokenize(part) == dense._digest_tokens(part)
    assert tokenize(b" " * (dense._BLOCK + 1)) is None


def test_24_bit_first_use_indices():
    kernel = pytest.importorskip("focus_native")
    raw = b"".join(b"-" + f"{n:064x}".encode() for n in range(65538)) + b"-" + b"0" * 64
    dictionary, tokens = kernel.digest_tokens(raw)
    assert (dictionary, tokens) == dense._digest_tokens(raw)
    assert tokens[-10:] == b"-\xff\x01\x00\x01-\xff\x00\x00\x00"
