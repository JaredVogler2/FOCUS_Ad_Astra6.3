"""Optional, lossless V2 section frames. No storage or scheduling policy lives here.

The frame identity is SHA-256 of the entire canonical JSON frame. A separately
trusted expected_sha256 binds it to its owner. Embedded digests alone detect
accidental damage. A replacement frame can also replace both embedded digests.

Each scalar is the exact token emitted by focus.codec. Prefixes consist only
of JSON punctuation and short ASCII object keys. Encounter order assigns IDs.
One integer stream gives the prefix order, and one per prefix gives scalar IDs.
All integer fields are little-endian. See evidence/20/sections for the layout.
"""

from __future__ import annotations

import re
import struct
import sys
from array import array
from base64 import b64decode, b64encode
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, fields
from hashlib import sha256

from focus.codec import CodecError, canonical_bytes, canonical_chunks, require_hashes, strict_loads

_VERSION = "focus-section-2"
_U32 = struct.Struct("<I")
_SERIES = struct.Struct("<IBIBI")
_CODES = {1: "B", 2: "H", 4: "I"}
_IDENTIFIER = rb'"[A-Za-z_][A-Za-z_0-9]{0,47}"'
_CONTROL = re.compile(_IDENTIFIER + rb":|[][{},:]")
# canonical_chunks emits only complete tokens. A chunk can end after a key and
# colon, or contain nothing but punctuation. Carry these to the next scalar.
_TOKENS = re.compile(
    rb"((?:[][{},:]++|" + _IDENTIFIER + rb":)*+)"
    rb'("[^"\\]*+(?:\\.[^"\\]*+)*+"|-?[0-9]++|true|false|null)?'
)
_DIGEST = re.compile(rb'"((?:[A-Z0-9]{1,12}-)?)([a-f0-9]{64})"')
# An exact, fixed-width field schema avoids building a tree from untrusted
# metadata or accepting a hostile array/nesting bomb as a header.
_FRAME = re.compile(
    rb'\{"codec":"focus-section-2","packed":"([A-Za-z0-9+/]++={0,2})",'
    rb'"packed_sha256":"([0-9a-f]{64})","raw_bytes":([1-9][0-9]{0,9}),'
    rb'"raw_sha256":"([0-9a-f]{64})","schema_version":2\}'
)


class SectionError(CodecError):
    """Only stable reason codes leave this layer. Never log scalar contents."""


def _require(ok, code="INVALID_SECTION"):
    if not ok:
        raise SectionError(code)


def _bound(ok):
    _require(ok, "SECTION_LIMIT_EXCEEDED")


@dataclass(frozen=True, slots=True)
class Limits:
    """Trusted per-frame bounds. The parent application also needs a fleet limit."""

    frame_bytes: int = 32 << 20
    raw_bytes: int = 160 << 20
    scalar_bytes: int = 1 << 20
    prefix_bytes: int = 1 << 20
    dictionary: int = 250_000
    prefixes: int = 4096
    events: int = 5_000_000
    containers: int = 1_000_000
    depth: int = 96
    chunk_bytes: int = 512 << 10

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            _require(type(value) is int and 1 <= value <= field.default, "INVALID_SECTION_LIMIT")


DEFAULT_LIMITS = Limits()


def _width(maximum):
    return 1 if maximum < 256 else 2 if maximum < 65536 else 4


def _little(width, values):
    result = array(_CODES[width], values)
    _require(result.itemsize == width, "SECTION_PLATFORM_UNSUPPORTED")
    if sys.byteorder != "little":
        result.byteswap()
    return result.tobytes()


def _tile(data, size):
    entries = {}
    codes = array("I")
    for start in range(0, len(data), size):
        part = data[start : start + size].ljust(size, b"\x00")
        codes.append(entries.setdefault(part, len(entries)))
    return len(entries), b"".join(entries) + _little(_width(len(entries) - 1), codes)


def _encode_series(values):
    """Try local IDs only if narrower. Ties prefer global, then raw before tiles 8, 24."""
    n = len(values)
    top = max(values)
    if top == min(values):
        return _SERIES.pack(n, 0, top, 0, 0)
    best = None
    for local in (False, True):
        if local:
            if top < 256:
                break
            lookup = {}
            seq = array("I", (lookup.setdefault(v, len(lookup)) for v in values))
            size = len(lookup)
            width = _width(size - 1)
            if width >= _width(top) or size * 4 >= len(best):
                break
            symbols = _little(4, lookup)
        else:
            seq = values
            size = 0
            width = _width(top)
            symbols = b""
        raw = _little(width, seq)
        if best is None or len(raw) + len(symbols) + _SERIES.size < len(best):
            best = _SERIES.pack(n, width, size, 0, 0) + symbols + raw
        if n >= 128:
            for block in (8, 24):
                tiles, body = _tile(raw, block * width)
                if len(body) + len(symbols) + _SERIES.size < len(best):
                    best = _SERIES.pack(n, width, size, block, tiles) + symbols + body
    return best


def _literal(token):
    match = _DIGEST.fullmatch(token)
    if match:
        prefix = match[1]
        return bytes((1 + len(prefix),)) + prefix + bytes.fromhex(match[2].decode("ascii"))
    return b"\x00" + _U32.pack(len(token)) + token


class _Reader:
    def __init__(self, raw):
        self.data = memoryview(raw)
        self.at = 0

    def take(self, n):
        end = self.at + n
        _require(0 <= n and end <= len(self.data))
        part = self.data[self.at : end]
        self.at = end
        return part

    def count(self):
        return _U32.unpack(self.take(4))[0]

    def field(self, maximum):
        length = self.count()
        _bound(length <= maximum)
        return bytes(self.take(length))


def _numbers(width, raw):
    result = array(_CODES[width])
    _require(result.itemsize == width, "SECTION_PLATFORM_UNSUPPORTED")
    result.frombytes(raw)
    if sys.byteorder != "little":
        result.byteswap()
    return result


def _decode_series(reader, count, limit):
    """The caller bounds the decoded count *before* any expansion."""
    start = reader.at
    n, width, size, block, k = _SERIES.unpack(reader.take(_SERIES.size))
    _require(n == count and 0 < n)
    if width == 0:
        _require(size < limit and block == k == 0)
        return array("I", [size]) * n
    _require(width in _CODES and size <= min(limit, n) and block in (0, 8, 24))
    symbols = _numbers(4, reader.take(4 * size))
    if symbols:
        _require(max(symbols) < limit)
    if block:
        slots = (n + block - 1) // block
        _require(1 <= k <= slots)
        unit = block * width
        table = reader.take(k * unit)
        code_width = _width(k - 1)
        refs = _numbers(code_width, reader.take(slots * code_width))
        _require(max(refs) < k)
        data = bytearray()
        for ref in refs:
            data.extend(table[ref * unit : (ref + 1) * unit])
        _require(not any(data[n * width :]))
        data = memoryview(data)[: n * width]
    else:
        _require(k == 0)
        data = reader.take(n * width)
    values = _numbers(width, data)
    _require(max(values) < (size or limit))
    if symbols:
        values = array("I", (symbols[i] for i in values))
    # Reject aliases, over-wide numbers, unused symbols and alternate tilings.
    _require(reader.data[start : reader.at] == _encode_series(values), "NONCANONICAL_SECTION")
    return values


# The stack stores None for an array, False for a new object, and the previous
# decoded key for a nonempty object. Strict ordering also proves uniqueness.
_VALUE, _ARRAY_START, _OBJECT_START, _KEY, _COLON, _END, _DONE = range(7)
_STATIC = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]{0,47}")
_ATOM = re.compile(rb'"[^"\\]*+(?:\\.[^"\\]*+)*+"|-?(?:0|[1-9][0-9]*+)|true|false|null')


def _controls(prefix):
    at = 0
    while at < len(prefix):
        match = _CONTROL.match(prefix, at)
        _require(match is not None)
        atom = match[0]
        yield atom if len(atom) == 1 else atom[1:-2].decode("ascii")
        at = match.end()


class _Syntax:
    """Validate one sorted UTF-8 JSON value without constructing its object tree."""

    def __init__(self, limits):
        self.limits = limits
        self.state = _VALUE
        self.stack = []
        self.cache = {}
        self.containers = 0

    def feed(self, prefix, token):
        stack = self.stack
        state = self.state
        if prefix:
            controls = self.cache.get(prefix)
            if controls is None:
                if len(prefix) <= 128:
                    controls = self.cache[prefix] = tuple(_controls(prefix))
                else:
                    controls = _controls(prefix)
            if state == _END and token is not None:
                # The common case within a record or a flat array. No transition
                # needed after a comma, an optional fixed key and the next value.
                if controls == (b",",) and stack[-1] is None:
                    return
                if (
                    isinstance(controls, tuple)
                    and len(controls) == 2
                    and controls[0] == b","
                    and type(controls[1]) is str
                ):
                    previous = stack[-1]
                    _require(type(previous) is str and previous < controls[1])
                    _bound(len(controls[1]) + 2 <= self.limits.scalar_bytes)
                    stack[-1] = controls[1]
                    return
            for symbol in controls:
                if symbol == b",":
                    _require(state == _END)
                    state = _VALUE if stack[-1] is None else _KEY
                elif symbol in (b"{", b"["):
                    _require(state in (_VALUE, _ARRAY_START))
                    self.containers += 1
                    _bound(len(stack) < self.limits.depth and self.containers <= self.limits.containers)
                    if symbol == b"{":
                        stack.append(False)
                        state = _OBJECT_START
                    else:
                        stack.append(None)
                        state = _ARRAY_START
                elif symbol == b":":
                    _require(state == _COLON)
                    state = _VALUE
                elif symbol in (b"}", b"]"):
                    _require(state in (_END, _ARRAY_START, _OBJECT_START) and stack)
                    _require((symbol == b"]") == (stack.pop() is None))
                    state = _END if stack else _DONE
                else:
                    _require(state in (_OBJECT_START, _KEY))
                    _require(stack[-1] is False or stack[-1] < symbol)
                    _bound(len(symbol) + 2 <= self.limits.scalar_bytes)
                    stack[-1] = symbol
                    state = _VALUE
        if token is None:
            _require(state == _DONE and not stack)
        elif state in (_OBJECT_START, _KEY):
            _require(token.startswith(b'"'))
            name = strict_loads(token)
            _require(type(name) is str and not _STATIC.fullmatch(name), "NONCANONICAL_SECTION")
            _require(stack[-1] is False or stack[-1] < name)
            stack[-1] = name
            state = _COLON
        else:
            _require(state in (_VALUE, _ARRAY_START))
            state = _END if stack else _DONE
        self.state = state


def _profile(prefix, limits):
    """Cache only structural limits on encode. Canonical chunks own JSON syntax."""
    depth = peak = containers = 0
    for symbol in _controls(prefix):
        if symbol in (b"{", b"["):
            depth += 1
            peak = max(peak, depth)
            containers += 1
        elif symbol in (b"}", b"]"):
            depth -= 1
        elif isinstance(symbol, str):
            _bound(len(symbol) + 2 <= limits.scalar_bytes)
    return depth, peak, containers


def _encode(value, limits):
    ids = {}
    literals = []
    prefixes = {}
    profiles = []
    streams = []
    order = array("I")
    digest = sha256()
    raw_size = budget = depth = containers = 0
    pending = bytearray()
    total = 0
    for chunk in canonical_chunks(value):
        total += len(chunk)
        _bound(total <= limits.raw_bytes)
        digest.update(chunk)
        # The source emits only complete JSON tokens. A chunk can end with a
        # control sequence. Carry it forward to the next scalar or the tail.
        for prefix, token in _TOKENS.findall(chunk):
            if not token:
                pending.extend(prefix)
                _bound(len(pending) <= limits.prefix_bytes)
                continue
            if pending:
                pending.extend(prefix)
                prefix = bytes(pending)
                pending.clear()
            raw_size += len(prefix) + len(token)
            key = prefixes.get(prefix)
            if key is None:
                key = len(prefixes)
                _bound(key < limits.prefixes and len(prefix) <= limits.prefix_bytes)
                prefixes[prefix] = key
                budget += 4 + len(prefix)
                profiles.append(_profile(prefix, limits))
                streams.append(array("I"))
            delta, peak, added = profiles[key]
            containers += added
            if (
                depth + peak > limits.depth
                or containers > limits.containers
                or len(order) >= limits.events
            ):
                raise SectionError("SECTION_LIMIT_EXCEEDED")
            depth += delta
            index = ids.get(token)
            if index is None:
                index = len(ids)
                _bound(index < limits.dictionary and len(token) <= limits.scalar_bytes)
                ids[token] = index
                atom = _literal(token)
                budget += len(atom)
                literals.append(atom)
            if budget > limits.frame_bytes:
                raise SectionError("SECTION_LIMIT_EXCEEDED")
            order.append(key)
            streams[key].append(index)
    tail = bytes(pending)
    raw_size += len(tail)
    delta, peak, added = _profile(tail, limits)
    _bound(depth + peak <= limits.depth and containers + added <= limits.containers)
    _require(depth + delta == 0 and raw_size == total)
    data = bytearray(_U32.pack(len(ids)) + _U32.pack(len(prefixes)) + _U32.pack(len(order)))
    for atom in literals:
        data.extend(atom)
    for controls in (*prefixes, tail):
        data.extend(_U32.pack(len(controls)))
        data.extend(controls)
    if order:
        for stream in (order, *streams):
            data.extend(_encode_series(stream))
            _bound(len(data) <= limits.frame_bytes)
    _bound(4 * ((len(data) + 2) // 3) <= limits.frame_bytes)
    frame = canonical_bytes(
        {
            "schema_version": 2,
            "codec": _VERSION,
            "raw_bytes": raw_size,
            "raw_sha256": digest.hexdigest(),
            "packed": b64encode(data).decode("ascii"),
            "packed_sha256": sha256(data).hexdigest(),
        }
    )
    _bound(len(frame) <= limits.frame_bytes)
    return frame


def encode_section(value: object, *, limits: Limits = DEFAULT_LIMITS) -> bytes:
    """Encode one application value. The caller chooses deterministic frame boundaries."""
    _require(type(limits) is Limits, "INVALID_SECTION_LIMIT")
    try:
        return _encode(value, limits)
    except CodecError:
        raise
    except (ValueError, OverflowError, RecursionError, TypeError):
        raise SectionError("INVALID_SECTION") from None


def _read_literal(reader, limits):
    tag = reader.take(1)[0]
    if tag:
        _require(tag <= 14)
        prefix = bytes(reader.take(tag - 1))
        token = b'"' + prefix + reader.take(32).hex().encode("ascii") + b'"'
        _bound(len(token) <= limits.scalar_bytes)
        _require(_DIGEST.fullmatch(token))
    else:
        token = reader.field(limits.scalar_bytes)
        _require(_ATOM.fullmatch(token) and not _DIGEST.fullmatch(token))
        _require(canonical_bytes(strict_loads(token)) == token, "NONCANONICAL_SECTION")
    return token


@dataclass(slots=True)
class _Decoded:
    values: list[bytes]
    prefixes: list[bytes]
    tail: bytes
    order: array
    columns: list[array]

    def verify(self, size, digest, limits):
        syntax = _Syntax(limits)
        actual = sha256()
        length = len(self.tail)
        next_key = next_id = 0
        streams = [iter(column) for column in self.columns]
        for key in self.order:
            index = next(streams[key])
            if key > next_key or index > next_id:
                raise SectionError("NONCANONICAL_SECTION")
            if key == next_key:
                next_key += 1
            if index == next_id:
                next_id += 1
            prefix = self.prefixes[key]
            token = self.values[index]
            length += len(prefix) + len(token)
            _require(length <= size)
            syntax.feed(prefix, token)
            actual.update(prefix)
            actual.update(token)
        syntax.feed(self.tail, None)
        actual.update(self.tail)
        _require(next_id == len(self.values) and next_key == len(self.prefixes), "NONCANONICAL_SECTION")
        _require(length == size and actual.hexdigest() == digest, "SECTION_CONTENT_MISMATCH")

    def chunks(self, limit):
        buffer = bytearray()
        streams = [iter(column) for column in self.columns]
        for key in self.order:
            buffer.extend(self.prefixes[key])
            buffer.extend(self.values[next(streams[key])])
            if len(buffer) >= limit:
                end = len(buffer) // limit * limit
                for at in range(0, end, limit):
                    yield bytes(buffer[at : at + limit])
                del buffer[:end]
        buffer.extend(self.tail)
        for at in range(0, len(buffer), limit):
            yield bytes(buffer[at : at + limit])


def _parse(data, limits, size):
    reader = _Reader(data)
    n, k, events = reader.count(), reader.count(), reader.count()
    _bound(n <= limits.dictionary and k <= limits.prefixes and events <= limits.events)
    _require(n <= events and k <= events and (events == 0 or n and k))
    # Neighboring values must be separated by punctuation. A small declared
    # output cannot hide millions of repetitions behind a constant series.
    _require(events <= (size + 1) // 2)
    values = [_read_literal(reader, limits) for _ in range(n)]
    prefixes = [reader.field(limits.prefix_bytes) for _ in range(k)]
    tail = reader.field(limits.prefix_bytes)
    _require(len(set(values)) == n and len(set(prefixes)) == k, "NONCANONICAL_SECTION")
    _require(sum(map(len, values)) + sum(map(len, prefixes)) + len(tail) <= size)
    order = array("I")
    columns = []
    if events:
        order = _decode_series(reader, events, k)
        counts = Counter(order)
        _require(len(counts) == k)
        for key in range(k):
            columns.append(_decode_series(reader, counts[key], n))
    _require(reader.at == len(data))
    return _Decoded(values, prefixes, tail, order, columns)


def iter_decoded(
    frame: bytes, *, limits: Limits = DEFAULT_LIMITS, expected_sha256: str | None = None
) -> Iterator[bytes]:
    """Verify all bytes, bounds, references and canonical structure *before* yielding."""
    _require(type(limits) is Limits, "INVALID_SECTION_LIMIT")
    _require(type(frame) is bytes)
    _bound(len(frame) <= limits.frame_bytes)
    if expected_sha256 is not None:
        require_hashes(expected_sha256)
        _require(sha256(frame).hexdigest() == expected_sha256, "SECTION_HASH_MISMATCH")
    header = _FRAME.fullmatch(frame)
    _require(header, "INVALID_SECTION_HEADER")
    size = int(header[3])
    _bound(size <= limits.raw_bytes)
    try:
        encoded = header[1]
        data = b64decode(encoded, validate=True)
        _require(b64encode(data) == encoded, "NONCANONICAL_SECTION")
        _require(sha256(data).hexdigest() == header[2].decode("ascii"), "SECTION_PACKED_MISMATCH")
        section = _parse(data, limits, size)
        del encoded, data
        section.verify(size, header[4].decode("ascii"), limits)
    except CodecError:
        raise
    except (ValueError, OverflowError, RecursionError, TypeError, struct.error):
        raise SectionError("INVALID_SECTION") from None
    yield from section.chunks(limits.chunk_bytes)


def decode_section(
    frame: bytes, *, limits: Limits = DEFAULT_LIMITS, expected_sha256: str | None = None
):
    """Materialize a checked plain JSON value. For large sections prefer iter_decoded."""
    return strict_loads(b"".join(iter_decoded(frame, limits=limits, expected_sha256=expected_sha256)))
