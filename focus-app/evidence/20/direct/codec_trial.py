"""Build checked dictionary columns directly from typed admission data, without parsing V1."""

from array import array
from base64 import b64encode
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from types import MappingProxyType

from focus.codec import canonical_bytes
from focus.data.snapshot_builder import _section_documents

base = import_module("evidence.20.packing.pack")


def document(snap, run):
    """The revision-10 document. V1 raw bytes are never consulted by this function."""
    jobs = []
    book = snap.dispositions
    for job in sorted(snap.census.jobs.values(), key=lambda j: j.key_bytes):
        ident = job.job_id
        facts = snap.job_facts[ident]
        jobs.append(
            {
                "job_id": ident,
                "line": job.key.line,
                "soi": job.key.native_id,
                "disposition": book.final(ident),
                "reasons": book.reasons(ident),
                "executable_only": book.reasons(ident, "executable_only"),
                "conditional": book.reasons(ident, "conditional"),
                "team": job.team,
                "station": job.station,
                "earliest": facts.earliest,
                "actual_start": facts.actual_start,
                "actual_complete": facts.actual_complete,
            }
        )
    return {
        "schema_version": 1,
        "namespace": snap.namespace,
        "source_run_id": run.id,
        "policy_id": snap.policy_id,
        "cutoff_utc": run.cutoff,
        "site": snap.site,
        "program": snap.program,
        "datasets": {
            d.name: {"dataset_id": d.id, "content_sha": d.content_sha, "status": d.receipt_status}
            for d in run.datasets
        },
        "census": {"lines": snap.census.lines, "jobs": jobs},
        "sections": _section_documents(snap.sections),
        "gaps_summary": snap.gaps_summary,
    }


def direct(root):
    """Ordered events -> typed scalar IDs and punctuation columns. No whole JSON text."""
    schemas = {}
    literals = {}
    ids = {}
    patterns = {}
    columns = []
    grammar = array("I")
    keys = {}
    counts = {}

    def atom(prefix, value):
        i = patterns.setdefault(prefix, len(patterns))
        if i == len(columns):
            columns.append(array("I"))
        grammar.append(i)
        columns[i].append(value)

    def ident(v):
        if v is None:
            return ids.setdefault(b"null", len(ids))
        if v is True:
            return ids.setdefault(b"true", len(ids))
        if v is False:
            return ids.setdefault(b"false", len(ids))
        # Do not let Python's equal int, Fraction, Decimal and bool values collide.
        key = (type(v), v) if type(v) not in (str, int) else v
        i = literals.get(key)
        if i is None:
            encoded = canonical_bytes(v)
            i = ids.setdefault(encoded, len(ids))
            literals[key] = i
        return i

    def visit(prefix, v):
        t = type(v)
        if t in (str, int, bool) or v is None:
            atom(prefix, ident(v))
            return b""
        if t in (tuple, list, frozenset):
            if not v:
                return prefix + b"[]"
            if t is frozenset:
                v = sorted(v, key=canonical_bytes)
            prefix += b"["
            for i, value in enumerate(v):
                prefix = visit(prefix + b"," if i else prefix, value)
            return prefix + b"]"
        if t is Fraction:
            atom(prefix + b'{"den":', ident(v.denominator))
            atom(b',"num":', ident(v.numerator))
            return b"}"
        if t in (dict, MappingProxyType) or isinstance(v, Mapping):
            if not v:
                return prefix + b"{}"
            prefix += b"{"
            for i, k in enumerate(sorted(v)):
                if not isinstance(k, str):
                    raise TypeError("non-text key")
                if i:
                    prefix += b","
                static = keys.get(k)
                if static is None:
                    literal = canonical_bytes(k)
                    static = (
                        literal + b":" if len(k) <= 48 and k.isascii() and k.isidentifier() else b""
                    )
                    keys[k] = static
                if static:
                    prefix += static
                else:
                    atom(prefix, ident(k))
                    prefix = b":"
                prefix = visit(prefix, v[k])
            return prefix + b"}"
        schema = schemas.get(t)
        if schema is None:
            if not is_dataclass(v):
                if t in (datetime, date, Decimal):
                    # Timezone-aware datetimes can compare equal across folds.
                    value = canonical_bytes(v)
                    atom(prefix, ids.setdefault(value, len(ids)))
                else:
                    atom(prefix, ident(v))
                return b""
            names = sorted(f.name for f in fields(v) if f.init)
            schema = tuple(
                (k, (b"," if i else b"{") + canonical_bytes(k) + b":") for i, k in enumerate(names)
            )
            schemas[t] = schema
        for k, seq in schema:
            prefix = visit(prefix + seq, getattr(v, k))
        return prefix + b"}" if schema else prefix + b"{}"

    def subgroup(name, part, prefix):
        if name == "sections":
            prefix += b"{"
            for i, k in enumerate(sorted(part)):
                prefix = subgroup(k, part[k], prefix + (b"," if i else b"") + canonical_bytes(k) + b":")
            return prefix + b"}"
        before = len(grammar)
        unique = len(ids)
        prefix = visit(prefix, part)
        counts[name] = {"events": len(grammar) - before, "new_scalars": len(ids) - unique}
        return prefix

    prefix = b"{"
    for i, k in enumerate(sorted(root)):
        prefix = subgroup(k, root[k], prefix + (b"," if i else b"") + canonical_bytes(k) + b":")
    tail = prefix + b"}"
    return ids, list(patterns), tail, grammar, columns, counts


def measure(ids, fields, tail, grammar, columns):
    """Optionally derive the source header from typed events in bounded blocks."""
    digest = sha256()
    values = list(ids)
    offsets = [iter(series) for series in columns]
    block = bytearray()
    n = 0
    for i in grammar:
        block.extend(fields[i])
        block.extend(values[next(offsets[i])])
        if len(block) >= base.LIMITS["block"]:
            digest.update(block)
            n += len(block)
            block.clear()
    block.extend(tail)
    digest.update(block)
    return n + len(block), digest.hexdigest()


def pack(root, raw_size=None, sha=None):
    ids, fields, tail, grammar, columns, counts = direct(root)
    if raw_size is None and sha is None:
        raw_size, sha = measure(ids, fields, tail, grammar, columns)
    elif raw_size is None or sha is None:
        raise ValueError("incomplete reference")
    tags, data, kinds = base.dictionary(ids)
    size = len(data)
    streams = []
    for seq in [grammar, *columns]:
        desc, body = base.encode_series(seq)
        streams.append(desc)
        data.extend(body)
    doc = base.canonical(
        {
            "version": base.VERSION,
            "fields": [p.decode() for p in fields],
            "streams": streams,
            "dictionary_count": len(ids),
            "dictionary_bytes": size,
            "types": tags,
            "tail": tail.decode(),
            "payload": b64encode(data).decode(),
            "payload_sha256": base.digest(data),
            "source_sha256": sha,
            "source_bytes": raw_size,
        }
    )
    return doc, {
        "counts": counts,
        "typed_digest_counts": dict(kinds),
        "dictionary_values": len(ids),
        "event_count": len(grammar),
        "patterns": len(fields),
        "dictionary_bytes": size,
        "binary_bytes": len(data),
    }


def experiment(snap, run, timed):
    import json
    from pathlib import Path

    # Derive header from the stream. The first V1 input access is for comparison.
    timings = {}
    root, timings["sections"] = timed(document, snap, run)
    (wire, stats), timings["pack_and_hash"] = timed(pack, root)
    raw = snap.payload.raw
    expected = snap.content_sha
    size = len(raw)
    restored, timings["restore_and_compare"] = timed(base.unpack, wire, raw, expected)
    old = json.loads((Path(__file__).parent.parent / "packing" / "result.json").read_bytes())
    wire_sha = base.digest(wire)
    base.check(wire_sha == old["wire_sha256"], "reference encoding")
    (repeat, stats2), timings["repeat_pack_supplied_digest"] = timed(pack, root, size, expected)
    base.check(stats == stats2 and repeat == wire, "wire changed on repeat")
    restored2, timings["repeat_restore_and_compare"] = timed(base.unpack, repeat, raw, expected)
    base.check(restored == restored2, "repeat decode")
    (control, _), timings["scanner_with_hash"] = timed(base.pack, raw)
    base.check(control == wire, "scanner wire")
    bad = base.checks()
    return {
        "snapshot_id": snap.id,
        "source_run_id": run.id,
        "counts": dict(snap.counts),
        "datasets": len(run.datasets),
        "phases": len(snap.sections["phases"]),
        "edges": len(snap.sections["graph"].edges),
        "timings": timings,
        "source_bytes": size,
        "source_sha256": expected,
        "wire_bytes": len(wire),
        "wire_sha256": wire_sha,
        "repeat_wire_sha256": base.digest(repeat),
        "original_scanner_wire_sha256": old["wire_sha256"],
        "same_as_scanner": wire_sha == old["wire_sha256"],
        "control_scanner_sha256": base.digest(control),
        "sensitivity_50x": len(wire) * 50,
        "limit": base.BOUND,
        "reader_rejections": bad,
        "encoded": stats,
        **restored,
    }
