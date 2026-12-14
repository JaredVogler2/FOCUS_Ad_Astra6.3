"""Time windows, requirements and evidence in the canonical snapshot stream."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import IntEnum
from fractions import Fraction
from hashlib import sha256

import pytest

from focus import codec


@dataclass(frozen=True, slots=True)
class _Evidence:
    job: str
    windows: tuple
    sources: tuple


class _Number(IntEnum):
    TWO = 2


class _Tuple(tuple):
    def __iter__(self):
        # Exact tuples have only their stored items. A subtype may expose
        # different (or invalid) data when iterated by the reference codec.
        yield from super().__iter__()
        yield Decimal("2.50")


def _first_group(rows, batch=256):
    groups = []

    def record(group):
        groups.append(group.copy())
        return codec.encode_plain(group)

    chunks = tuple(codec.canonical_chunks(rows, batch=batch, _encode_group=record))
    assert b"".join(chunks) == codec.canonical_bytes(rows)
    return groups[0]


def test_reuse_only_exact_immutable_minute_pairs_and_charge_every_endpoint():
    windows = tuple((n, n + 1) for n in range(64))
    # Each row charges 64 slots for the outer tuple and 128 for both endpoints.
    rows = [windows] * 64
    first = _first_group(rows, batch=64)
    assert len(first) == 64 * 128 // (64 + 128) == 42
    assert all(item is windows for item in first)
    # The child's size exceeds a batch of one, even when the parent fits.
    assert _first_group([((1, 2),)], batch=1) == [1]


@pytest.mark.parametrize(
    "late",
    [(True, 2), (1, _Number.TWO), (8, 9, 10), _Tuple((5, 6)), (1, Decimal("2.50"))],
)
def test_no_reuse_of_lookalikes_after_valid_pair(late):
    group = ((1, 2), late)
    assert _first_group([group])[0] is not group


@pytest.mark.parametrize("batch", [1, 2, 3, 16, 256])
def test_nested_singletons_and_exact_pairs_match_whole_document(batch):
    now = datetime(2026, 10, 26, 9, 40, tzinfo=UTC)
    source = ((now, Decimal("2.50"), Fraction(1, 3)),)
    rows = tuple(_Evidence(f"Line {i} 航空", ((i, i + 1), (i + 4, 1 << 90)), source) for i in range(73))
    raw = codec.canonical_bytes(rows)
    assert b"".join(codec.canonical_chunks(rows, batch=batch)) == raw
    assert codec.content_sha256(rows, stream=True) == sha256(raw).hexdigest()


@pytest.mark.parametrize(
    "bad",
    [float("nan"), 0.1, Decimal("NaN"), datetime(2026, 11, 1), "\ud800", {1: "x"}, object()],
)
def test_invalid_value_at_end_of_tuple_cannot_hide_in_normalized_group(bad):
    valid = _Evidence("A", ((0, 5), (8, 12)), ("source",))
    for row in (
        _Evidence("B", ((0, 5), (8, bad)), ()),
        _Evidence("B", (), ((bad,),)),
    ):
        rows = (valid,) * 4 + (row,)
        with pytest.raises(codec.CodecError) as original:
            codec.canonical_bytes(rows)
        with pytest.raises(type(original.value)) as result:
            tuple(codec.canonical_chunks(rows, batch=4))
        assert original.value.code == result.value.code


def test_mutable_children_copied_at_each_yield():
    changes = []
    evidence = (changes,)

    def events():
        for i in range(4):
            changes.append(i)
            yield evidence

    formed = b"".join(codec.canonical_chunks(codec._Rows(events()), batch=4))
    assert codec.strict_loads(formed) == [[list(range(i + 1))] for i in range(4)]
