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
from binascii import hexlify
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from io import BytesIO

from focus import frame_kernel, framing
from focus.codec import (
    CodecError,
    _reject_constant,
    _reject_float,
    _unique,
    canonical_chunks,
    encode_plain,
    strict_loads,
)
from focus.data import digest_window
from focus.data.digest_window import DigestWindow
from focus.framing import (
    _BLOCK,
    _HASH,
    _LIMIT,
    _MAX_IDS,
    _MAX_LOGICAL,
    _limit,
)

_digest_tokens = framing._digest_tokens
_pack = framing._pack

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


def _parts(value, *, shared=False):
    yield from framed_parts(
        canonical_chunks(value, _encode_group=frame_kernel.writer()),
        SHARED_START if shared else START,
        _BLOCK,
        shared=shared,
    )


def framed_parts(chunks, start, block_size, *, shared=False):
    window = DigestWindow() if shared else None
    yield from framing.framed_parts(
        chunks, start, block_size, window=window, logical_limit=_MAX_LOGICAL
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
    raw = frame_kernel.restore(dictionary, stream, expected)
    if raw is None:
        raw = _restore(dictionary, stream, expected)
    _require(len(raw) == expected and sha256(raw).hexdigest().encode() == frame[5])
    _require(zlib.compress(stream, 1) == packed)
    return raw


def _restore(dictionary, stream, expected):
    # Each reference expands by exactly 60 bytes. Charge the expansion
    # before writing it and require every permitted reference to be present.
    remaining, residue = divmod(expected - len(stream), 60)
    _require(not residue and len(dictionary) // 32 <= remaining)
    with BytesIO() as out:
        index = seen = 0
        unique = set()
        while (hit := stream.find(b"\xff", index)) != -1:
            # The prefix must be a literal, never the last byte of an index.
            _require(remaining > 0 and hit > index and stream[hit - 1] in (34, 45))
            _require(hit + 4 <= len(stream))
            remaining -= 1
            ordinal = int.from_bytes(stream[hit + 1 : hit + 4], "little")
            _require(ordinal <= seen and (ordinal + 1) * 32 <= len(dictionary))
            key = dictionary[ordinal * 32 : ordinal * 32 + 32]
            if ordinal == seen:
                unique.add(key)
                seen += 1
                _require(len(unique) == seen)
            out.write(stream[index:hit])
            out.write(hexlify(key))
            index = hit + 4
        _require(remaining == 0 and seen * 32 == len(dictionary))
        del unique
        out.write(stream[index:])
        raw = out.getvalue()
    # A leftover literal match must occur contiguously in the smaller token
    # stream. Every expanded reference starts after a literal quote or dash
    # and contains only hex digits, so no other match can span it. A token
    # ordinal can itself resemble a prefix. If the scan hits, count actual
    # matches in raw to distinguish an extra digest from a false positive.
    if _HASH.search(stream):
        count = sum(1 for _ in _HASH.finditer(raw))
        _require(len(stream) + 60 * count == expected)
    return raw


def blocks(wire):
    """Yield hash-checked blocks. Exhaust before accepting reconstructed facts."""
    _require(type(wire) is bytes and wire_encoding(wire) is not None)
    shared = wire.startswith(SHARED_START)
    yield from framed_blocks(wire, SHARED_START if shared else START, _BLOCK, shared=shared)


def framed_blocks(wire, start, block_size, *, shared=False):
    """Only a trusted caller selects the frame format, size and dictionary mode."""
    _require(type(wire) is bytes and wire.startswith(start))
    _limit(len(wire) <= _LIMIT and 0 < block_size <= _BLOCK)
    window = frame_kernel.read_window(DigestWindow, digest_window._SLOTS) if shared else None
    pos = len(start)
    total = 0
    digest = sha256()
    while True:
        frame = _FRAME.match(wire, pos)
        _require(frame and int(frame[2]) == total)
        _limit(int(frame[4]) <= block_size and total + int(frame[4]) <= _MAX_LOGICAL)
        raw = _unpack(frame, window=window)
        digest.update(raw)
        total += len(raw)
        yield raw
        pos = frame.end()
        if wire[pos : pos + 1] != b",":
            break
        _require(len(raw) == block_size)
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


_DISCARD_TRIAL = ContextVar("synthetic_discarded_ascii", default=None)


@contextmanager
def _discarded_ascii_trial(kernel, *, report=None):
    """Activate only for synthetic trials. Keep the producer and verifier independent."""
    from focus.native import PROTOCOL

    protocol = getattr(kernel, "PROTOCOL", None)
    check = getattr(kernel, "checked_ascii_group", None)
    counts = Counter(groups=0, entries=0, bytes=0, declined=0)
    active = (
        (check, counts, report)
        if type(protocol) is int and protocol == PROTOCOL and callable(check)
        else None
    )
    token = _DISCARD_TRIAL.set(active)
    try:
        yield counts
    finally:
        _DISCARD_TRIAL.reset(token)


def _discard_prefix(trial, data, start, mapping, previous):
    """Leave the cursor and next separator to Python. Decline on any uncertainty."""
    check, counts, report = trial
    counts["declined"] += 1
    if not data.isascii() or len(data) > 1 << 20:
        return None
    try:
        result = check(data, start, mapping, _BATCH, _MAX_ROW)
    except (TypeError, RuntimeError, OverflowError, ValueError):
        return None
    if type(result) is not tuple or len(result) != 5 or not all(type(n) is int for n in result):
        return None
    stop, size, first_end, left, right = result
    if (
        not 1 <= size <= _BATCH
        or not start < stop < len(data)
        or data[stop] not in (",", "}" if mapping else "]")
    ):
        return None
    if mapping:
        if not (
            start + 2 <= first_end <= stop - 2
            and start <= left <= right - 2
            and first_end <= right <= stop - 2
            and first_end - start <= _MAX_ROW
            and right - left <= _MAX_ROW
            and data[start] == data[first_end - 1] == data[left] == data[right - 1] == '"'
            and data[first_end] == data[right] == ":"
            and (
                left == start and first_end == right
                if size == 1
                else left > first_end and data[left - 1] == ","
            )
        ):
            return None
        first = data[start + 1 : first_end - 1]
        last = data[left + 1 : right - 1]
        if (previous is not None and first <= previous) or (size > 1 and last <= first):
            return None
        previous = last
    elif first_end or left or right:
        return None
    counts["declined"] -= 1
    counts["groups"] += 1
    counts["entries"] += size
    counts["bytes"] += stop - start
    if report is not None:
        report["fragment_groups"] += 1
        report["fragment_entries"] += size
        report["fragment_bytes"] += stop - start
    return stop, size, previous


def _pieces(source):
    decoder = codecs.getincrementaldecoder("utf-8")()
    for raw in source:
        for start in range(0, len(raw), _READ):
            # A frame can end with only the leading bytes of a code point.
            # The decoder buffers them until the next piece. An empty result
            # here is not the end of the text stream.
            if text := decoder.decode(raw[start : start + _READ]):
                yield text
                del text
        del raw
    yield decoder.decode(b"", final=True)


class _Reader:
    """Pull complete records out of canonical JSON, never decoding the entire logical tree.

    Object keys must increase strictly across batches. Every row is checked by
    exact re-encoding before use. The recipient is private to this read and
    must discard all its work on a bad tail, checksum or later type error.
    """

    item_limit = None
    _group_plan_rows = False

    def __init__(self, wire, keep, batch, *, source=None):
        self.decoder = json.JSONDecoder(parse_float=_reject_float, parse_constant=_reject_constant)
        self.strict = json.JSONDecoder(
            object_pairs_hook=_unique, parse_float=_reject_float, parse_constant=_reject_constant
        )
        self.chunks = iter(_pieces(blocks(wire) if source is None else source))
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
        # A repeated key, including one spelled with an escape, cannot survive
        # byte-for-byte canonical re-encoding. Avoid building pairs and a second
        # dict for each nested object on the common, complete canonical path.
        try:
            item, end = self.decoder.raw_decode(self.data, self.i)
            if (
                end < len(self.data)
                and end - self.i <= _MAX_ROW
                and encode_plain(item) == self.data[self.i : end].encode()
            ):
                self.i = end
                return item
        except (ValueError, RecursionError, OverflowError):
            pass
        # Replay the original strict parse before requesting more input. A
        # duplicate can precede a float, size limit or corrupt following block.
        # Release the speculative tree before constructing another.
        item = None
        while True:
            try:
                item, end = self.strict.raw_decode(self.data, self.i)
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

    def _group(self, mapping, previous, limit):
        """Verify complete values within this piece using one canonical encoding.

        Never request more input or advance the cursor speculatively. The
        per-value reader must still handle splits, limits and diagnostic order.
        """
        data = self.data
        decode = self.decoder.raw_decode
        start = pos = self.i
        close = "}" if mapping else "]"
        group = {} if mapping else []
        try:
            for _ in range(limit):
                if mapping:
                    key, end = decode(data, pos)
                    if (
                        type(key) is not str
                        or (previous is not None and previous >= key)
                        or end - pos > _MAX_ROW
                        or end >= len(data)
                        or data[end] != ":"
                    ):
                        break
                    pos = end + 1
                item, end = decode(data, pos)
                if end >= len(data) or end - pos > _MAX_ROW or data[end] not in (",", close):
                    break
                if mapping:
                    group[key] = item
                    previous = key
                else:
                    group.append(item)
                stop = end
                if data[end] == close:
                    break
                pos = end + 1
        except (ValueError, RecursionError, OverflowError):
            # A row may cross the current fragment. Leave that row for the
            # strict path, while still verifying any complete prefix below.
            pass
        if not group:
            return None
        try:
            # The enclosing braces or brackets are supplied by read(). The
            # exact interior includes every key, separator and nested value.
            if encode_plain(group)[1:-1] != data[start:stop].encode():
                return None
        except (ValueError, RecursionError, OverflowError):
            return None
        self.i = stop
        return group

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
        # Branch mappings recurse into named collections. Only the snapshot
        # reader may use the experimental discard path, never a plan lookup.
        snapshot = type(self) is _Reader and self.item_limit is None
        grouped = (snapshot or self._group_plan_rows) and not (mapping and branch)
        trial = _DISCARD_TRIAL.get() if snapshot and not (branch or keep or stream) else None
        if self.peek() != close:
            while True:
                group = None
                discarded = None
                if grouped and len(self.data) - self.i >= 4096:
                    limit = _BATCH - len(container) if stream else _BATCH
                    if self.item_limit is not None:
                        # Leave the first item beyond the cap for _value. A
                        # malformed row must still fail before the count check.
                        limit = min(limit, self.item_limit - count)
                    if trial is not None:
                        discarded = _discard_prefix(trial, self.data, self.i, mapping, previous)
                    if discarded is None:
                        group = self._group(mapping, previous, limit)
                        # On a mismatch replay once, not once per previous row.
                        if group is None:
                            grouped = False
                if discarded is not None:
                    self.i, size, previous = discarded
                    count += size
                elif group is not None:
                    count += len(group)
                    if mapping:
                        previous = next(reversed(group))
                        if stream or keep:
                            container.update(group)
                    elif stream or keep:
                        container.extend(group)
                    del group
                elif mapping:
                    count += 1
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
                    count += 1
                    item = self._value()
                    if stream or keep:
                        container.append(item)
                if self.item_limit is not None:
                    _limit(count <= self.item_limit)
                if stream and len(container) >= _BATCH:
                    self.batch(path, container)
                    container = {} if mapping else []
                token = self.peek()
                if token == close:
                    break
                _require(token == ",")
                self.i += 1
        self.i += 1
        if stream:
            if container or not count:
                self.batch(path, container)
                container = {} if mapping else []
            # A consumer can retain compact typed rows when a later header
            # check still needs the collection. Otherwise keep the same
            # empty placeholder for a streamed object or array.
            finish = getattr(self.batch, "finish_collection", None)
            if finish is not None:
                return finish(path, container)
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
