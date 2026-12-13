"""The optimized capture and readback must keep exact source facts."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from types import MappingProxyType

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data.source_values import (
    RowHasher,
    SourceValueError,
    canonical_value,
    capture_converter,
    row_bytes,
)


@pytest.mark.parametrize(
    "value",
    [
        0,
        True,
        None,
        "🛫",
        "a ",
        "e\u0301",
        2**66,
        {"x": [Decimal("0.05"), datetime(2026, 1, 1, tzinfo=UTC)]},
    ],
)
def test_plain_or_rejected_source_values_preserve_exact_bytes(value):
    row = {"z": value, "a": 1}
    expected = canonical_bytes(row)
    h = RowHasher(("a", "z"))
    for data in (row, MappingProxyType(row)):
        assert row_bytes(data) == expected
        h.add(data)
    assert h.hexdigest() == sha256((expected + b"\n") * 2).hexdigest()


@pytest.mark.parametrize("row", [{"k": 1.25}, {"k": [float("inf")]}, {"k": "\udc00"}, {1: "x"}])
def test_invalid_source_facts_still_fail(row):
    with pytest.raises(CodecError) as expected:
        canonical_bytes(row)
    with pytest.raises(CodecError) as got:
        row_bytes(row)
    assert got.value.code == expected.value.code


def test_decoder_isolation_and_errors_do_not_leak_to_next_row():
    bad = [
        r'{"key":1,"key":2}',
        r'{"\udc00":1}',
        r'["\ud800"]',
        '"\ud800"',
        b'"\xff"',
        "[1.0]",
        "[NaN]",
        b"{}{}",
        b"\xef\xbb\xbf{}",
    ]

    def check(raw):
        with pytest.raises(CodecError):
            strict_loads(raw)
        assert strict_loads(r'["\ud83d\udeeb"]') == ["🛫"]
        assert strict_loads('{"k":true}') == {"k": True}

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check, bad * 10))


def test_conversion_cache_respects_timestamp_semantics_width_nulls_and_types():
    convert = capture_converter()
    stamp = "2026-11-01T01:30:00-04:00"
    for _ in range(2):
        for name in ("STAMP_UTC", "STAMP"):
            assert convert("datetime2(0)", stamp, True, column=name) == canonical_value(
                "datetime2(0)", stamp, True, column=name
            )
    assert convert("nvarchar(2)", "🛫", True, column="K") == "🛫"
    assert convert("nvarchar(2)", "aa", True, column="K") == "aa"
    assert convert("bit", True, False, column="B") is True
    assert convert("int", 1, False, column="B") == 1
    assert convert("int", None, True, column="B") is None
    for sql_type, value in (
        ("nvarchar(1)", "🛫"),
        ("nvarchar(1)", "\ud800"),
        ("int", None),
        ("bit", 1),
        ("int", True),
    ):
        with pytest.raises(SourceValueError):
            convert(sql_type, value, False, column="K")


@pytest.mark.parametrize("opening,closing", [(b"[", b"]"), (b'{"k":', b"}")])
def test_deep_nesting_stays_a_decode_failure(opening, closing):
    with pytest.raises(CodecError, match="INVALID_JSON"):
        strict_loads(opening * 4096 + b"0" + closing * 4096)
    assert strict_loads(b'{"key":"valid"}') == {"key": "valid"}
