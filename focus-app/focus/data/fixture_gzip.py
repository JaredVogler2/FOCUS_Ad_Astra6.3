"""Bounded snapshot gzip transport inside a fixture's atomic artifact directory.

The revision authenticates both lengths and digests. The snapshot ID continues
to name the exact uncompressed wire bytes, independent of framing and gzip level.
Metadata and projection reads do not open this file.
"""

from __future__ import annotations

import os
import stat
import zlib
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

from focus.codec import require_hashes
from focus.data.connection import SqlError
from focus.data.payloads import PayloadError, _check_limit
from focus.ids import require_id

TAG = "snapshot_gzip"
THRESHOLD = 8 << 20
_BLOCK = 1 << 20
_GZIP = 16 + zlib.MAX_WBITS


def _require(ok: bool):
    if not ok:
        raise SqlError("FIXTURE_CORRUPT")


class Reference(NamedTuple):
    schema_version: int
    raw_sha: str
    raw_bytes: int
    sha: str
    bytes: int


def reference(slot: str, state: dict) -> Reference | None:
    """Check the descriptor before constructing a path or trusting any sizes."""
    if not slot.startswith("artifact:SNP-") or TAG not in state:
        return None
    item = state[TAG]
    _require("gzip" not in state)
    _require(type(item) is dict and item.keys() == set(Reference._fields))
    ref = Reference(**item)
    try:
        require_hashes(ref.raw_sha, ref.sha)
    except ValueError:
        raise SqlError("FIXTURE_CORRUPT") from None
    _require(type(ref.schema_version) is int and ref.schema_version == 1)
    _require(slot == "artifact:SNP-" + ref.raw_sha)
    _require(type(ref.raw_bytes) is int and 0 < ref.raw_bytes <= 2**31 - 1)
    # Even incompressible input needs only a small allowance for deflate framing.
    _require(type(ref.bytes) is int and 0 < ref.bytes <= ref.raw_bytes + ref.raw_bytes // 16 + 1024)
    return ref


def _blocks(raw: bytes):
    encoder = zlib.compressobj(level=3, wbits=_GZIP)
    with memoryview(raw) as view:
        for start in range(0, len(view), _BLOCK):
            yield encoder.compress(view[start : start + _BLOCK])
    yield encoder.flush()


def stage(folder: Path, slot: str, state: dict, raw: bytes) -> dict:
    """Only called for an unpublished temporary directory on first insert."""
    _require(slot.startswith("artifact:SNP-") and "gzip" not in state and TAG not in state)
    _require(type(raw) is bytes and 0 < len(raw) <= 2**31 - 1)
    digest = require_id(slot.removeprefix("artifact:"), "SNP")[4:]
    compressed = sha256()
    fd = os.open(folder / (digest + ".gz"), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        for block in _blocks(raw):
            stream.write(block)
            compressed.update(block)
        size = stream.tell()
        stream.flush()
        os.fsync(stream.fileno())
    ref = Reference(1, digest, len(raw), compressed.hexdigest(), size)
    _verify(folder, ref)
    return {**state, TAG: ref._asdict()}


def _verify(folder: Path, ref: Reference, output: BytesIO | None = None):
    """Check one gzip member, both digests and exact EOF without a full gzip copy."""
    path = folder / (ref.raw_sha + ".gz")
    compressed, raw = sha256(), sha256()
    decoder = zlib.decompressobj(wbits=_GZIP)
    remaining = ref.raw_bytes
    try:
        _require(stat.S_ISDIR(folder.lstat().st_mode) and not folder.is_junction())
        info = path.lstat()
        _require(stat.S_ISREG(info.st_mode) and info.st_size == ref.bytes)
        with path.open("rb") as stream:
            _require(os.path.samestat(info, os.fstat(stream.fileno())))
            for offset in range(0, ref.bytes, _BLOCK):
                size = min(ref.bytes - offset, _BLOCK)
                block = stream.read(size)
                _require(len(block) == size)
                compressed.update(block)
                while block:
                    part = decoder.decompress(block, min(_BLOCK, remaining + 1))
                    _require(len(part) <= remaining and not decoder.unused_data)
                    remaining -= len(part)
                    raw.update(part)
                    if output is not None:
                        output.write(part)
                    block = decoder.unconsumed_tail
            _require(not stream.read(1))
    except (FileNotFoundError, zlib.error):
        raise SqlError("FIXTURE_CORRUPT") from None
    except OSError:
        raise SqlError("REPOSITORY_UNAVAILABLE") from None
    _require(remaining == 0 and decoder.eof)
    _require(compressed.hexdigest() == ref.sha and raw.hexdigest() == ref.raw_sha)


def check_update(folder: Path, slot: str, state: dict, original: Reference | None):
    """A projection purge must neither replace nor detach the immutable snapshot."""
    if reference(slot, state) != original:
        raise SqlError("FIXTURE_INVALID_DATA")
    if original is not None:
        _verify(folder, original)


def read(folder: Path, slot: str, state: dict, max_bytes: int) -> bytes:
    ref = reference(slot, state)
    _require(ref is not None)
    _check_limit(max_bytes)
    if ref.raw_bytes > max_bytes:
        raise PayloadError("PAYLOAD_TOO_LARGE")
    with BytesIO() as output:
        _verify(folder, ref, output)
        return output.getvalue()
