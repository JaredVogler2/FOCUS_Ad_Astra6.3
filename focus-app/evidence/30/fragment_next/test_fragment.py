"""Offline differential and malformed-input checks for the private trial only."""

from contextvars import Context
from random import Random
from types import SimpleNamespace

import pytest

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import dense_snapshot as dense
from focus.native import PROTOCOL

kernel = pytest.importorskip("focus_native")
if not hasattr(kernel, "checked_ascii_group"):
    pytest.skip("Requires the isolated fragment trial wheel", allow_module_level=True)

_PREFIX = b'{"sections":{"part":{"rows":'
_PATH = ("sections", "part", "rows")
_ROW = canonical_bytes({"a": [{"a": True, "b": None}, 1, -2, 3], "d": "JOB-" + "1" * 64})
_MANY = b",".join([_ROW] * 550)


def _read(source, *, keep=(), batch=None, reader=dense._Reader):
    r = reader(None, set(keep), batch, source=source)
    try:
        body = r.read()
        dense._require(r.i == len(r.data) and not any(r.chunks))
        return ("ok", canonical_bytes(body))
    except (ValueError, OverflowError, RecursionError) as exc:
        return (type(exc), getattr(exc, "code", str(exc)))


def _same(wire, split=None):
    source = (wire,) if split is None else (wire[:split], wire[split:])
    expected = _read(source)
    with dense._discarded_ascii_trial(kernel) as calls:
        assert _read(source) == expected
    return expected, calls


@pytest.mark.parametrize("mapping", [False, True])
@pytest.mark.parametrize("width", [4095, 4096, 4199, 6144, 8192, 65536, 262144])
def test_success_across_splits_and_callbacks(monkeypatch, mapping, width):
    monkeypatch.setattr(dense, "_READ", width)
    rows = [{"a": i, "route": [True, None, -i, "()*:[],}"]} for i in range(890)]
    if mapping:
        rows = {f"{i:06d}": r for i, r in enumerate(rows)}
    wire = _PREFIX + canonical_bytes(rows) + b"}}}"
    result, counts = _same(wire)
    assert result == ("ok", b'{"sections":{}}')
    if width == 262144:
        assert counts["entries"] == 890 and counts["groups"] == 4

    class Consumer:
        paths = frozenset({_PATH})

        def __init__(self):
            self.seen = []

        def __call__(self, path, group):
            self.seen.append((path, len(group), canonical_bytes(group)))

    observer = Consumer()
    ref = Consumer()
    expected = _read((wire,), batch=ref)
    with dense._discarded_ascii_trial(kernel) as counts:
        assert _read((wire,), batch=observer) == expected
        assert observer.seen == ref.seen
        assert [n for _, n, _ in ref.seen] == [256, 256, 256, 122]
        assert _read((wire,), keep={_PATH}) == ("ok", wire)
        assert _read((wire,), keep={_PATH[:-1]}) == ("ok", wire)
        assert not any(counts.values())


@pytest.mark.parametrize(
    "bad",
    [
        b'{"a":1,"a":2}',
        b'{"a":0,"\\u0061":1}',
        b'{"z":0,"a":1}',
        b'{"n":[1,{"b":2,"a":0}]}',
        b'{"x":1,"x":2,"y":3.5}',
        b'{"a" :1}',
        b'{"a":[false,]}',
        b'{"a":0,}',
        b'{"q":"\\u0041"}',
        b'{"a":"\\udfff"}',
        b'{"a":"\\/"}',
        b'{"a":"\x01"}',
        b"0.1",
        b"-0",
        b"01",
        b"1e2",
        b"+1",
        b"1.",
        b"NaN",
        b"false!",
        b"Infinity",
        b"-Infinity",
        b"1] ",
        b"null]",
        b"1,",
        b"[}",
        b"[]]",
        b'"unfinished',
        b"1" * 5000,
    ],
)
def test_diagnostic_parity_after_verified_prefix(bad):
    before = _PREFIX + b"[" + _MANY + b","
    wire = before + bad + b"," + _MANY + b"]}}}"
    for split in (None, len(before) - 1, len(before), len(before) + 1, len(before) + len(bad) - 1):
        result, counts = _same(wire, split)
        assert result[0] != "ok" and counts["entries"] >= 512


@pytest.mark.parametrize("key", [b'"0255"', b'"0001"', b'"\\u0030256"'])
def test_outer_key_order_across_groups_and_fragments(key):
    entries = [b'"%04d":' % i + _ROW for i in range(500)]
    entries[256] = key + b":null"
    wire = _PREFIX + b"{" + b",".join(entries) + b"}}}}"
    for split in (None, wire.index(entries[256]), wire.index(entries[256]) + 4):
        result, counts = _same(wire, split)
        assert result[0] == CodecError and counts["entries"] >= 256


def test_unknown_syntax_and_utf8_use_python():
    escaped = canonical_bytes(['"', "\\", "\u0000", "\n", "/", chr(127), 10**100])
    unicode = canonical_bytes(["é", "東京😀"])
    deep = b"[" * 32 + b"1" + b"]" * 32
    for item in (escaped, unicode, deep):
        wire = _PREFIX + b"[" + _MANY + b"," + item + b"," + _MANY + b"]}}}"
        for split in range(len(item) + 1):
            result, _ = _same(wire, wire.index(item) + split)
            assert result[0] == "ok"
        assert kernel.checked_ascii_group(item.decode() + "]", 0, False, 256, dense._MAX_ROW) is None


def test_max_width_is_per_key_or_per_value(monkeypatch):
    width = 64
    monkeypatch.setattr(dense, "_MAX_ROW", width)
    for delta in (0, 1):
        key = b'"' + b"k" * (width - 2 + delta) + b'"'
        item = b"[" + b"1" * (width - 2 + delta) + b"]"
        for row in (key + b":null", b'"k":' + key, b'"k":' + item):
            rest = b",".join(b'"z%04d":0' % i for i in range(480))
            wire = _PREFIX + b'{"a":0,' + row + b"," + rest + b"}}}}"
            result, counts = _same(wire)
            assert result == (
                (CodecError, "PAYLOAD_TOO_LARGE") if delta else ("ok", b'{"sections":{}}')
            )
            assert counts["entries"] > 0
        row = key + b":" + key + b"}"
        reply = kernel.checked_ascii_group(row.decode(), 0, True, 256, width)
        assert (reply is not None) == (delta == 0)


def test_private_scope_only_and_fallback():
    wire = _PREFIX + b"[" + _MANY + b"]}}}"
    with dense._discarded_ascii_trial(kernel) as trial:
        assert Context().run(dense._DISCARD_TRIAL.get) is None

        class Derived(dense._Reader):
            pass

        assert _read((wire,), reader=Derived)[0] == "ok"
        assert not any(trial.values())
        with dense._discarded_ascii_trial(None) as off:
            assert _read((wire,))[0] == "ok" and not any(off.values())
        assert _read((wire,))[0] == "ok" and trial["entries"] == 550
    assert dense._DISCARD_TRIAL.get() is None
    wrong = SimpleNamespace(PROTOCOL=True, checked_ascii_group=pytest.fail)
    with dense._discarded_ascii_trial(wrong) as counts:
        assert _read((wire,))[0] == "ok" and not any(counts.values())


@pytest.mark.parametrize(
    "bad", [True, (), (2, 0, 0, 0, 0), (2, 1, 1, 1, 1), (2**50, 1, 0, 0, 0), (1, False, 0, 0, 0), None]
)
def test_bad_result_replays_at_original_offset(bad):
    wire = _PREFIX + b"[" + _MANY + b',{"q":0,"q":1}]}}}'
    ref = _read((wire,))
    broken = SimpleNamespace(PROTOCOL=PROTOCOL, checked_ascii_group=lambda *a: bad)
    with dense._discarded_ascii_trial(broken) as c:
        assert _read((wire,)) == ref
        assert c["declined"] > 0 and c["entries"] == 0


def test_resealed_noncanonical_frame_and_tail():
    logical = _PREFIX + b"[" + _MANY + b"]}}}"
    wire = dense.encode(strict_loads(logical))
    with dense._discarded_ascii_trial(kernel) as c:
        assert dense.document(wire, keep=set()) == {"sections": {}}
        assert c["entries"] == 550
        bad = logical.replace(b'"a":[', b'"a": [', 1)
        forged = b"".join(dense.framed_parts([bad], dense.START, dense._BLOCK))
        for blob in (
            forged,
            wire[:-1],
            wire + b" ",
            wire.replace(b'"schema_version":2', b'"schema_version":3'),
        ):
            with pytest.raises(CodecError):
                dense.document(blob, keep=set())


def test_randomized_accepted_prefixes_reproduce_exact_encoding():
    rng = Random(2601027)

    def value(depth):
        if not depth or rng.randrange(3) == 0:
            return rng.choice(
                (None, True, False, rng.randint(-(10**16), 10**16), "col: [,]{}", "", "payload" * 5)
            )
        if rng.randrange(2):
            return [value(depth - 1) for _ in range(rng.randrange(4))]
        return {str(i): value(depth - 1) for i in range(rng.randrange(4))}

    accepted = 0
    for _ in range(1500):
        mapping = bool(rng.randrange(2))
        entries = [value(4) for _ in range(rng.randint(1, 7))]
        group = {f"{i:03d}": v for i, v in enumerate(entries)} if mapping else entries
        wire = canonical_bytes(group).decode()
        pos = rng.randint(1, len(wire) - 1)
        for sample in (
            wire,
            wire[:pos],
            wire[:pos] + chr(rng.randrange(128)) + wire[pos + 1 :],
            wire[:pos] + wire[pos + 1 :],
        ):
            max_rows = rng.randint(1, 7)
            width = rng.randint(4, 700)
            reply = kernel.checked_ascii_group(sample, 1, mapping, max_rows, width)
            if reply is None:
                continue
            stop, n, end, left, right = reply
            accepted += 1
            close = "}" if mapping else "]"
            assert sample[stop] in (",", close)
            prefix = sample[:stop] + close
            decoded = strict_loads(prefix)
            assert canonical_bytes(decoded) == prefix.encode()
            assert 0 < len(decoded) == n <= max_rows
            if mapping:
                assert sample[1:end] == canonical_bytes(next(iter(decoded))).decode()
                assert sample[left:right] == canonical_bytes(next(reversed(decoded))).decode()
                assert all(len(canonical_bytes(k)) <= width for k in decoded)
            assert all(
                len(canonical_bytes(v)) <= width for v in (decoded.values() if mapping else decoded)
            )
    assert accepted > 1500


def test_wrong_type_count_limit_and_mixed_delimiters():
    data = '[{"m":1}]'
    for args in (
        (data, -1, False, 256, 8192),
        (data, 1, False, 0, 8192),
        (data, 1, False, 257, 8192),
        (data, 1, False, 256, -1),
        (data, 1, False, 256, 1 << 24),
        (data, 1, False, True, 8192),
        (data, 1, 0, 256, 8192),
        (data.encode(), 1, False, 256, 8192),
        (data, 1 << 254, False, 256, 8192),
        (data, 1, True, 256, 8192),
        (data[:-1] + "}", 1, False, 256, 8192),
        (data + " " * (1 << 20), 1, False, 256, 8192),
    ):
        assert kernel.checked_ascii_group(*args) is None


def test_unchanged_failure_order_without_extra_pull():
    def chunks():
        yield _PREFIX + b"[" + _MANY + b',[{"x":0,"x":1},0.5],'
        pytest.fail("should reject duplicate before next fragment")

    expected = _read(chunks())
    with dense._discarded_ascii_trial(kernel) as counts:
        assert _read(chunks()) == expected
        assert expected[1] == "DUPLICATE_JSON_KEY" and counts["entries"] >= 512
