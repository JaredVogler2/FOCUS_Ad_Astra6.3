"""Bounded transport for a large canonical admission, without truncating identifiers.

V2 is a single, ordered fleet envelope. Each block replaces 64-character hex
digests after a quote or dash by a first-use dictionary index. 0xff is never
legal in UTF-8. V3 shares dictionary entries between blocks, preserving all
canonical bytes and global ordinals.
"""

from __future__ import annotations

import codecs
import json
import re
import zlib
from base64 import b64decode, b64encode
from hashlib import sha256
from io import BytesIO

from focus.codec import (
    CodecError,
    _reject_constant,
    _reject_float,
    _unique,
    canonical_chunks,
    encode_plain,
    strict_loads,
)
from focus.data.digest_window import DigestWindow

NAME = "focus-digest-2"
SHARED = "focus-digest-3"
START = b'{"codec":"focus-digest-2","frames":['
SHARED_START = START.replace(NAME.encode(), SHARED.encode())


def wire_encoding(raw):
    if raw.startswith(SHARED_START):
        return SHARED
    if raw.startswith(START):
        return NAME
    return None


_BLOCK = 96 << 20
_LIMIT = 512 << 20
_MAX_LOGICAL = 8 << 30
# Every reference consumes at least a prefix and 64 bytes. Even a densely
# packed list of unique edge IDs fits without truncating the last ordinal.
_MAX_IDS = _BLOCK // 65
_HASH = re.compile(rb'(["-])([0-9a-f]{64})')
_FRAME = re.compile(
    rb'\{"dictionary":"([a-zA-Z0-9+/]*+={0,2})","offset":(0|[1-9][0-9]{0,9}),'
    rb'"packed":"([a-zA-Z0-9+/]++={0,2})","raw_bytes":([1-9][0-9]{0,8}),'
    rb'"raw_sha256":"([a-f0-9]{64})"\}'
)
_END = re.compile(
    rb'\],"raw_bytes":([1-9][0-9]{0,9}),"raw_sha256":"([0-9a-f]{64})","schema_version":([23])\}'
)


def _require(condition):
    if not condition:
        raise CodecError("SNAPSHOT_REBUILD_MISMATCH")


def _limit(condition):
    if not condition:
        raise CodecError("PAYLOAD_TOO_LARGE")


def _digest_tokens(raw: bytes) -> tuple[bytes, bytes]:
    ids = {}

    def reference(match):
        key = match[2]
        value = ids.get(key)
        if value is None:
            _limit(len(ids) < _MAX_IDS)
            value = b"\xff" + len(ids).to_bytes(3, "little")
            ids[key] = value
        return match[1] + value

    tokens = _HASH.sub(reference, raw)
    dictionary = bytes.fromhex(b"".join(ids).decode("ascii"))
    return dictionary, tokens


def _pack(raw: bytes, offset: int, *, tokenizer=None, window=None) -> bytes:
    pair = tokenizer(raw) if tokenizer is not None else None
    dictionary, tokens = _digest_tokens(raw) if pair is None else pair
    if window is not None:
        dictionary = window.pack(dictionary)
    return b"".join(
        (
            b'{"dictionary":"',
            b64encode(dictionary),
            b'","offset":',
            str(offset).encode(),
            b',"packed":"',
            b64encode(zlib.compress(tokens, 1)),
            b'","raw_bytes":',
            str(len(raw)).encode(),
            b',"raw_sha256":"',
            sha256(raw).hexdigest().encode(),
            b'"}',
        )
    )


def _parts(value, *, shared=False):
    window = DigestWindow() if shared else None
    offset = 0
    digest = sha256()
    yield SHARED_START if shared else START
    with BytesIO() as buffer:
        for part in canonical_chunks(value):
            digest.update(part)
            while part:
                count = min(len(part), _BLOCK - buffer.tell())
                buffer.write(part[:count])
                part = part[count:]
                if buffer.tell() == _BLOCK:
                    _limit(offset + _BLOCK <= _MAX_LOGICAL)
                    if offset:
                        yield b","
                    yield _pack(buffer.getvalue(), offset, window=window)
                    offset += _BLOCK
                    buffer.seek(0)
                    buffer.truncate()
        if buffer.tell():
            _limit(offset + buffer.tell() <= _MAX_LOGICAL)
            if offset:
                yield b","
            yield _pack(buffer.getvalue(), offset, window=window)
            offset += buffer.tell()
    yield b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":%d}' % (
        offset,
        digest.hexdigest().encode(),
        3 if shared else 2,
    )


def encode(value, *, limit=None, expected=None, shared=False) -> bytes:
    maximum = _LIMIT if limit is None else min(_LIMIT, limit)
    if expected is not None:
        _require(type(expected) is bytes)
        _limit(len(expected) <= maximum)
    size = 0
    with BytesIO() as out:
        for part in _parts(value, shared=shared):
            _limit(size + len(part) <= maximum)
            if expected is None:
                out.write(part)
            else:
                _require(memoryview(expected)[size : size + len(part)] == part)
            size += len(part)
        if expected is None:
            return out.getvalue()
        _require(len(expected) == size)
        return expected


def _binary(text):
    try:
        result = b64decode(text, validate=True)
    except ValueError:
        raise CodecError("SNAPSHOT_REBUILD_MISMATCH") from None
    _require(b64encode(result) == text)
    return result


def _unpack(frame, *, window=None):
    expected = int(frame[4])
    width = 33 if window is not None else 32
    capacity = min(expected // 65, _MAX_IDS)
    _limit(expected <= _BLOCK and (frame.end(1) - frame.start(1)) <= 4 * ((capacity * width + 2) // 3))
    _limit((frame.end(3) - frame.start(3)) <= 4 * ((expected + (expected >> 10) + 64) // 3))
    packed = _binary(frame[3])
    reader = zlib.decompressobj()
    try:
        stream = reader.decompress(packed, expected + 1)
    except zlib.error:
        raise CodecError("SNAPSHOT_REBUILD_MISMATCH") from None
    _require(
        len(stream) <= expected and reader.eof and not reader.unused_data and not reader.unconsumed_tail
    )
    dictionary = _binary(frame[1])
    if window is not None:
        dictionary = window.unpack(dictionary, capacity)
    _require(len(dictionary) % 32 == 0 and len(dictionary) // 32 <= capacity)
    # Establish the exact size before expanding a single reference.
    _require(len(stream) + 60 * _count_refs(stream, expected) == expected)
    with BytesIO() as out:
        index = 0
        seen = []
        while (hit := stream.find(b"\xff", index)) != -1:
            out.write(stream[index:hit])
            ordinal = int.from_bytes(stream[hit + 1 : hit + 4], "little")
            if ordinal == len(seen):
                _require((ordinal + 1) * 32 <= len(dictionary))
                seen.append(dictionary[ordinal * 32 : ordinal * 32 + 32].hex().encode())
            _require(ordinal < len(seen))
            out.write(seen[ordinal])
            index = hit + 4
        out.write(stream[index:])
        _require(len(seen) * 32 == len(dictionary) and len(set(seen)) == len(seen))
        raw = out.getvalue()
    _require(len(raw) == expected and sha256(raw).hexdigest().encode() == frame[5])
    # Recreate the local first-use order and check the compressed spelling.
    # V3 literal vs reference canonicality is enforced during window.unpack.
    checked_dictionary, checked_stream = _digest_tokens(raw)
    _require(checked_dictionary == dictionary and checked_stream == stream)
    _require(zlib.compress(checked_stream, 1) == packed)
    return raw


def _count_refs(stream, expected):
    count = start = 0
    while (hit := stream.find(b"\xff", start)) != -1:
        _require(hit > 0 and stream[hit - 1] in (34, 45) and hit + 4 <= len(stream))
        count += 1
        _require(count * 60 <= expected)
        start = hit + 4
    return count


def blocks(wire):
    """Yield hash-checked blocks. Exhaust before accepting reconstructed facts."""
    _require(type(wire) is bytes and wire_encoding(wire) is not None)
    shared = wire.startswith(SHARED_START)
    window = DigestWindow() if shared else None
    _limit(len(wire) <= _LIMIT)
    pos = len(SHARED_START if shared else START)
    total = 0
    digest = sha256()
    while True:
        frame = _FRAME.match(wire, pos)
        _require(frame and int(frame[2]) == total)
        _limit(total + int(frame[4]) <= _MAX_LOGICAL)
        raw = _unpack(frame, window=window)
        digest.update(raw)
        total += len(raw)
        yield raw
        pos = frame.end()
        if wire[pos : pos + 1] != b",":
            break
        _require(len(raw) == _BLOCK)
        del raw
        pos += 1
    tail = _END.fullmatch(wire, pos)
    _require(tail and int(tail[1]) == total and tail[2] == digest.hexdigest().encode())
    _require(tail[3] == (b"3" if shared else b"2"))


def encoding(record):
    """The absent tag always means V1, even if a future size threshold changes."""
    if "encoding" not in record:
        return None
    _require(record["encoding"] in (NAME, SHARED))
    return record["encoding"]


_BATCH = 256
_READ = 256 << 10
_MAX_ROW = 8 << 20
# These objects contain other collections, including fleet-wide indexes.
_BRANCHES = {
    (),
    ("census",),
    ("sections",),
    ("sections", "graph", "job_edges"),
    ("sections", "quality", "inspections"),
    ("sections", "pools", "book"),
}


def _pieces(wire):
    decoder = codecs.getincrementaldecoder("utf-8")()
    for raw in blocks(wire):
        for start in range(0, len(raw), _READ):
            yield decoder.decode(raw[start : start + _READ])
        del raw
    yield decoder.decode(b"", final=True)


class _Reader:
    """Pull complete records out of canonical JSON, never decoding the entire logical tree.

    Object keys must increase strictly across batches. Every row is checked by
    exact re-encoding before use. The recipient is private to this read and
    must discard all its work on a bad tail, checksum or later type error.
    """

    def __init__(self, wire, keep, batch):
        self.decoder = json.JSONDecoder(
            object_pairs_hook=_unique, parse_float=_reject_float, parse_constant=_reject_constant
        )
        self.chunks = iter(_pieces(wire))
        self.data = ""
        self.i = 0
        self.keep = keep
        self.batch = batch
        self.paths = batch.paths if batch is not None else set()
        self.branches = _BRANCHES | {p[:i] for p in self.paths | self.keep for i in range(len(p))}

    def _more(self):
        _limit(len(self.data) - self.i <= _MAX_ROW)
        self.data = self.data[self.i :] + next(self.chunks, "")
        self.i = 0
        _require(self.data)

    def peek(self):
        if self.i >= len(self.data):
            self._more()
        return self.data[self.i]

    def _value(self):
        # raw_decode can succeed on a partial number at EOF. Require a delimiter.
        while True:
            try:
                item, end = self.decoder.raw_decode(self.data, self.i)
            except json.JSONDecodeError:
                end = None
            if end is not None and end < len(self.data):
                _limit(end - self.i <= _MAX_ROW)
                _require(encode_plain(item) == self.data[self.i : end].encode())
                self.i = end
                return item
            before = len(self.data) - self.i
            self._more()
            _require(len(self.data) > before)

    def _retain(self, path):
        return (
            path[:1] != ("sections",)
            or path in self.branches
            or any(path[: len(parent)] == parent for parent in self.keep)
        )

    def read(self, path=()):
        opening = self.peek()
        stream = path in self.paths
        branch = not stream and (path in self.branches or (len(path) == 2 and path[0] == "sections"))
        if opening not in "{[":
            _require(not stream and path)
            return self._value()
        mapping = opening == "{"
        _require(mapping or path)
        close = "}" if mapping else "]"
        self.i += 1
        keep = self._retain(path)
        container = {} if mapping else []
        previous = None
        count = 0
        if self.peek() != close:
            while True:
                if mapping:
                    key = self._value()
                    _require(type(key) is str and (previous is None or previous < key))
                    previous = key
                    _require(self.peek() == ":")
                    self.i += 1
                    if branch:
                        child = (*path, key)
                        item = self.read(child)
                        if self._retain(child) or child in self.paths:
                            container[key] = item
                    else:
                        item = self._value()
                        if stream or keep:
                            container[key] = item
                else:
                    item = self._value()
                    if stream or keep:
                        container.append(item)
                count += 1
                if stream and len(container) >= _BATCH:
                    self.batch(path, container)
                    container = {} if mapping else []
                token = self.peek()
                if token == close:
                    break
                _require(token == ",")
                self.i += 1
        self.i += 1
        if stream and (container or not count):
            self.batch(path, container)
            return {} if mapping else []
        return container


def document(wire, *, keep, batch=None):
    """Read a V1 document or verify V2 while retaining only requested section paths."""
    if wire_encoding(wire) is None:
        # A malformed or different envelope is never a V1 snapshot.
        legacy = strict_loads(wire)
        _require(type(legacy) is dict and "codec" not in legacy)
        return legacy
    try:
        reader = _Reader(wire, set(keep), batch)
        result = reader.read()
        _require(reader.i == len(reader.data) and not any(reader.chunks))
        return result
    except (UnicodeError, RecursionError, OverflowError):
        raise CodecError("SNAPSHOT_REBUILD_MISMATCH") from None
