"""Exact snapshot verification across group boundaries and damaged token streams."""

from hashlib import sha256

import pytest

from focus.codec import CodecError, canonical_bytes
from focus.data import dense_snapshot as dense
from tests.unit.test_dense_reader_speed import _read, _StrictReader


class Capture:
    paths = frozenset({("sections", "records", "rows")})

    def __init__(self):
        self.calls = []

    def __call__(self, path, group):
        self.calls.append((path, canonical_bytes(group), len(group)))


def _parse(cls, pieces, retain=False):
    observer = Capture()
    keys = {("sections", "records")} if retain else set()
    reader = cls(None, keys, observer, source=pieces)
    try:
        result = reader.read()
        dense._require(reader.i == len(reader.data) and not any(reader.chunks))
        return canonical_bytes(result), observer.calls
    except ValueError as exc:
        return (type(exc), getattr(exc, "code", str(exc))), observer.calls


def _row(n):
    return {"id": f"line-{n:08d}", "late": None, "reason": ["😀", "a,b", 'quote"\n', True, False]}


@pytest.mark.parametrize("mapping", [False, True])
@pytest.mark.parametrize("width", [4095, 4096, 4157, 32768, 262144])
def test_group_order_unknowns_and_batch_boundaries(monkeypatch, mapping, width):
    monkeypatch.setattr(dense, "_READ", width)
    items = [_row(i) for i in range(2 * dense._BATCH + 7)]
    rows = {r["id"]: r for r in items} if mapping else items
    data = canonical_bytes({"sections": {"records": {"rows": rows, "tail": rows}}})
    actual = _parse(dense._Reader, (data,), retain=True)
    assert actual == _parse(_StrictReader, (data,), retain=True)
    assert [n for _, _, n in actual[1]] == [dense._BATCH, dense._BATCH, 7]
    assert b'"late":null' in actual[1][0][1]


@pytest.mark.parametrize(
    "bad",
    [
        b'{"a":0,"a":1}',
        b'{"a":0,"\\u0061":1}',
        b'{"x":0,"a":1}',
        b'{"a":0.2}',
        b'{"x":NaN}',
        b'{"a":"\\u0062"}',
        b'{"x":"\\udfff"}',
        b'{"a":0, "b":1}',
        b'{"x":-0}',
        b'{"a":1,}',
        b'{"b":0',
    ],
)
def test_failure_after_one_group_matches_strict_parser_before_discard_or_delivery(bad):
    row = canonical_bytes(_row(1))
    before = b'{"sections":{"records":{"rows":[' + (row + b",") * (dense._BATCH + 50)
    wire = before + bad + (b"," + row) * 90 + b"]}}}"
    for split in (1, len(before) - 1, len(before) + 2, len(before) + len(bad), len(wire)):
        pieces = wire[:split], wire[split:]
        expected = _parse(_StrictReader, pieces)
        assert _parse(dense._Reader, pieces) == expected
        assert type(expected[0]) is tuple and len(expected[1]) == 1
        assert _read(dense._Reader, pieces) == _read(_StrictReader, pieces)


@pytest.mark.parametrize("key", [b'"0255"', b'"0254"', b'"\\u0030255"'])
def test_mapping_order_cannot_restart_at_batch_boundary(key):
    fields = [b'"%04d":' % i + canonical_bytes(_row(i)) for i in range(380)]
    fields[256] = key + b":0"
    wire = b'{"sections":{"records":{"rows":{' + b",".join(fields) + b"}}}}"
    actual = _parse(dense._Reader, (wire,))
    assert actual == _parse(_StrictReader, (wire,))
    assert actual[0] == (CodecError, "SNAPSHOT_REBUILD_MISMATCH")
    assert len(actual[1]) == 1


def test_per_value_limit_and_exact_encoding_in_guarded_groups(monkeypatch):
    rows = [_row(i) for i in range(350)]
    wire = canonical_bytes({"rows": rows})
    calls = []
    encode = dense.encode_plain

    def capture(group):
        if type(group) is list:
            calls.append(len(group))
        return encode(group)

    monkeypatch.setattr(dense, "encode_plain", capture)
    assert _read(dense._Reader, (wire,)) == ("ok", wire)
    assert calls == [256, 94]
    monkeypatch.setattr(dense, "_MAX_ROW", 32)
    assert _read(dense._Reader, (wire,)) == (CodecError, "PAYLOAD_TOO_LARGE")


def test_literal_in_any_token_region_is_rejected():
    key = sha256(b"edge").digest()
    ref = b'"\xff\0\0\0"'
    illegal = b"-" + b"2" * 64
    for stream in (illegal + ref, ref + illegal, ref + illegal + ref):
        with pytest.raises(CodecError, match="SNAPSHOT_REBUILD_MISMATCH"):
            dense._restore(key, stream, len(stream) + 60 * stream.count(b"\xff"))


def test_literal_hex_after_resolved_reference_does_not_create_a_second_match():
    row = b'{"ids":["' + b"0" * 128 + b'","' + b"1" * 68 + b'"]}'
    dictionary, stream = dense._digest_tokens(row)
    assert dense._restore(dictionary, stream, len(row)) == row
