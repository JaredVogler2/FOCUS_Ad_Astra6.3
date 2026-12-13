"""Independent byte, schema and hostile-frame checks for opt-in section storage."""

import struct
from base64 import b64decode, b64encode
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from types import MappingProxyType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from focus.codec import CodecError, canonical_bytes, strict_loads
from focus.data import section_codec as codec
from focus.data.section_codec import Limits, decode_section, encode_section, iter_decoded
from focus.ids import JobKey, PhaseKey


def _reference(value):
    raw = canonical_bytes(value)
    frame = encode_section(value)
    assert canonical_bytes(strict_loads(frame)) == frame
    assert strict_loads(frame)["raw_sha256"] == sha256(raw).hexdigest()
    chunks = tuple(
        iter_decoded(frame, expected_sha256=sha256(frame).hexdigest(), limits=Limits(chunk_bytes=17))
    )
    assert max(map(len, chunks)) <= 17
    assert b"".join(chunks) == raw
    assert decode_section(frame) == strict_loads(raw)
    assert encode_section(decode_section(frame)) == frame
    return frame


@pytest.mark.parametrize(
    "value",
    [
        None,
        False,
        True,
        [],
        {},
        [[{}, []], {"x": {}, "z": [[]]}],
        "漢字 \U0001f600 \t\r\n\b \u0000 é e\u0301 ",
        "x" * 70000,
        2**127 + 1,
        {"name": None, "empty": "", "started": False, "n": [-2, 0, 1, False, True], "x": {}},
        {"A" * 48: 1, "B" * 49: 2, "-": None, "": 0, "Ι": [{}], "\u0000": "t", "\n": 0},
        {"x": [{}, {"a": []}, {"x": {}}, {}], "z": 1},
        {
            "a": Decimal("1.00"),
            "b": Decimal("1.0"),
            "c": Fraction(-5, 9),
            "d": Fraction(1, 1),
            "e": date(2030, 1, 2),
            "f": datetime(2030, 1, 2, 3, 4, 5, 6, UTC),
            "g": datetime(2030, 1, 2, 3, 4, 5, 6, timezone(timedelta(hours=-7))),
        },
        {
            "jobs": (
                JobKey("DEMO", "787", 1301, "abc", None, None, None, None),
                PhaseKey(JobKey("DEMO", "787", 1302, "abc", None, None, None, None), "WORK", 0),
            )
        },
        (frozenset({"x", "y", "z"}), MappingProxyType({"x": [Fraction(1, 2)]})),
        ["JOB-" + "ab" * 32, "PHS-" + "ab" * 32, "ab" * 32, "ABCDEF123456-" + "cd" * 32],
        [[], {}, {"a": [[], {}, 1]}, {"": {}}, [None, [], []]],
        {"a": [{}] * 1024, "x": [True, None] * 2400, "z": []},
        [{"seq": n % 276, "v": False, "name": "s" + str(n % 5)} for n in range(777)],
    ],
)
def test_exact_replay_across_types_and_chunk_boundaries(value):
    _reference(value)


def test_deterministic_frame_and_stable_sha():
    v = {"x": ["x", 1, None, Fraction(-2, 3), "PHS-" + "ab" * 32, "x", True], "empty": [{}, []]}
    frame = _reference(v)
    assert (
        sha256(frame).hexdigest() == "78214d712e5b68896720caf881302d48f40a4d9383ff8c5a2a1c0cae36ff5838"
    )
    assert frame == encode_section(dict(reversed(list(v.items()))))
    assert len({encode_section(x) for x in [False, None, 0, "", [], {}]}) == 6


_leaf = st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=20))
_nested = st.recursive(
    _leaf,
    lambda child: st.one_of(
        st.lists(child, max_size=8), st.dictionaries(st.text(max_size=5), child, max_size=8)
    ),
    max_leaves=60,
)


@settings(max_examples=120, deadline=None)
@given(_nested)
def test_generated_canonical_trees(value):
    _reference(value)


@pytest.mark.parametrize(
    "value", [1.0, float("nan"), datetime(2026, 1, 1), {7: "a"}, {"s": "\ud800"}, set()]
)
def test_source_errors_preserved(value):
    with pytest.raises(CodecError):
        encode_section(value)


def _resign(frame, change, source=None):
    header = strict_loads(frame)
    body = change(bytearray(b64decode(header["packed"])))
    header["packed"] = b64encode(body).decode("ascii")
    header["packed_sha256"] = sha256(body).hexdigest()
    if source is not None:
        header["raw_bytes"] = len(source)
        header["raw_sha256"] = sha256(source).hexdigest()
    return canonical_bytes(header)


def _reject(frame, code=None, **kwargs):
    with pytest.raises(CodecError, match=code):
        next(iter_decoded(frame, **kwargs))


@pytest.mark.parametrize(
    "edit",
    [
        {"raw_bytes": True},
        {"raw_bytes": -1},
        {"raw_bytes": 0},
        {"schema_version": 1},
        {"schema_version": True},
        {"schema_version": "2"},
        {"codec": "experiment-2"},
        {"raw_sha256": "0" * 64},
        {"packed_sha256": "0" * 64},
        {"payload": None},
        {"packed": "_"},
    ],
)
def test_header_shape_and_seals(edit):
    header = strict_loads(encode_section(["first", "second", "last"]))
    _reject(canonical_bytes({**header, **edit}))


def test_tampering_or_bad_padding_rejected_before_any_early_chunk():
    frame = encode_section(["first"] * 512 + ["last"])
    _reject(frame, expected_sha256=sha256(frame + b"x").hexdigest())
    _reject(frame, expected_sha256="a")
    for other in (frame[:-1], frame + b"\n", b" " + frame, b'{"codec":"focus-section-2",' + frame[1:]):
        _reject(other)
    _reject(_resign(frame, lambda b: b + b"trailing"), limits=Limits(chunk_bytes=1))
    _reject(_resign(frame, lambda b: b[:-1]), limits=Limits(chunk_bytes=1))
    _reject(_resign(frame, lambda b: b.replace(b'"last"', b'"evil"')), limits=Limits(chunk_bytes=1))
    # The lower 2 pad bits carry no information. Alternative spellings must fail.
    for i in range(3):
        h = strict_loads(encode_section("x" * i))
        if not h["packed"].endswith("="):
            continue
        text = h["packed"].rstrip("=")
        chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
        h["packed"] = text[:-1] + chars[chars.index(text[-1]) + 1] + h["packed"][len(text) :]
        _reject(canonical_bytes(h), "NONCANONICAL_SECTION")
        break
    else:
        pytest.fail("test requires padding")


def _field(value):
    return struct.pack("<I", len(value)) + value


def _constant(n, key):
    return struct.pack("<IBIBI", n, 0, key, 0, 0)


def _build(tokens, controls, tail, series=b""):
    raw = struct.pack("<III", len(tokens), len(controls), len(tokens))
    return (
        raw
        + b"".join(b"\x00" + _field(t) for t in tokens)
        + b"".join(_field(p) for p in (*controls, tail))
        + series
    )


@pytest.mark.parametrize(
    "tail",
    [
        b"[}",
        b"{}{}",
        b"{,}",
        b"[[],]",
        b"[[",
        b"]",
        b'{"x":[],"x":{}}',
        b'{"z":[],"a":[]}',
        b"[true]",
        b'{"a" :[]}',
        b"  []",
        b'{"a":}',
        b"[{}{}]",
    ],
)
def test_resealed_invalid_empty_grammar(tail):
    _reject(_resign(encode_section([]), lambda _: _build([], [], tail), tail))


@pytest.mark.parametrize(
    "token",
    [
        b"-0",
        b"+1",
        b"1.0",
        b"truefalse",
        b'""\n',
        b"\xff",
        b'"\\u0061"',
        b'"\\udfff"',
        b'"JOB-' + b"ab" * 32 + b'"',
        b"[]",
        b"{}",
        b'0,"injection"',
    ],
)
def test_resealed_tokens_must_be_canonical_scalars(token):
    data = _build([token], [b""], b"", _constant(1, 0) * 2)
    _reject(_resign(encode_section(1), lambda _: data, token))


@pytest.mark.parametrize(("left", "right"), [("a", "a"), ("z", "a"), ("ë", "é"), ("ç", "ç")])
def test_resealed_duplicate_and_unsorted_keys(left, right):
    if left.isascii():
        old = encode_section({"a": 1, "b": 2})
        first, second = b'"a":', b'"b":'
    else:
        old = encode_section({"ç": 1, "é": 2})
        first, second = canonical_bytes("ç"), canonical_bytes("é")
    source = b"{" + canonical_bytes(left) + b":1," + canonical_bytes(right) + b":2}"

    def replace(d):
        suffix = b":" if left.isascii() else b""
        return d.replace(first, canonical_bytes(left) + suffix).replace(
            second, canonical_bytes(right) + suffix
        )

    _reject(_resign(old, replace, source))


def test_static_key_cannot_have_dynamic_encoding():
    original = encode_section({"-": 1})
    _reject(_resign(original, lambda d: d.replace(b'"-"', b'"x"'), b'{"x":1}'), "NONCANONICAL_SECTION")


def test_duplicate_dictionary_overwide_series_and_dishonest_counts():
    frame = encode_section([1, 2])
    _reject(_resign(frame, lambda d: d[:4] + struct.pack("<I", 2**32 - 1) + d[8:]))
    _reject(_resign(frame, lambda d: d[:8] + struct.pack("<I", 2**32 - 1) + d[12:]))
    _reject(_resign(frame, lambda d: d[:12] + b"\xff" + d[13:]))
    _reject(_resign(frame, lambda d: d.replace(_field(b"2"), _field(b"1")), b"[1,1]"))
    _reject(_resign(frame, lambda d: d[:-14] + _constant(1, 99)))
    _reject(_resign(frame, lambda d: d[:-14] + _constant(2, 0)))
    # Same logical JSON, but the one-element order series cannot use width 2.
    data = _build([b"1"], [b""], b"", struct.pack("<IBIBIH", 1, 2, 0, 0, 0, 0) + _constant(1, 0))
    _reject(_resign(encode_section(1), lambda _: data), "NONCANONICAL_SECTION")


@pytest.mark.parametrize(
    ("v", "bounds"),
    [
        ({"a": 1, "b": 2}, {"events": 1}),
        ([1, 2], {"dictionary": 1}),
        ([1, 2], {"prefixes": 1}),
        ({"aaa": None}, {"scalar_bytes": 4}),
        ("hello", {"scalar_bytes": 6}),
        ([[], []], {"prefix_bytes": 4}),
        ([[], []], {"containers": 2}),
        ([[[123]]], {"depth": 2}),
        ({"a": 1}, {"raw_bytes": 6}),
        ([1, 2, 3], {"frame_bytes": 12}),
    ],
)
def test_read_and_write_limits(v, bounds):
    limits = Limits(**bounds)
    _reject(encode_section(v), "SECTION_LIMIT_EXCEEDED", limits=limits)
    with pytest.raises(CodecError, match="SECTION_LIMIT_EXCEEDED"):
        encode_section(v, limits=limits)


def test_invalid_and_exact_limits():
    for n in (0, 1.0, -1, True, 2**31):
        with pytest.raises(CodecError):
            Limits(events=n)
    frame = encode_section({"a": "x"})
    limits = Limits(
        frame_bytes=len(frame),
        raw_bytes=9,
        events=1,
        prefixes=1,
        depth=1,
        containers=1,
        scalar_bytes=3,
        chunk_bytes=1,
    )
    assert encode_section({"a": "x"}, limits=limits) == frame
    assert decode_section(frame, limits=limits) == {"a": "x"}
    _reject(frame, "SECTION_LIMIT_EXCEEDED", limits=Limits(frame_bytes=len(frame) - 1))
    assert b"".join(iter_decoded(encode_section([]))) == b"[]"


def test_streaming_verification_never_parses_the_expanded_tree(monkeypatch):
    original = codec.strict_loads
    raw = [{"x": "repeated", "seq": i % 40, "id": "JOB-" + "00" * 32} for i in range(2049)]
    frame = encode_section(raw)

    def scalar_only(token):
        assert len(token) < 30 and not token.startswith((b"[", b"{"))
        return original(token)

    monkeypatch.setattr(codec, "strict_loads", scalar_only)
    assert b"".join(iter_decoded(frame, limits=Limits(chunk_bytes=113))) == canonical_bytes(raw)


def test_series_tiles_symbols_and_padding():
    values = [1_000_000, 1, 2, 3, 4, 5, 6, 7] * 400 + [1_000_000]
    raw = codec._encode_series(values)
    stream = codec._Reader(raw)
    assert list(codec._decode_series(stream, len(values), 1_000_001)) == values
    assert stream.at == len(raw)
    for offset in (4, 9, 13, -1):
        changed = bytearray(raw)
        changed[offset] = 255
        with pytest.raises(CodecError):
            codec._decode_series(codec._Reader(changed), len(values), 1_000_001)


def test_no_aliases_in_resealed_single_bit_corruption():
    # Leave logical source hash fixed. Re-sign each packed payload after a
    # single-bit edit. Unused fields or padding must not permit aliases.
    for value in ([], {"x": 1, "y": 1}, ["PHS-" + "ab" * 32, True, False, [], {}]):
        frame = encode_section(value)
        original = b64decode(strict_loads(frame)["packed"])
        for at in range(len(original)):
            changed = bytearray(original)
            changed[at] ^= 1
            _reject(_resign(frame, lambda _, body=changed: body))


def test_invalid_expansion_refused_before_series_allocation(monkeypatch):
    record = encode_section([1])

    def count(data):
        data[8:12] = struct.pack("<I", 5_000_000)
        return data

    def forbidden(*args):
        pytest.fail("Allocated an impossible number of tokens")

    monkeypatch.setattr(codec, "_decode_series", forbidden)
    _reject(_resign(record, count))


def test_input_does_not_depend_on_internal_batch(monkeypatch):
    value = {"a": [], "b": {'quoted"': 17, "x": True}, "middle": [1, [], {}] * 341, "z": {"ü": []}}
    expected = encode_section(value)
    old = codec.canonical_chunks
    for n in (1, 2, 7, 128, 1024):
        monkeypatch.setattr(codec, "canonical_chunks", lambda v, batch=n: old(v, batch=batch))
        assert encode_section(value) == expected


@pytest.mark.parametrize(("maximum", "width"), [(255, 1), (256, 2), (65535, 2), (65536, 4)])
def test_global_width_boundaries(maximum, width):
    series = codec._encode_series([0, maximum])
    assert series == struct.pack("<IBIBI", 2, width, 0, 0, 0) + bytes(width) + maximum.to_bytes(
        width, "little"
    )
    assert list(codec._decode_series(codec._Reader(series), 2, maximum + 1)) == [0, maximum]
    with pytest.raises(CodecError):
        codec._decode_series(codec._Reader(series), 2, maximum)


def test_reordered_tables_and_unused_symbols():
    # Replace the scalar table order and reverse all its references. The
    # source is identical, but the dictionary no longer uses encounter order.
    data = _build(
        [b"2", b"1"],
        [b"[", b","],
        b"]",
        struct.pack("<IBIBIBB", 2, 1, 0, 0, 0, 0, 1) + _constant(1, 1) + _constant(1, 0),
    )
    _reject(_resign(encode_section([1, 2]), lambda _: data), "NONCANONICAL_SECTION")
    data = _build(
        [b"1", b"2"],
        [b"[", b","],
        b"]",
        struct.pack("<IBIBIBB", 2, 1, 0, 0, 0, 0, 1) + _constant(1, 0) * 2,
    )
    _reject(_resign(encode_section([1, 1]), lambda _: data), "NONCANONICAL_SECTION")
