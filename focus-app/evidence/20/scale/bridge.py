"""Trusted fixture readback probe. Hydrate one frame's typed staging views, never promote it."""

import json
import resource
from base64 import b64decode
from collections import Counter
from time import perf_counter_ns, process_time_ns

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.staging_snapshot import _census, _sections
from focus.policy import load_policy_set

from .aggregate import CACHE, CUTOFF, NUMBERS, base, check, read_frame, work_limits


def restore(raw, meta):
    """Rebuild a line without a reference byte buffer. Bind both digests and lengths."""
    size = base.count(meta["v1_bytes"], base.LIMITS["raw"])
    check(
        len(raw) == base.count(meta["wire_bytes"], base.LIMITS["wire"])
        and base.digest(raw) == meta["wire_sha"],
        "frame",
    )
    header = json.loads(raw)
    check(header["version"] == base.VERSION and base.canonical(header) == raw, "format")
    check(
        header["source_bytes"] == size and header["source_sha256"] == meta["v1_sha"], "header binding"
    )
    payload = b64decode(header["payload"], validate=True)
    check(base.digest(payload) == header["payload_sha256"], "payload")
    reader = base.Reader(payload)
    values = base.read_dictionary(
        base.Reader(reader.take(base.count(header["dictionary_bytes"], len(payload)))),
        base.count(header["dictionary_count"], base.LIMITS["dict"]),
        header["types"],
    )
    fields = [k.encode() for k in header["fields"]]
    count = base.count(len(fields), base.LIMITS["columns"])
    order_desc, *descs = header["streams"]
    check(len(descs) == len(set(fields)) == count, "field census")
    order = base.read_series(reader, order_desc, count)
    frequencies = Counter(order)
    check(len(frequencies) == count and len(order) == meta["event_count"], "order")
    columns = []
    for i, desc in enumerate(descs):
        check(base.count(desc[0], base.LIMITS["items"]) == frequencies[i], "values")
        columns.append(iter(base.read_series(reader, desc, len(values))))
    reader.done()
    text = bytearray()
    for i in order:
        key = fields[i]
        scalar = values[next(columns[i])]
        check(len(text) + len(key) + len(scalar) <= size, "expansion")
        text.extend(key)
        text.extend(scalar)
    tail = header["tail"].encode()
    check(len(text) + len(tail) == size, "expansion")
    text.extend(tail)
    check(base.digest(text) == meta["v1_sha"], "expanded digest")
    return bytes(text)


def hydrate(meta):
    line = meta["line"]
    stats = {}
    policy = load_policy_set(load_settings({})).planning
    cpu = process_time_ns()
    wall = perf_counter_ns()

    def tick(name):
        nonlocal cpu, wall
        now = perf_counter_ns()
        clock = process_time_ns()
        stats[name] = [now - wall, clock - cpu]
        cpu, wall = clock, now

    raw = restore(read_frame(line), meta)
    tick("read_and_expand")
    body = strict_loads(raw)
    del raw
    tick("strict_loads")
    check(
        body["policy_id"] == meta["policy_id"] == policy.policy_id
        and body["source_run_id"] == meta["source_run_id"]
        and canonical_bytes(body["cutoff_utc"]) == canonical_bytes(CUTOFF)
        and body["schema_version"] == 1
        and len(body["datasets"]) == meta["dataset_count"]
        and body["gaps_summary"] == meta["gaps"],
        "metadata",
    )
    for name, sha in meta["shared_sha"].items():
        check(body["datasets"][name]["content_sha"] == sha, "shared binding")
    census = _census(body)
    sections = _sections(body["sections"], policy)
    tick("typed_staging_views")
    graph = sections["graph"]
    phases = sections["phases"]
    econ = sections["economics"][line]
    jobs = census.by_id
    check(
        set(census.lines) == set(sections["economics"]) == {line}
        and len(jobs) == meta["counts"]["CensusJobs"],
        "census",
    )
    check(
        econ.daily_rate_cents is not None
        and econ.due_minute is not None
        and econ.minor_model == meta["model"],
        "economics",
    )
    check(
        len(phases) == meta["phases"] and all(p.job in jobs and p.line == line for p in phases),
        "phases",
    )
    check(
        len(graph.edges) == meta["phase_edges"]
        and Counter(e.rule for e in graph.edges) == meta["rules"],
        "edges",
    )
    check(len(graph.rework_links) == meta["rework"], "rework")
    reqs = sections["qualifications"].requirements
    estimates = sections["durations"].estimates
    check(jobs.keys() == reqs.keys() == estimates.keys(), "coverage")
    check(
        all(reqs[k].line == line and reqs[k].job == estimates[k].job_id == k for k in jobs), "job links"
    )
    tick("checks")
    return {
        "scope": "OFFLINE_SYNTHETIC_ONE_FRAME_TYPED_VIEW_ONLY",
        "line": line,
        "wire_sha": meta["wire_sha"],
        "v1_sha": meta["v1_sha"],
        "source_run_id": meta["source_run_id"],
        "jobs": len(jobs),
        "phases": len(phases),
        "edges": len(graph.edges),
        "rework": len(graph.rework_links),
        "requirements": len(reqs),
        "estimates": len(estimates),
        "typed_sections": sorted(sections),
        "people": len(sections["workforce"].people),
        "holdings": len(sections["qualifications"].holdings),
        "shortages": len(sections["parts"].shortages),
        "release_milestones": len(graph.release_milestones),
        "cs_facts": len(sections["cs_facts"].cs_facts),
        "policy_id": policy.policy_id,
        "wall_cpu_ns": stats,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    first = NUMBERS[0]
    work_limits(first)
    print(
        json.dumps(
            hydrate(json.loads((CACHE / f"{first}.json").read_bytes())), indent=2, sort_keys=True
        )
    )
