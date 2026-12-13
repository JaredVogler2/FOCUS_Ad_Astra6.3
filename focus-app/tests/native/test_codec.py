"""A146. Direct ABI parity must pass even when the adapter could fall back."""

import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from random import Random
from types import MappingProxyType, SimpleNamespace

import pytest

from focus import codec, native

SEED = 2601027
MIN_I64 = -(1 << 63)
MAX_I64 = (1 << 63) - 1
TEXT = (
    "",
    '"\\/',
    "".join(map(chr, range(32))),
    "é",
    "e\u0301",
    "航空 ✈️",
    "𝄞",
    "\u2028\u2029",
    "\ue000",
    "\U0010ffff",
    " leading and trailing ",
)


@pytest.fixture(scope="module")
def kernel():
    package = pytest.importorskip("focus_native")
    assert type(package.PROTOCOL) is int and package.PROTOCOL == native.PROTOCOL == 3
    return package


def _tree(rng, depth):
    kind = rng.randrange(9 if depth else 6)
    if kind == 0:
        return None
    if kind == 1:
        return bool(rng.getrandbits(1))
    if kind == 2:
        return rng.choice((MIN_I64, MAX_I64, -1, 0, 1, 2**53 + 1))
    if kind == 3:
        return rng.randint(MIN_I64, MAX_I64)
    if kind == 4:
        return rng.choice(TEXT)
    if kind == 5:
        return "".join(chr(rng.randrange(128)) for _ in range(rng.randrange(25)))
    count = rng.randrange(5)
    if kind == 6:
        return {key: _tree(rng, depth - 1) for key in rng.sample(TEXT, count)}
    children = [_tree(rng, depth - 1) for _ in range(count)]
    return children if kind == 7 else tuple(children)


def _document(rng, index):
    # A unique ordinal keeps small or empty subtrees from duplicating documents.
    fields = [_tree(rng, 5) for _ in range(rng.randrange(1, 5))]
    kind = rng.randrange(3)
    if kind == 0:
        return (index, *fields)
    if kind == 1:
        return [index, *fields]
    return {rng.choice(TEXT): fields, "id": index, "sha": "retain", "signature": True}


def _assert_parity(kernel, value, index):
    expected = codec.canonical_bytes(value)
    digest = sha256(expected).hexdigest()
    direct = kernel.canonical_bytes(value)
    hashed = kernel.content_sha256(value)
    assert type(direct) is bytes and direct == expected, index
    assert type(hashed) is str and hashed == digest, index
    assert native.trial_canonical_bytes(value) == expected, index
    assert native.trial_content_sha256(value) == digest, index


def test_10000_random_documents_match_bytes_and_sha256(kernel):
    rng = Random(SEED)
    for index in range(10_000):
        _assert_parity(kernel, _document(rng, index), index)


def _nested(depth):
    value = None
    for _ in range(depth):
        value = [value]
    return value


def test_exact_values_escaping_key_order_and_depth_limit(kernel):
    mapping = {key: i for i, key in enumerate(reversed(TEXT))}
    values = (None, True, False, MIN_I64, MAX_I64, *TEXT, {}, [], (), mapping, _nested(64))
    for index, value in enumerate(values):
        _assert_parity(kernel, value, index)
    mapping["new"] = (1, 2, 3)
    _assert_parity(kernel, mapping, "mutated")


@dataclass(frozen=True, slots=True)
class _Receipt(codec.Record):
    reference: str
    sha: str
    signature: str


class _Integer(int):
    pass


class _Text(str):
    pass


class _List(list):
    pass


def test_unsupported_types_decline_and_use_full_reference_semantics(kernel):
    receipt = _Receipt("case", "root integrity fields", "excluded only for hashing")
    documents = (
        MIN_I64 - 1,
        {"x": [(MAX_I64 + 1,)]},
        _nested(65),
        _Integer(42),
        _Text("key"),
        {_Text("x"): 0},
        _List([1, 2]),
        Decimal("58282.4300"),
        Fraction(1, 1440),
        date(2026, 11, 1),
        datetime(2026, 11, 1, tzinfo=UTC),
        MappingProxyType({"a": "b"}),
        frozenset(("b", "a")),
        receipt,
        codec.Envelope("demo", 1, receipt),
        {"nested": [receipt]},
    )
    for value in documents:
        assert kernel.canonical_bytes(value) is None
        assert kernel.content_sha256(value) is None
        assert native.trial_canonical_bytes(value) == codec.canonical_bytes(value)
        assert native.trial_content_sha256(value) == codec.content_sha256(value)


def test_malformed_inputs_decline_and_preserve_reference_errors(kernel):
    cyclic = []
    cyclic.append(cyclic)
    for value in (
        1.0,
        float("inf"),
        float("nan"),
        Decimal("NaN"),
        b"invalid",
        {1: "non-string key"},
        {"x": [None, ("valid", "\ud800")]},
        {"\udfff": "invalid key"},
        datetime(2026, 11, 1),
        cyclic,
    ):
        assert kernel.canonical_bytes(value) is None
        assert kernel.content_sha256(value) is None
        with pytest.raises(codec.CodecError) as expected:
            codec.canonical_bytes(value)
        for trial in (native.trial_canonical_bytes, native.trial_content_sha256):
            with pytest.raises(type(expected.value)) as actual:
                trial(value)
            assert actual.value.code == expected.value.code


@pytest.mark.parametrize("protocol", [None, 2, 3.0])
def test_missing_or_incompatible_codec_uses_python(monkeypatch, protocol):
    def forbidden(value):
        pytest.fail("called an incompatible codec")

    package = None
    if protocol is not None:
        package = SimpleNamespace(
            PROTOCOL=protocol, canonical_bytes=forbidden, content_sha256=forbidden
        )
    monkeypatch.setitem(sys.modules, "focus_native", package)
    value = {"revision": (None, "", 1)}
    assert native.trial_canonical_bytes(value) == codec.canonical_bytes(value)
    assert native.trial_content_sha256(value) == codec.content_sha256(value)


def test_codec_limits_decline_instead_of_truncating(kernel):
    # Repeating one string exceeds 8 MiB on the wire without an 8 MiB input.
    large = ["x" * 8192] * 1024
    wide = {str(i): None for i in range(65_537)}
    for value in (large, wide):
        assert kernel.canonical_bytes(value) is None
        assert kernel.content_sha256(value) is None
        expected = codec.canonical_bytes(value)
        assert native.trial_canonical_bytes(value) == expected
        assert native.trial_content_sha256(value) == sha256(expected).hexdigest()


def test_partial_or_wrong_type_kernel_preserves_reference(monkeypatch):
    value = {"job": 1}
    for package in (
        SimpleNamespace(PROTOCOL=3),
        SimpleNamespace(PROTOCOL=3, canonical_bytes=lambda v: "invalid", content_sha256=lambda v: b"x"),
    ):
        monkeypatch.setitem(sys.modules, "focus_native", package)
        assert native.trial_canonical_bytes(value) == codec.canonical_bytes(value)
        assert native.trial_content_sha256(value) == codec.content_sha256(value)
