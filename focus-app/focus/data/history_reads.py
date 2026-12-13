"""Permanent fixture performance projections, sorted once on commit.

The history journal is a writer format containing every revision, outcome, and
all retained evidence in one JSON document. Readers pin a committed index and
stream through only the selected table. Details are addressed independently
and expire with the evidence reference in that generation.
"""

from __future__ import annotations

from itertools import batched
from operator import itemgetter

from focus.codec import canonical_bytes, require_hashes
from focus.data.fixture_display import _emit, _pages, _pick
from focus.data.payloads import decode_base64
from focus.data.sql import SqlError

_MEMBERSHIP = (
    "scope_key evaluation_id production_day shift_number shift_id team superintendent business_unit"
)


def _jobs(state, shifts):
    """Order complete SOI groups for one-pass aggregation, including cross-shift ties."""
    names = state.get("job_names", {})
    jobs = state.get("jobs", {})
    entries = ((shift, j) for shift in shifts for j in jobs.get(shift["evaluation_id"], {}).values())

    def key(pair):
        s, j = pair
        return (
            j["soi"] or j["job_id"],
            j["line_number"] if j["line_number"] is not None else -1,
            s["team"],
            s["shift_id"],
            j["seq"],
        )

    for shift, job in sorted(entries, key=key):
        yield {
            "key": shift["evaluation_id"],
            "value": {**shift, "job": job, "name": names.get(job["soi"])},
        }


def _pairs(rows):
    for key, value in rows:
        yield {"key": key, "value": value}


def project(folder, state):
    from focus.data.fixture_store import _source_index

    shifts = sorted(
        state.get("shifts", {}).values(), key=itemgetter("production_day", "shift_number", "team")
    )
    members = [_pick(s, _MEMBERSHIP) for s in shifts]
    heads = state.get("evaluation_heads", {})
    stored = state.get("evaluations", {})
    evidence = state.get("evidence", {})

    def evaluation(ident):
        record = stored[ident]
        value = record["value"]
        version, current = heads.get(value.get("series_key"), [None, None])
        return dict(
            record,
            expired=value.get("evidence_sha") not in evidence,
            current=ident == current,
            version=version,
        )

    def order(ident):
        value = stored[ident]["value"]
        return (value.get("knowledge_time_utc"), value.get("revision"), ident)

    def results():
        for shift in shifts:
            ident = shift["evaluation_id"]
            yield ident, dict(shift, result=evaluation(ident))

    def details():
        for ident in sorted(stored):
            record = stored[ident]
            sha = record["value"].get("evidence_sha")
            payload = evidence.get(sha, {}).get("payload")
            if not payload:
                continue
            raw = decode_base64(payload, sha, max_bytes=2**31 - 1)
            _emit(folder / (sha + ".rows"), raw)
            yield ident, {**_source_index(raw), "evaluation_sha": record["sha"]}

    tables = {
        "evaluations": _pairs((key, evaluation(key)) for key in sorted(stored, key=order)),
        "deliveries": _pairs(state.get("deliveries", {}).items()),
        "observations": _pairs(state.get("observations", {}).items()),
        "membership": _pairs((s["evaluation_id"], s) for s in members),
        "results": _pairs(results()),
        "jobs": _jobs(state, members),
    }

    def directory(items, area):
        # A page of 256 pointers covers up to 65,536 outcome rows. A rollup
        # need not read the outcome index, much less the outcomes themselves.
        timed = area in ("membership", "results", "jobs")
        leaves = _pages(folder, items, dates=timed)
        for group in batched(leaves, 256):
            for ref in _pages(folder, group):
                if timed:
                    ref.update(first=min(r["first"] for r in group), last=max(r["last"] for r in group))
                yield ref

    return {
        "tables": {area: list(directory(items, area)) for area, items in tables.items()},
        "details": list(_pages(folder, _pairs(details()), keys=True)),
    }


def records(store, scope, area, *, start=None, end=None, reverse=False):
    slot = "history:" + scope
    index = store.display_index(slot, scope)
    if not index:
        return
    if area not in index["tables"]:
        raise SqlError("OBJECT_NOT_ALLOWLISTED")

    def in_period(ref):
        return not (
            (start and "last" in ref and ref["last"] < start.isoformat())
            or (end and "first" in ref and ref["first"] > end.isoformat())
        )

    directory = index["tables"][area]
    refs = reversed(directory) if reverse else directory
    leaves = store._records(slot, filter(in_period, refs), reverse=reverse)
    for entry in store._records(slot, filter(in_period, leaves), reverse=reverse):
        yield entry["key"], entry["value"]


def evidence_for(store, scope, evaluation, limit):
    from hashlib import sha256

    from focus.data.fixture_store import _read_limited, _require, _source_index

    slot = "history:" + scope
    index = store.display_index(slot, scope)
    ident = evaluation.evaluation_id
    pages = (r for r in index.get("details", ()) if r["low"] <= ident <= r["high"])
    ref = next((r["value"] for r in store._records(slot, pages) if r["key"] == ident), None)
    if (
        not ref
        or ref["sha"] != evaluation.evidence_sha
        or ref["evaluation_sha"] != sha256(canonical_bytes(evaluation)).hexdigest()
    ):
        return None
    require_hashes(ref["sha"])
    _require(0 < ref["bytes"] <= limit)
    try:
        raw = _read_limited(store._folder(slot) / (ref["sha"] + ".rows"), ref["bytes"])
    except FileNotFoundError:
        raise SqlError("FIXTURE_CORRUPT") from None
    except OSError:
        raise SqlError("REPOSITORY_UNAVAILABLE") from None
    _require(_source_index(raw) == {k: ref[k] for k in ("sha", "bytes")})
    return raw
