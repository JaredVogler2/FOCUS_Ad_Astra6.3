"""D-37. Exact streaming of mixed inventory records under tight batch budgets."""

from dataclasses import dataclass, field, make_dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import IntEnum, StrEnum
from fractions import Fraction
from hashlib import sha256
from random import Random
from types import MappingProxyType

import pytest

from focus import codec


@dataclass(slots=True)
class _Row:
    identifier: str
    label: object
    work: object
    hidden: object = field(default_factory=object, init=False)


class _Group(IntEnum):
    LEAD = 1


class _Code(StrEnum):
    QC = "QA"


def _rows():
    rng = Random(2601027)
    choices = (True, False, None, 0, 99, Decimal("1.20"), _Group.LEAD, _Code.QC, Fraction(1, 3))
    for i in range(260):
        windows = tuple((j, j + 1) for j in range(i % 6))
        yield _Row(
            f"JOB-{i:064x}",
            rng.choice(choices),
            MappingProxyType(
                {"windows": windows, "details": (rng.choice(choices), (), f"Task {i} 航空")}
            ),
        )


@pytest.mark.parametrize("batch", [1, 2, 3, 7, 32, 256])
def test_nested_records_preserve_values_and_streamed_rows(batch):
    rows = tuple(_rows())
    raw = codec.canonical_bytes(rows)
    chunks = tuple(codec.canonical_chunks(rows, batch))
    assert b"".join(chunks) == raw
    assert all(part.decode("utf-8") for part in chunks)
    assert codec.rows_sha256(iter(rows)) == sha256(b"[" + raw + b"]").hexdigest()


def test_same_record_yields_current_values_and_preserves_batch_boundaries():
    row = _Row("phase", "initial", (1, 2))
    observed = []

    def items():
        for i in range(257):
            row.work = (i, i + 1)
            observed.append(i)
            yield row

    parts = codec.canonical_chunks(codec._Rows(items()), batch=8)
    assert next(parts) == b"["
    group = next(parts)
    assert observed == list(range(8))
    body = codec.strict_loads(b"[" + group + b"".join(parts))
    assert [entry["work"] for entry in body] == [[i, i + 1] for i in range(257)]


@pytest.mark.parametrize(
    "bad",
    (
        {1: None},
        datetime(2026, 11, 1),
        (1, Decimal("NaN")),
        (1, float("nan")),
        (1, 1.25),
        (1, object()),
        {"": {"bad": "\udfff"}},
        {"nested": (1, {"\udfff": None})},
    ),
)
def test_warm_layout_cannot_hide_invalid_values_or_non_string_keys(bad):
    late = _Row("last", None, bad)
    rows = [*_rows(), late]
    with pytest.raises(codec.CodecError) as expected:
        codec.canonical_bytes(rows)
    with pytest.raises(type(expected.value)) as observed:
        tuple(codec.canonical_chunks(rows, 32))
    assert observed.value.code == expected.value.code


@pytest.mark.parametrize("in_key", [True, False])
def test_long_dictionary_keys_and_scalar_fields_still_spend_the_group_budget(in_key):
    # 8,192 budget units for 64 rows. Each 32,768-character field costs 512.
    long = "長" * 32768
    row = _Row("key", None, {long: 1}) if in_key else _Row("key", long, (1, 2))
    rows = [row] * 64
    parts = tuple(codec.canonical_chunks(rows, 64))
    assert b"".join(parts) == codec.canonical_bytes(rows)
    assert max(part.decode().count(long) for part in parts) <= 15


def test_layout_count_is_bounded_and_old_layouts_can_be_revisited(monkeypatch):
    rows = [make_dataclass(f"Entry{i}", [(f"field{i}", int)])(i) for i in range(129)]
    rows.extend((rows[-1], rows[0]))
    raw = codec.canonical_bytes(rows)
    calls = []
    fields = codec.fields

    def watched(value):
        calls.append(type(value))
        return fields(value)

    monkeypatch.setattr(codec, "fields", watched)
    assert b"".join(codec.canonical_chunks(rows)) == raw
    assert calls.count(type(rows[0])) == 2
    assert calls.count(type(rows[-2])) == 1


def test_nested_tuple_with_datetime_keeps_full_normalization():
    stamp = datetime(2026, 10, 26, 10, tzinfo=UTC)
    values = (_Row("X", 0, (1, 2)), _Row("Y", 1, (2, stamp)))
    assert b"".join(codec.canonical_chunks(values)) == codec.canonical_bytes(values)
