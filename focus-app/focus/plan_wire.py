"""Canonical fleet plans. The database digest always covers the stored JSON.

The outer wire codec is distinct for a candidate, a publication and a snapshot.
A plan uses independent 8 MiB dictionaries to keep the signer working set small.
The existing raw wire, logical expansion and individual JSON row limits apply.
"""

from __future__ import annotations

from hashlib import sha256

from focus.codec import CodecError, canonical_chunks
from focus.data.dense_snapshot import _Reader, framed_blocks, framed_parts

CANDIDATE = "focus-candidate-2"
CANDIDATE_START = b'{"codec":"focus-candidate-2","frames":['
PUBLICATION_START = b'{"codec":"focus-publication-2","frames":['
_FRAME_BYTES = 8 << 20
_MAX_WIRE = 512 << 20
_MAX_ITEMS = 4_000_000
MIN_JOBS = 100_000


def is_dense(receipt):
    if "candidate_encoding" not in receipt:
        return False
    if type(receipt["candidate_encoding"]) is not str or receipt["candidate_encoding"] != CANDIDATE:
        raise CodecError("INVALID_CANDIDATE_ENCODING")
    return True


def bounded(chunks, limit):
    if type(limit) is not int or limit < 0:
        raise CodecError("INVALID_PAYLOAD_LIMIT")
    remaining = min(_MAX_WIRE, limit)
    for chunk in chunks:
        remaining -= len(chunk)
        if remaining < 0:
            raise CodecError("PAYLOAD_TOO_LARGE")
        yield chunk


def unsigned_chunks(receipt, logical):
    if is_dense(receipt):
        yield from bounded(framed_parts(logical, CANDIDATE_START, _FRAME_BYTES), _MAX_WIRE)
    else:
        yield from logical


def candidate_chunks(payload):
    return unsigned_chunks(payload["receipt"], canonical_chunks(payload))


def payload_hash(payload):
    digest = sha256()
    for chunk in candidate_chunks(payload):
        digest.update(chunk)
    return digest.hexdigest()


def publication_chunks(doc, limit):
    chunks = canonical_chunks(doc)
    if is_dense(doc["plan"].receipt):
        chunks = framed_parts(chunks, PUBLICATION_START, _FRAME_BYTES)
    return bounded(chunks, limit)


class _PlanReader(_Reader):
    """Consume the whole stream, even for a lookup of only incumbent facts."""

    def __init__(self, wire, start, batch, incumbent_only):
        super().__init__(wire, set(), batch, source=framed_blocks(wire, start, _FRAME_BYTES))
        self.incumbent_only = incumbent_only
        self.item_limit = _MAX_ITEMS
        # Descend through these mappings to bound each individual row.
        self.branches = {(), ("receipt",)}
        if start == PUBLICATION_START:
            self.branches = {(), ("plan",), ("plan", "receipt"), ("labels",), ("incumbent",)}
        self.branches.update(p[:i] for p in self.paths for i in range(len(p)))

    def _retain(self, path):
        return not self.incumbent_only or not path or path[0] == "incumbent"


def read_framed(wire, *, publication=False, batch=None, incumbent_only=False):
    start = PUBLICATION_START if publication else CANDIDATE_START
    try:
        reader = _PlanReader(wire, start, batch, incumbent_only)
        result = reader.read()
        if reader.i != len(reader.data) or any(reader.chunks):
            raise CodecError("NON_CANONICAL_PLAN")
        return result
    except (UnicodeError, RecursionError, OverflowError, CodecError):
        raise CodecError("INVALID_PLAN_FRAME") from None
