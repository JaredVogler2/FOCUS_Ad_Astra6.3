"""Offline edge representation for one bounded pair of verified fixture cuts."""

import gzip
import json
import resource
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from focus.codec import encode_plain, strict_loads
from focus.data import projections
from focus.data.phase_projection import EDGE
from focus.ids import require_id

from .inputs import cut, refresh

COLUMNS, CASTS = projections._layout(EDGE)
LIMIT = 32768
MAX_WIRE = 32 << 20


def check(ok):
    if not ok:
        raise ValueError("EDGE_STUDY_MISMATCH")


def verify(rows, meta):
    """Digest every typed field in primary key order including the snapshot ID."""
    require_id(meta["snapshot"], "SNP")
    require_id(meta["source"], "RUN")
    check(len(rows) == meta["edges"] <= LIMIT)
    digest = sha256()
    last = ""
    for row in rows:
        check(type(row) is tuple and len(row) == len(COLUMNS))
        for cast, value in zip(CASTS, row, strict=True):
            cast(value)
        check(row[0] == meta["snapshot"] and last < row[1])
        last = row[1]
        digest.update(encode_plain(row) + b"\n")
    check(digest.hexdigest() == meta["digest"])


def references(row, run):
    refs = strict_loads(row[-1])
    check(type(refs) is list and encode_plain(refs).decode() == row[-1])
    for ref in refs:
        check(
            type(ref) is dict
            and ref.get("source_run_id") == run
            and type(ref.get("ordinal")) is int
            and ref["ordinal"] >= 0
        )
    return refs


def pack(old, new):
    """Use an old row slot only for a byte-identical structural vector."""
    before, prior = old
    after, target = new
    verify(prior, before)
    verify(target, after)
    check(before["snapshot"] != after["snapshot"] and before["source"] != after["source"])
    index = {r[1]: i for i, r in enumerate(prior)}
    dictionary, groups, records = {}, [], []
    for row in target:
        refs = []
        for ref in references(row, after["source"]):
            ordinal = ref.pop("ordinal")
            key = encode_plain(ref)
            if key not in dictionary:
                dictionary[key] = len(groups)
                groups.append(ref)
            refs.append([dictionary[key], ordinal])
        slot = index.get(row[1])
        body = row[1:-1]
        if slot is not None and encode_plain(body) == encode_plain(prior[slot][1:-1]):
            body = slot
        records.append([body, refs])
    wire = encode_plain([before["digest"], after["snapshot"], groups, records])
    check(len(wire) <= MAX_WIRE)
    return wire


def unpack(old, after, wire):
    """Expected target manifest is supplied independently of the proposed encoding."""
    before, prior = old
    verify(prior, before)
    check(before["snapshot"] != after["snapshot"] and before["source"] != after["source"])
    check(type(wire) is bytes and len(wire) <= MAX_WIRE)
    base, sid, groups, records = strict_loads(wire)
    check(base == before["digest"] and sid == after["snapshot"])
    check(type(records) is list and len(records) == after["edges"] <= LIMIT)
    check(type(groups) is list)
    bound = 64 << 20
    sizes = [len(encode_plain(group)) for group in groups]
    result = []
    used = set()
    for body, refs in records:
        check(type(refs) is list)
        if type(body) is int:
            check(0 <= body < len(prior))
            body = prior[body][1:-1]
        else:
            check(type(body) is list and len(body) == len(COLUMNS) - 2)
        current = []
        for group, ordinal in refs:
            check(type(group) is int and 0 <= group < len(groups))
            check(type(ordinal) is int and ordinal >= 0)
            bound -= sizes[group] + len(str(ordinal)) + 16
            check(bound >= 0)
            binding = groups[group]
            check(
                type(binding) is dict
                and "ordinal" not in binding
                and binding.get("source_run_id") == after["source"]
            )
            used.add(group)
            current.append(binding | {"ordinal": ordinal})
        result.append((sid, *body, encode_plain(current).decode()))
    check(len(used) == len(groups))
    verify(result, after)
    return result


def explain(old, new):
    a = {r[1]: r for r in old[1]}
    b = {r[1]: r for r in new[1]}
    totals = Counter(removed=len(a.keys() - b.keys()), added=len(b.keys() - a.keys()))
    explanations = defaultdict(Counter)
    for k in a.keys() & b.keys():
        changed = [
            name
            for name, x, y in zip(COLUMNS[1:], a[k][1:], b[k][1:], strict=True)
            if type(x) is not type(y) or x != y
        ]
        basis = b[k][10]
        if not changed:
            totals["same"] += 1
            explanations[basis]["same"] += 1
        elif changed == ["EvidenceRefsJson"]:
            totals["evidence_only"] += 1
            left = references(a[k], old[0]["source"])
            right = references(b[k], new[0]["source"])
            fields = {
                name
                for p, q in zip(left, right)
                for name in p.keys() | q.keys()
                if name not in p
                or name not in q
                or type(p[name]) is not type(q[name])
                or p[name] != q[name]
            }
            if len(left) != len(right):
                fields.add("count")
            explanations[basis][",".join(sorted(fields))] += 1
        else:
            totals["changed_structure"] += 1
            explanations[basis][",".join(changed)] += 1
    return dict(totals), dict(explanations)


def main(root):
    old, new = (cut(root, t) for t in (refresh.CUTOFF, refresh._SECOND))
    start = perf_counter_ns()
    wire = pack(old, new)
    mid = perf_counter_ns()
    decoded = unpack(old, new[0], wire)
    stop = perf_counter_ns()
    check(decoded == new[1])
    verify(old[1], old[0])
    _, _, groups, records = strict_loads(wire)
    counts, changes = explain(old, new)
    direct = encode_plain([new[0]["snapshot"], [r[1:] for r in new[1]]])
    evidence = [[body, r[-1]] for (body, _), r in zip(records, new[1], strict=True)]
    simple = encode_plain([old[0]["digest"], new[0]["snapshot"], evidence])
    independent = encode_plain(
        [
            new[0]["snapshot"],
            groups,
            [[row[1:-1], refs] for row, (_, refs) in zip(new[1], records, strict=True)],
        ]
    )

    def size(blob):
        return {"bytes": len(blob), "gzip_bytes": len(gzip.compress(blob, compresslevel=3, mtime=0))}

    return {
        "fixture_only": True,
        "columns": list(COLUMNS),
        "first": old[0],
        "second": new[0],
        "changes": counts,
        "changed_fields_per_matched_edge": changes,
        "shared_structures": sum(type(body) is int for body, _ in records),
        "binding_groups": len(groups),
        "refs": sum(len(refs) for _, refs in records),
        "sizes": {
            "direct": size(direct),
            "bindings_only": size(independent),
            "shared_structure": size(simple),
            "shared_and_bound": size(wire),
        },
        "wire_sha": sha256(wire).hexdigest(),
        "verified_target": True,
        "pack_ms": (mid - start) / 1e6,
        "unpack_ms": (stop - mid) / 1e6,
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as root:
        print(json.dumps(main(Path(root)), indent=2, sort_keys=True))
