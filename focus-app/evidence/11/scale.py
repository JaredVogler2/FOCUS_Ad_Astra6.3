"""Run separately per aircraft count to isolate peak working memory. No plan is emitted."""

import argparse
import resource
from hashlib import sha256
from itertools import batched
from time import perf_counter_ns

from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.graph import build_topology, propagate
from focus.data.graph_encoding import encode_job_edges, iter_job_edges
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import load_policy_set

TASKS = 7501
COMPLETE = 3000
DISTANCES = (1, 2, 4, 8)


def verify_encoding(graph):
    start = perf_counter_ns()
    wire = canonical_bytes(encode_job_edges(graph.edges, graph.order))
    encoded_at = perf_counter_ns()
    data = strict_loads(wire)
    decoded = iter_job_edges({"job_edges": data, "topo_order": graph.order})
    total = 1
    digest = sha256()
    for expected, actual in zip(batched(graph.edges, 4096), batched(decoded, 4096), strict=True):
        raw = canonical_bytes(expected)
        assert raw == canonical_bytes(actual)
        digest.update(raw)
        total += len(raw) - 1
    return {
        "job_edge_bytes": len(wire),
        "unpacked_bytes": total,
        "unique_rules": len(data["attributes"]),
        "unpacked_batches_sha256": digest.hexdigest(),
        "encode_us": (encoded_at - start) // 1000,
        "encode_verify_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def run(count, verify=False):
    settings = load_settings({})
    policy = load_policy_set(settings).planning
    names = [f"DEMO-J{i:05d}" for i in range(TASKS)]
    lines = range(1531, 1531 + count)
    jobs = tuple(
        {
            "LINE_NUMBER": line,
            "SHOP_ORDER_IDENTIFIER": name,
            "SHOP_ORDER_STATUS": "COMPLETE" if index < COMPLETE else "AVAILABLE",
            "TEAM": "PROD-A",
        }
        for line in lines
        for index, name in enumerate(names)
    )
    template = [
        {
            "PREDECESSOR_SOI": names[i - d],
            "SUCCESSOR_SOI": names[i],
            "IS_HARD": "Y",
            "RELATIONSHIP_TYPE": "FINISH <= START",
            "OFFSET_MINUTES": 0,
        }
        for i in range(TASKS)
        for d in DISTANCES
        if i >= d
    ]
    run_id = digest_id("RUN", ("graph-scale", count))
    ds = digest_id("DS", (run_id, "pnet_dag"))
    content = sha256(b"".join(canonical_bytes(r) + b"\n" for r in template)).hexdigest()

    def evidence(name, ordinal, revision=None):
        assert name == "pnet_dag"
        return EvidenceRef(ds, ordinal, revision, "0" * 64, "0" * 64, content, None, None, run_id)

    t0 = perf_counter_ns()
    census = build_census(
        CaptureResult("master_task_list", "ROWS", jobs), ScopeConfig("DEMO", "787"), policy
    )
    book = DispositionBook.from_census(census)
    del jobs
    t1 = perf_counter_ns()
    graph = build_topology(
        census, policy, "FIXTURE", template, (), (), book, {"pnet_dag": ds}, run_id, evidence=evidence
    )
    t2 = perf_counter_ns()
    # Test cross-line independence. Mark a single unreceived part at the first open job.
    job = census.job_index[lines[0], names[COMPLETE]]
    book.flag_executable_only(job, "PART_NOT_RECEIVED")
    book.flag_conditional(job, "PART_CONDITIONAL")
    propagate(graph, book, census.verified_complete, census.label)
    t3 = perf_counter_ns()
    positions = {job: i for i, job in enumerate(graph.order)}
    assert not graph.cycles and len(positions) == len(census.by_id) == count * TASKS
    assert len(graph.edges) == len(template) * count
    assert all(
        (e.succ_job in census.verified_complete or positions[e.pred_job] < positions[e.succ_job])
        and census.by_id[e.pred_job].key.line == census.by_id[e.succ_job].key.line == e.line
        for e in graph.edges
    )
    assert sum(book.executable_only_any(j) for j in graph.order) == TASKS - COMPLETE
    assert sum(book.conditional_any(j) for j in graph.order) == TASKS - COMPLETE
    assert all(book.executable_only_any(census.job_index[lines[0], name]) for name in names[COMPLETE:])
    return {
        "aircraft": count,
        "jobs": len(positions),
        "verified_complete": len(census.verified_complete),
        "template_rows": len(template),
        "hard_edges": len(graph.edges),
        "forecast_only": TASKS - COMPLETE,
        "cycles": len(graph.cycles),
        "order_sha256": sha256("".join(graph.order).encode()).hexdigest(),
        "census_us": (t1 - t0) // 1000,
        "topology_us": (t2 - t1) // 1000,
        "propagate_us": (t3 - t2) // 1000,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        **(verify_encoding(graph) if verify else {}),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("aircraft", type=int, choices=range(1, 301))
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    print(canonical_bytes(run(args.aircraft, args.verify)).decode())
