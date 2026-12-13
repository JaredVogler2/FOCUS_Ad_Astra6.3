"""Offline size experiment on trusted synthetic JSON only. No application codec registration.

Rows reuse their field lists, repeated text uses a table, and SHA-256 text has
one lossless base64 representation. The original order and every type survive.
The test parses the result and requires exactly the original canonical bytes.
"""

from __future__ import annotations

import base64
import gzip
import json
import platform
import re
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_store import Snapshots
from focus.ids import digest_id
from focus.publication.projections import manifest, rows_from_document
from focus.publication.serializer import read_document
from focus.validation.decode import decode_candidate
from focus.validation.publication import _MAX_BYTES

from .wire import write_wire

_HASH = re.compile("([A-Z]{2,5}-)?([0-9a-f]{64})")


def _edge_id(row):
    return digest_id("EDG", tuple(row[key] for key in ("pred", "succ", "type", "lag_minutes", "rule")))


def _edges_no_id(edges):
    for row in edges:
        if row["id"] != _edge_id(row):
            raise ValueError("ALTERED_EDGE")
        yield {k: v for k, v in row.items() if k != "id"}


def _text(value):
    if match := _HASH.fullmatch(value):
        return [match[1] or "", base64.b64encode(bytes.fromhex(match[2])).decode("ascii")]
    return value


def pack(doc, *, lineage):
    if lineage:
        doc = {**doc, "hard_edges": list(_edges_no_id(doc["hard_edges"]))}
    strings, shapes = {}, {}

    def string(value):
        return -1 - strings.setdefault(value, len(strings))

    def encode(value):
        if type(value) is str:
            return string(value)
        if type(value) is dict:
            fields = tuple(value)
            tag = shapes.setdefault(fields, len(shapes))
            return [tag, *(encode(v) for v in value.values())]
        if type(value) is list:
            return [-1, *(encode(v) for v in value)]
        if type(value) is int and value < 0:
            return [-2, value]
        return value

    data = encode(doc)
    keys = [[string(field) for field in row] for row in shapes]
    return canonical_bytes(
        {
            "experiment": 1,
            "edge_ids_derived": lineage,
            "strings": [_text(v) for v in strings],
            "keys": keys,
            "data": data,
        }
    )


def unpack(raw):
    packed = strict_loads(raw)
    words = [
        v if type(v) is str else v[0] + base64.b64decode(v[1], validate=True).hex()
        for v in packed["strings"]
    ]

    def word(i):
        if type(i) is not int or not -len(words) <= i < 0:
            raise ValueError("BAD_STRING_INDEX")
        return words[-1 - i]

    keys = [[word(code) for code in row] for row in packed["keys"]]

    def decode(value):
        if type(value) is int and value < 0:
            return word(value)
        if type(value) is not list:
            return value
        tag, *rest = value
        if tag == -1:
            return [decode(v) for v in rest]
        if tag == -2:
            (n,) = rest
            return n
        if type(tag) is not int or not 0 <= tag < len(keys):
            raise ValueError("BAD_SHAPE_INDEX")
        return {k: decode(v) for k, v in zip(keys[tag], rest, strict=True)}

    doc = decode(packed["data"])
    if packed["edge_ids_derived"]:
        for row in doc["hard_edges"]:
            row["id"] = _edge_id(row)
    return doc


def trial(doc, *, lineage=False):
    raw = canonical_bytes(doc)
    start = perf_counter_ns()
    encoded = pack(doc, lineage=lineage)
    packed = perf_counter_ns()
    restored = unpack(encoded)
    decoded = perf_counter_ns()
    if canonical_bytes(restored) != raw or pack(strict_loads(raw), lineage=lineage) != encoded:
        raise ValueError("ROUND_TRIP_FAILED")
    return {
        "raw_bytes": len(raw),
        "packed_bytes": len(encoded),
        "packed_gzip_level6_bytes": len(gzip.compress(encoded, compresslevel=6, mtime=0)),
        "raw_sha": sha256(raw).hexdigest(),
        "packed_sha": sha256(encoded).hexdigest(),
        "round_trip_and_repack_exact": True,
        "pack_ns": packed - start,
        "unpack_ns": decoded - packed,
        "sensitivity_50_times_packed_bytes": 50 * len(encoded),
    }


def selective(doc, data):
    """Measure replacing just plan + hard_edges + rework_links, keeping incumbent visible."""
    start = perf_counter_ns()
    sections = {"plan", "hard_edges", "rework_links"}
    selected = {k: v for k, v in doc.items() if k in sections}
    outer = {k: v for k, v in doc.items() if k not in sections}
    outer["publication_version"] = 2
    outer["packed"] = strict_loads(pack(selected, lineage=True))
    raw = canonical_bytes(outer)
    packed = perf_counter_ns()
    body = strict_loads(raw)
    if body["publication_version"] != 2 or sections.intersection(body):
        raise ValueError("BAD_VERSION")
    body["publication_version"] = 1
    body.update(unpack(canonical_bytes(body.pop("packed"))))
    restored = canonical_bytes(body)
    decoded = perf_counter_ns()
    if restored != data:
        raise ValueError("RESTORED_BYTES_DIFFER")
    source = read_document(data)
    target = read_document(restored)
    pid = digest_id("PLN", ("size-only", source["plan"].id))
    original = manifest(pid, rows_from_document(source))
    if original != manifest(pid, rows_from_document(target)):
        raise ValueError("PROJECTION_MISMATCH")
    return {
        "packed_bytes": len(raw),
        "packed_gzip_level6_bytes": len(gzip.compress(raw, compresslevel=6, mtime=0)),
        "packed_sha": sha256(raw).hexdigest(),
        "sensitivity_50_times_packed_bytes": 50 * len(raw),
        "pack_ns": packed - start,
        "unpack_and_reconstruct_ns": decoded - packed,
        "synthetic_plan_id": pid,
        "v1_exact_restoration": True,
        "restored_rows": original[0],
        "restored_manifest_sha": original[1],
    }


def profile(root, cut):
    data = (root / "forecast").read_bytes()
    parsed = read_document(data)
    if parsed["plan"].id != cut["candidate_id"] or sha256(data).hexdigest() != cut["content_sha"]:
        raise ValueError("UNEXPECTED_PUBLICATION")
    del parsed
    doc = strict_loads(data)
    graph = {k: doc[k] for k in ("hard_edges", "rework_links")}
    candidate = {k: v for k, v in doc["plan"].items() if k not in ("id", "sha")}
    if decode_candidate(canonical_bytes(candidate)).id != cut["candidate_id"]:
        raise ValueError("UNEXPECTED_CANDIDATE")
    packed_graph = trial(graph, lineage=True)
    measurements = {
        "selective_publication": selective(doc, data),
        "candidate_unsigned": trial(candidate),
        "lineage": packed_graph,
        "publication": trial(doc, lineage=True),
        "publication_packing_only_lineage_bytes": len(data)
        - len(canonical_bytes(graph))
        + packed_graph["packed_bytes"],
    }
    del doc, candidate, graph, data
    raw = Snapshots(FixtureStore(root)).get(cut["snapshot_id"]).payload.raw
    measurements["snapshot"] = trial(strict_loads(raw))
    if measurements["snapshot"]["raw_sha"] != cut["snapshot_id"][4:]:
        raise ValueError("UNEXPECTED_SNAPSHOT")
    return {
        "platform": platform.system(),
        "python": platform.python_version(),
        "scope": "Experimental encoding sizes for one synthetic forecast. No production decoder, publication or database benchmark.",
        "synthetic": True,
        "snapshot_id": cut["snapshot_id"],
        "candidate_id": cut["candidate_id"],
        "content_sha": cut["content_sha"],
        "jobs": cut["jobs"],
        "dispositions": cut["dispositions"],
        "raw_limit_bytes": _MAX_BYTES,
        "measurements": measurements,
        "process_peak_kib_including_checks": getrusage(RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    if platform.system() != "Linux":
        raise RuntimeError("Requires Linux ru_maxrss")
    with TemporaryDirectory() as folder:
        root = Path(folder)
        print(json.dumps(profile(root, write_wire(root)), indent=2, sort_keys=True))
