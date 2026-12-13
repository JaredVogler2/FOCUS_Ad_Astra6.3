"""Canonical fleet plans. The database digest always covers the stored JSON.

The outer wire codec is distinct for a candidate, a publication and a snapshot.
A plan uses independent 8 MiB dictionaries to keep the signer working set small.
The existing raw wire, logical expansion and individual JSON row limits apply.
"""

from __future__ import annotations

from hashlib import sha256

from focus.codec import CodecError, canonical_chunks
from focus.framing import framed_parts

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


def read_framed(wire, *, publication=False, batch=None, incumbent_only=False):
    from focus.data.plan_reader import _PlanReader

    start = PUBLICATION_START if publication else CANDIDATE_START
    try:
        reader = _PlanReader(
            wire,
            start,
            batch,
            incumbent_only,
            publication=publication,
            frame_bytes=_FRAME_BYTES,
            max_items=_MAX_ITEMS,
        )
        result = reader.read()
        if reader.i != len(reader.data) or any(reader.chunks):
            raise CodecError("NON_CANONICAL_PLAN")
        return result
    except (UnicodeError, RecursionError, OverflowError, CodecError):
        raise CodecError("INVALID_PLAN_FRAME") from None
