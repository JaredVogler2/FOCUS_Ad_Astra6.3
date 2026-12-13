"""Streaming must be interchangeable with the canonical codec at every boundary."""

import tracemalloc
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from enum import IntEnum, StrEnum
from fractions import Fraction
from hashlib import sha256
from types import MappingProxyType

import pytest

from focus.codec import CodecError, Envelope, canonical_bytes, canonical_chunks


class Code(StrEnum):
    ACTIVE = "accès"


class Group(IntEnum):
    NORMAL = 4


@dataclass(frozen=True, slots=True)
class Row:
    name: str
    when: datetime
    ratio: Fraction
    prices: tuple[Decimal, ...]
    labels: frozenset[str]
    hidden: object = field(init=False, default=object())


@dataclass(frozen=True, slots=True)
class Batch:
    rows: tuple[Row, ...]
    metadata: Mapping[str, object]


ROW = Row(
    'é\\\n"起飞✈',
    datetime(2026, 3, 8, 1, 59, 59, 2345, tzinfo=timezone(-timedelta(hours=5))),
    Fraction(5, 1440),
    (Decimal("-0.000"), Decimal("100.0100")),
    frozenset({"z", "ä", "\t", "\x00"}),
)


def _stream(value, n):
    chunks = tuple(canonical_chunks(value, n))
    assert all(isinstance(chunk, bytes) and chunk for chunk in chunks)
    for part in chunks:
        part.decode("utf-8")
    return b"".join(chunks)


@pytest.mark.parametrize("batch", [1, 2, 3, 32, 256])
@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        True,
        12345,
        -3,
        2**133,
        [],
        {},
        (),
        frozenset(),
        date(2026, 1, 1),
        datetime(2026, 1, 1, tzinfo=UTC),
        "x" * 10000,
        Code.ACTIVE,
        Group.NORMAL,
        ROW,
        (("x", 2, None), ("y", True, False)),
        (Decimal("7.13200"), Fraction(-3, 7), frozenset({"α", 3, None})),
        {Code.ACTIVE: (Group.NORMAL, None)},
        Envelope("example", 1, MappingProxyType({"records": (ROW, ROW), "signature": "kept"})),
        Batch((ROW,) * 7, MappingProxyType({"σ": None, "x": (1, 2), "a": ROW})),
        frozenset((ROW, Row("0", ROW.when, Fraction(0), (), frozenset()))),
    ],
)
def test_exact_bytes(value, batch):
    assert _stream(value, batch) == canonical_bytes(value)


@pytest.mark.parametrize("batch", [1, 2, 3, 8, 256])
def test_boundaries_inside_parent_groups(batch):
    nested = (ROW,) * (batch + 1)
    parts = [None, nested, [], ROW, {"part": nested, "before": "²"}, nested, {"β": 1, "a": 2}]
    data = {
        "z": parts,
        "δ": Batch(nested, {"private": []}),
        "x": parts[::-1],
        "a": dict(zip(map(str, reversed(range(len(parts)))), parts, strict=True)),
    }
    assert _stream(data, batch) == canonical_bytes(data)


@pytest.mark.parametrize("size", [0, 1, 127, 128, 129, 255, 256, 257, 512, 513])
def test_unsorted_read_only_mapping_and_sequences(size):
    data = MappingProxyType({f"ą-{i}": (i, False, '",:', None) for i in reversed(range(size))})
    assert _stream(data, 128) == canonical_bytes(data)
    assert _stream(tuple(data.values()), 128) == canonical_bytes(tuple(data.values()))


@pytest.mark.parametrize(
    "bad",
    [
        object(),
        {1: "non-text key"},
        {1, 2},
        float("nan"),
        float("-inf"),
        1.0,
        datetime(2024, 1, 1),
        Decimal("NaN"),
        Decimal("Infinity"),
        "\udfff",
        {"\ud800": None},
        Row,
    ],
)
def test_failure_type_and_code_match_even_for_late_rows(bad):
    for data in [bad, {"a": (ROW,) * 6, "b": [1, 2, {"late": bad}]}]:
        with pytest.raises(CodecError) as original:
            canonical_bytes(data)
        with pytest.raises(type(original.value)) as streamed:
            b"".join(canonical_chunks(data, 2))
        assert streamed.value.code == original.value.code


def test_cyclic_values_fail_closed():
    rows = []
    rows.append(rows)
    with pytest.raises(CodecError, match="INVALID_JSON"):
        b"".join(canonical_chunks({"a": rows}))


@pytest.mark.parametrize("batch", [0, -1, None, False, True, Decimal(1), "2"])
def test_positive_integer_batch_only(batch):
    with pytest.raises(ValueError, match="INVALID_CANONICAL_BATCH"):
        tuple(canonical_chunks((), batch))


class _LazyRows(Mapping):
    """Count value materializations independently of key sorting."""

    def __init__(self, n):
        self.keys_in_source = [f"k{i:05}" for i in reversed(range(n))]
        self.reads = 0

    def __iter__(self):
        return iter(self.keys_in_source)

    def __len__(self):
        return len(self.keys_in_source)

    def __getitem__(self, key):
        self.reads += 1
        return ROW


def test_value_retrieval_is_incremental():
    rows = _LazyRows(1024)
    stream = canonical_chunks(rows, 32)
    assert rows.reads == 0
    assert next(stream) == b"{"
    assert next(stream).startswith(b'"k00000":')
    assert 0 < rows.reads <= 32
    list(stream)
    assert rows.reads == len(rows)


@pytest.mark.parametrize("mapping", [False, True])
def test_large_rows_keep_only_bounded_payload_buffers(mapping):
    records = (ROW,) * 4096
    data = {"one": {str(k): v for k, v in enumerate(records)}} if mapping else [Batch(records, {})]
    expected = canonical_bytes(data)
    digest = sha256()
    tracing = tracemalloc.is_tracing()
    try:
        if not tracing:
            tracemalloc.start()
        for chunk in canonical_chunks(data, batch=32):
            digest.update(chunk)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        if not tracing:
            tracemalloc.stop()
    assert digest.digest() == sha256(expected).digest()
    if not tracing:
        assert peak < len(expected) // 2


def test_weighted_batch_bounds_long_values_inside_small_records():
    records = [{"description": "長" * 20000}] * 64
    pieces = list(canonical_chunks(records, 64))
    assert max(map(len, pieces)) < len(canonical_bytes(records)) // 2
    assert b"".join(pieces) == canonical_bytes(records)
