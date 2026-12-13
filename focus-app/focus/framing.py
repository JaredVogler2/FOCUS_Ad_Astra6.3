"""Pure canonical frame encoder shared by candidate hashing and data storage."""

import re
import zlib
from base64 import b64encode
from binascii import unhexlify
from hashlib import sha256
from io import BytesIO

from focus import frame_kernel
from focus.codec import CodecError

_BLOCK = 96 << 20
_LIMIT = 512 << 20
_MAX_LOGICAL = 8 << 30
# Every reference consumes at least a prefix and 64 bytes. Even a densely
# packed list of unique edge IDs fits without truncating the last ordinal.
_MAX_IDS = _BLOCK // 65
_HASH = re.compile(rb'(["-])([0-9a-f]{64})')


def _limit(condition):
    if not condition:
        raise CodecError("PAYLOAD_TOO_LARGE")


def _digest_tokens(raw: bytes) -> tuple[bytes, bytes]:
    # A single block can contain over a million unique IDs. Write the
    # replacement bytes directly instead of collecting re.sub fragments,
    # then joining the entire ASCII dictionary and decoding it again.
    ids = {}
    start = 0
    with BytesIO() as out, BytesIO() as dictionary:
        for match in _HASH.finditer(raw):
            key = match[2]
            token = ids.get(key)
            if token is None:
                _limit(len(ids) < _MAX_IDS)
                token = b"\xff" + len(ids).to_bytes(3, "little")
                ids[key] = token
                dictionary.write(unhexlify(key))
            out.write(raw[start : match.start() + 1])
            out.write(token)
            start = match.end()
        if not start:
            return b"", raw
        out.write(raw[start:])
        return dictionary.getvalue(), out.getvalue()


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


def framed_parts(chunks, start, block_size, *, window=None, logical_limit=_MAX_LOGICAL):
    """Encode canonical chunks under a caller-owned, fixed document discriminator."""
    _limit(0 < block_size <= _BLOCK)
    offset = 0
    digest = sha256()
    yield start
    with BytesIO() as buffer:
        for part in chunks:
            digest.update(part)
            while part:
                count = min(len(part), block_size - buffer.tell())
                buffer.write(part[:count])
                part = part[count:]
                if buffer.tell() == block_size:
                    _limit(offset + block_size <= logical_limit)
                    if offset:
                        yield b","
                    yield _pack(
                        buffer.getvalue(), offset, tokenizer=frame_kernel.tokenizer(), window=window
                    )
                    offset += block_size
                    buffer.seek(0)
                    buffer.truncate()
        if buffer.tell():
            _limit(offset + buffer.tell() <= logical_limit)
            if offset:
                yield b","
            yield _pack(buffer.getvalue(), offset, tokenizer=frame_kernel.tokenizer(), window=window)
            offset += buffer.tell()
    yield b'],"raw_bytes":%d,"raw_sha256":"%s","schema_version":%d}' % (
        offset,
        digest.hexdigest().encode(),
        3 if window is not None else 2,
    )
