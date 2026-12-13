"""Complete-row parsing and malformed-input parity for snapshot and plan readers."""

import json

import pytest

from focus.codec import (
    CodecError,
    DuplicateKeyError,
    _reject_constant,
    _reject_float,
    _unique,
    canonical_bytes,
    encode_plain,
)
from focus.data import dense_snapshot as dense


class _StrictReader(dense._Reader):
    """Original per-value validation, including delimiter, size and error order."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.original = json.JSONDecoder(
            object_pairs_hook=_unique, parse_float=_reject_float, parse_constant=_reject_constant
        )

    def _value(self):
        while True:
            try:
                item, end = self.original.raw_decode(self.data, self.i)
            except json.JSONDecodeError:
                end = None
            if end is not None and end < len(self.data):
                dense._limit(end - self.i <= dense._MAX_ROW)
                dense._require(encode_plain(item) == self.data[self.i : end].encode())
                self.i = end
                return item
            before = len(self.data) - self.i
            self._more()
            dense._require(len(self.data) > before)


def _read(reader, chunks):
    source = reader(None, set(), None, source=chunks)
    try:
        result = source.read()
        dense._require(source.i == len(source.data) and not any(source.chunks))
        return ("ok", canonical_bytes(result))
    except ValueError as exc:
        return (type(exc), getattr(exc, "code", str(exc)))


@pytest.mark.parametrize(
    "value",
    [
        b'{"a":1,"a":2}',
        b'{"a":0,"\\u0061":1}',
        b'{"a":{"x":0,"x":1},"b":0.5}',
        b'[{"a":1,"a":2},NaN]',
        b'[{"a":0,"a":1}, ',
        b'[{"a":0,"a":1},"\\ud800"]',
        b'[{"a":0,"a":1},\xff]',
        b'{"a":0,"a":0.5}',
        b'{"a":1,"a":-Infinity}',
        b'{"a":1,"b":-0}',
        b'{"b":[],"a":true}',
        b'{"x":"\\udfff"}',
        b'{"x":"\\u001F"}',
        b'{"x":1, "y":2}',
        b"0.1",
        b"Infinity",
        b"1e6",
        b"01",
        b"false!",
        b'{"a":0',
        b'["a",false,]',
    ],
)
def test_noncanonical_and_malformed_values_keep_error_type_at_every_split(value):
    wire = b'{"rows":[' + value + b"]}"
    for split in range(1, len(wire)):
        chunks = wire[:split], wire[split:]
        reference = _read(_StrictReader, chunks)
        assert reference[0] != "ok"
        assert _read(dense._Reader, chunks) == reference


def test_duplicate_error_precedes_requesting_more_bytes_and_row_limit(monkeypatch):
    prefix = b'{"rows":[[{"a":1,"a":2},'

    def source():
        yield prefix
        pytest.fail("strict decoder must report a previously completed duplicate object first")

    monkeypatch.setattr(dense, "_MAX_ROW", 8)
    with pytest.raises(DuplicateKeyError):
        dense._Reader(None, set(), None, source=source()).read()
    wire = prefix + b"0.5]]}"
    assert _read(dense._Reader, (wire,)) == (DuplicateKeyError, "DUPLICATE_JSON_KEY")
    no_duplicate = b'{"rows":[{"a":"1234"}]}'
    assert _read(dense._Reader, (no_duplicate,)) == (CodecError, "PAYLOAD_TOO_LARGE")


@pytest.mark.parametrize("width", [1, 3, 31, 1024, 262144])
def test_mixed_utf8_escaped_keys_and_split_numbers_are_exact(monkeypatch, width):
    monkeypatch.setattr(dense, "_READ", width)
    row = {
        "東京\n": [{"a": 1, "A": [True, None, False]}, {"😀": "\\u0041", "b": 'é\t/\r"'}],
        "lag": -2147483648,
        "rework": False,
        "id": "JOB-" + "a" * 64,
    }
    wire = canonical_bytes({"rows": [row] * 4, "x": [1234567, 0, -123, None, True, False]})
    assert _read(dense._Reader, (wire,)) == _read(_StrictReader, (wire,)) == ("ok", wire)


def test_verified_rows_use_one_encoding_and_no_pairs_hook(monkeypatch):
    original = dense.encode_plain
    checks = []

    def count(value):
        checks.append(value)
        return original(value)

    def unexpected(pairs):
        pytest.fail("complete canonical values do not need a second object pass")

    monkeypatch.setattr(dense, "encode_plain", count)
    monkeypatch.setattr(dense, "_unique", unexpected)
    row = {"job": {"evidence": [{"clock": "2026-10-26T09:40:00Z", "ordinal": 0}]}}
    wire = canonical_bytes({"rows": [row, row], "x": False})
    assert _read(dense._Reader, (wire,)) == ("ok", wire)
    assert checks == ["rows", row, row, "x", False]


def test_duplicate_in_omitted_collection_is_rejected_before_delivery(monkeypatch):
    monkeypatch.setattr(dense, "_BATCH", 1)
    delivered = []

    class Batch:
        paths = frozenset({("sections", "graph", "edges")})

        def __call__(self, path, rows):
            delivered.append(rows)

    wire = b'{"sections":{"graph":{"edges":[{"lag":1},{"lag":2,"lag":3}]}}}'
    with pytest.raises(DuplicateKeyError):
        dense._Reader(None, set(), Batch(), source=(wire,)).read()
    assert delivered == [[{"lag": 1}]]
    with pytest.raises(DuplicateKeyError):
        dense._Reader(None, set(), None, source=(wire,)).read()


@pytest.mark.parametrize("shared", [False, True])
@pytest.mark.parametrize("lead_length", [1, 2, 3])
def test_split_utf8_leading_bytes_alone_at_frame_end(shared, lead_length, monkeypatch):
    prefix = b'{"rows":[{"x":"'
    char = "😀".encode()
    # Inside the first frame, one _READ of ASCII then a fragment with
    # just 1..3 leading bytes. The next independently checksummed frame
    # must complete the character or invalidate the entire wire.
    monkeypatch.setattr(dense, "_READ", len(prefix))
    monkeypatch.setattr(dense, "_BLOCK", len(prefix) + lead_length)
    start = dense.SHARED_START if shared else dense.START

    def framed(tail):
        raw = prefix + char[:lead_length] + tail
        wire = b"".join(dense.framed_parts((raw,), start, dense._BLOCK, shared=shared))
        assert b"".join(dense.blocks(wire)) == raw
        return wire

    valid = framed(char[lead_length:] + b'"}]}')
    assert dense.document(valid, keep=set()) == {"rows": [{"x": "😀"}]}
    for broken in (b"", b'Z"}]}', b'\xff"}]}', char[lead_length:-1]):
        with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
            dense.document(framed(broken), keep=set())
