"""50 distinct synthetic job and graph projections. Offline sizing only."""

import json
import os
import resource
import signal
import struct
from base64 import b64decode, b64encode
from collections import Counter
from hashlib import sha256
from time import perf_counter_ns, process_time_ns

from focus.ids import digest_id
from focus.simulation.production_workload import WorkloadProfile, build_workload

from .pack import BOUND, canonical, check, digest
from .source import HERE, INPUT

KIND = ("WORK", "IP_QA", "FINAL_QA", "RELEASE")
RULE = ("SOURCE_PNET", "REWORK_INJECTED", "PHASE_CHAIN", "AND_RELEASE")
JOB = struct.Struct("<32sBBBH")
PHASE = struct.Struct("<32sHBB")
EDGE = struct.Struct("<32sHHBI")
MISSING = 65535
PROFILE = WorkloadProfile(open_rework_percent=100)
MODELS = {1301 + i: (10, 9, 8)[i % 3] for i in range(50)}


def phases(job, index):
    # Mirror the fixture's final checks at each position entry and the two
    # intermediate holds for the first baseline job of position one.
    yield 0, 0
    if not job.rework and index % 1125 == 0:
        if job.position == 1:
            yield 1, 0
            yield 0, 1
            yield 1, 1
            yield 0, 2
        yield 2, 0
    yield 3, 0


def rows(workload, line, offset, *, compact=False):
    jobs = []
    nodes = []
    links = []
    lookup = {}
    starts = []
    ends = []
    repairs = []

    def edge(pred, succ, rule, source_ordinal):
        a, b = nodes[pred][0], nodes[succ][0]
        if compact:
            # Only the closed fixture domain is safe for this literal encoding.
            # All input digests are exactly 32 bytes and rules come from RULE.
            payload = (
                b'["PHS-'
                + a.hex().encode()
                + b'","PHS-'
                + b.hex().encode()
                + b'","FS",0,"'
                + RULE[rule].encode()
                + b'"]'
            )
            ident = sha256(payload).digest()
        else:
            ident = bytes.fromhex(
                digest_id("EDG", ("PHS-" + a.hex(), "PHS-" + b.hex(), "FS", 0, RULE[rule]))[4:]
            )
        links.append((ident, pred, succ, rule, source_ordinal))

    for j, job in enumerate(workload.iter_jobs(line)):
        key = job.key
        check(key.line == line and job.native_id not in lookup and job.open, "job")
        lookup[job.native_id] = j
        name = job.native_id.encode("ascii")
        parent = lookup[job.parent_soi] if job.rework else MISSING
        if job.rework:
            repairs.append((j, parent))
        if compact:
            key_bytes = canonical(key.identity_tuple())
            job_id = sha256(key_bytes).digest()
        else:
            job_id = bytes.fromhex(key.id[4:])
        jobs.append((job_id, job.position, int(job.open), len(name), parent, name))
        starts.append(len(nodes))
        for kind, number in phases(job, j):
            if compact:
                ident = sha256(
                    b"[" + key_bytes + b',"' + KIND[kind].encode() + b'",' + str(number).encode() + b"]"
                ).digest()
            else:
                ident = bytes.fromhex(digest_id("PHS", (key, KIND[kind], number))[4:])
            nodes.append((ident, j, kind, number))
            if starts[-1] != len(nodes) - 1:
                edge(len(nodes) - 2, len(nodes) - 1, 3 if kind == 3 else 2, j)
        ends.append(len(nodes) - 1)

    for i, ref in enumerate(workload.iter_edges(line)):
        check(
            ref.predecessor.line == ref.successor.line == line and ref.relationship == "FS",
            "cross-line",
        )
        left = lookup[ref.predecessor.native_id]
        right = lookup[ref.successor.native_id]
        edge(ends[left], starts[right], 0, offset + i)
    for i, (child, parent) in enumerate(repairs):
        check(parent < 4500 <= child, "parent")
        edge(ends[child], starts[parent], 1, 3000 * (line - 1301) + i)
    check(len(jobs) == 7500 and len(nodes) == 15008 and len(repairs) == 3000, "inventory")
    for records in (jobs, nodes, links):
        check(len({r[0] for r in records}) == len(records), "identity")
    return jobs, nodes, links


def compare_one(source):
    src = json.loads((HERE / "source.json").read_text())
    raw = INPUT.read_bytes()
    check(src["raw_sha256"] == digest(raw), "anchor source")
    cut = json.loads(raw)
    jobs, nodes, links = source
    expected = {r["job_id"]: r["soi"] for r in cut["census"]["jobs"]}
    check(expected == {"JOB-" + r[0].hex(): r[-1].decode() for r in jobs}, "anchor jobs")
    expected = {
        r["id"]: (r["job"], r["kind"], r["ordinal"]) for r in cut["sections"]["quality"]["phases"]
    }
    check(
        expected == {"PHS-" + r.hex(): ("JOB-" + jobs[j][0].hex(), KIND[k], n) for r, j, k, n in nodes},
        "anchor phases",
    )
    edges = cut["sections"]["graph"]["edges"]
    expected = {
        r["id"]: (r["pred"], r["succ"], r["rule"], r["type"], r["lag_minutes"])
        for r in edges
        if r["rule"] != "PART_RELEASE"
    }
    check(
        expected
        == {
            "EDG-" + r.hex(): ("PHS-" + nodes[a][0].hex(), "PHS-" + nodes[b][0].hex(), RULE[k], "FS", 0)
            for r, a, b, k, _ in links
        },
        "anchor edges",
    )
    check(len(edges) - len(expected) == 1, "part exception")
    return {
        "line": 1301,
        "jobs": len(jobs),
        "phases": len(nodes),
        "edges": len(links),
        "excluded_part_edges": 1,
        "source_sha256": src["raw_sha256"],
    }


def frame(line, model, source):
    jobs, nodes, links = source
    payload = bytearray()
    for ident, pos, opened, size, parent, name in jobs:
        payload.extend(JOB.pack(ident, pos, opened, size, parent))
        payload.extend(name)
    for fmt, rows_in in ((PHASE, nodes), (EDGE, links)):
        for row in rows_in:
            payload.extend(fmt.pack(*row))
    return canonical(
        {
            "line": line,
            "model": model,
            "counts": list(map(len, source)),
            "sha256": digest(payload),
            "data": b64encode(payload).decode(),
        }
    )


def verify(doc, line, model, source):
    rec = json.loads(doc)
    check(
        rec["line"] == line and rec["model"] == model and rec["counts"] == list(map(len, source)),
        "frame",
    )
    payload = b64decode(rec["data"], validate=True)
    check(digest(payload) == rec["sha256"], "frame hash")
    p = 0
    for fmt, rows_in in zip((JOB, PHASE, EDGE), source, strict=True):
        for row in rows_in:
            restored = fmt.unpack_from(payload, p)
            p += fmt.size
            if fmt == JOB:
                size = restored[3]
                restored += (payload[p : p + size],)
                p += size
            check(row == restored, "row mismatch")
    check(p == len(payload), "trailing payload")
    return p


def main():
    os.nice(15)
    signal.alarm(360)
    resource.setrlimit(resource.RLIMIT_AS, (1_900_000_000, 1_900_000_000))
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    start = perf_counter_ns()
    cpu = process_time_ns()
    workload = build_workload(MODELS, PROFILE)
    offsets = {}
    n = 0
    for model in workload.templates:
        offsets[model] = n
        n += sum(1 for _ in workload.iter_network(model))
    first = rows(workload, 1301, offsets[10])
    anchor = compare_one(first)
    del first
    setup_ns = perf_counter_ns() - start
    baseline = measure(workload, offsets, compact=False)
    replay = measure(workload, offsets, compact=True)
    for field in ("counts_and_sizes", "frame_checks", "root_sha256"):
        check(baseline[field] == replay[field], "replay mismatch " + field)
    end = perf_counter_ns()
    cpu_end = process_time_ns()
    prior = json.loads((HERE / "result.json").read_text())
    check(prior["source_sha256"] == anchor["source_sha256"], "base")
    total = baseline["counts_and_sizes"]
    measured = sum(total[k] for k in ("jobs", "phases", "edges"))
    per_line = sum(anchor[k] for k in ("jobs", "phases", "edges"))
    # Only substitute the exact fixed-width digest atoms. Keep all other
    # content, even overlapping references, as an explicit allowance.
    residual = prior["wire_bytes"] - per_line * 44
    del replay["frame_checks"], replay["counts_and_sizes"]
    report = {
        "scope": "SYNTHETIC_JOB_AND_GRAPH_PROJECTION_ONLY",
        "pin": sorted(os.sched_getaffinity(0)),
        "nice": os.nice(0),
        "model_mix": dict(Counter(MODELS.values())),
        "template_links": n,
        "anchor_check": anchor,
        "wall_ns": end - start,
        "cpu_ns": cpu_end - cpu,
        "setup_and_anchor_ns": setup_ns,
        "application_ids": baseline,
        "specialized_ids": replay,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "sensitivity_only": {
            "cap_bytes": BOUND,
            "actual_digest_count": measured,
            "anchor_residual_bytes_per_line": residual,
            "fixed_residual_plus_actual_digest_bytes": 50 * residual + measured * 44,
            "fixed_residual_plus_entire_projection_bytes": 50 * residual + total["wire_bytes"],
        },
    }
    (HERE / "fleet.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    del baseline["frame_checks"]
    print(report)


def measure(workload, offsets, *, compact):
    main_start = perf_counter_ns()
    cpu_start = process_time_ns()
    total = Counter()
    timings = Counter()
    results = []
    state = sha256()

    def emit(chunk):
        total["wire_bytes"] += len(chunk)
        state.update(chunk)

    emit(b'{"frames":[')
    for i, (line, model) in enumerate(MODELS.items()):
        begin = perf_counter_ns()
        source = rows(workload, line, offsets[model], compact=compact)
        middle = perf_counter_ns()
        doc = frame(line, model, source)
        if i:
            emit(b",")
        emit(doc)
        encoded = perf_counter_ns()
        binary = verify(doc, line, model, source)
        after = perf_counter_ns()
        timings["generate_rows_ids_ns"] += middle - begin
        timings["pack_emit_ns"] += encoded - middle
        timings["decode_check_ns"] += after - encoded
        jobs, nodes, links = source
        result = {
            "line": line,
            "model": model,
            "wire_bytes": len(doc),
            "sha256": digest(doc),
            "edges": len(links),
        }
        results.append(result)
        total.update(
            {"binary_bytes": binary, "jobs": len(jobs), "phases": len(nodes), "edges": len(links)}
        )
        total.update(RULE[k] for _, _, _, k, _ in links)
        if i % 10 == 0:
            print(line, (after - main_start) / 1e9, flush=True)
        del jobs, nodes, links, source, doc
    check(len({v["sha256"] for v in results}) == 50, "frame uniqueness")
    emit(
        b'],"metadata":'
        + canonical(
            {
                "version": "synthetic-projection-1",
                "site": workload.site,
                "program": workload.program,
                "profile": PROFILE.parameters(),
                "kinds": KIND,
                "rules": RULE,
                "relationship": "FS",
                "lag": 0,
                "layouts": [JOB.format, PHASE.format, EDGE.format],
                "template_offsets": offsets,
                "frame_hashes": [r["sha256"] for r in results],
            }
        )
        + b"}"
    )
    end = perf_counter_ns()
    cpu_end = process_time_ns()
    return {
        "counts_and_sizes": dict(total),
        "frame_checks": results,
        "root_sha256": state.hexdigest(),
        "projection_wall_ns": end - main_start,
        "projection_cpu_ns": cpu_end - cpu_start,
        "timings": dict(timings),
    }


if __name__ == "__main__":
    main()
