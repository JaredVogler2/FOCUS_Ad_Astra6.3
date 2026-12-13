"""Check aircraft-qualified baseline and rework topology at full census volume, without placement."""

import argparse
import resource
from collections import Counter
from hashlib import sha256
from time import perf_counter_ns

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.graph import build_topology
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import load_policy_set
from focus.simulation.production_workload import WorkloadProfile, build_workload


def run(n=50, open_percent=30, network="interwoven"):
    begin = perf_counter_ns()
    policy = load_policy_set(load_settings({})).planning
    profile = WorkloadProfile(open_rework_percent=open_percent, network=network)
    fleet = build_workload({1201 + i: 8 + i % 3 for i in range(n)}, profile)
    expected = fleet.measure()
    jobs = tuple(
        {
            "LINE_NUMBER": job.line,
            "SHOP_ORDER_IDENTIFIER": job.native_id,
            "MINOR_MODEL_IDENT": str(job.model),
            "PARENT_SOI": job.parent_soi,
            "IS_REWORK": job.rework,
            "SHOP_ORDER_STATUS": "AVAILABLE" if job.open else "COMPLETE",
            "TEAM": "PROD-A",
        }
        for job in fleet.iter_jobs()
    )
    setup = perf_counter_ns()
    census = build_census(
        CaptureResult("master_task_list", "ROWS", jobs), ScopeConfig("DEMO", "787"), policy
    )
    del jobs
    book = DispositionBook.from_census(census)
    assert len(census.by_id) == expected["jobs"]
    assert len(census.verified_complete) == expected["jobs"] - expected["open_jobs"]
    seeded = perf_counter_ns()
    pnet = tuple(fleet.iter_pnet_rows())
    neo = tuple(fleet.iter_rework_rows())
    classifications = tuple(
        {
            "LINE_NUMBER": r["LINE_NUMBER"],
            "CHILD_SOI": r["CHILD_SOI"],
            "ROOT_SOI": r["PARENT_SOI"],
            "REWORK_CLASS": "NC",
            "DEFECT_ORIGIN_TEAM": "PROD-A",
        }
        for r in neo
    )
    data = {"pnet_dag": pnet, "neo_graph_rework": neo, "rework_classification": classifications}
    run_id = digest_id("RUN", ("network-trial", expected["sha256"]))
    ids = {name: digest_id("DS", (run_id, name)) for name in data}
    hashes = {}
    for name, rows in data.items():
        digest = sha256()
        for row in rows:
            digest.update(canonical_bytes(row) + b"\n")
        hashes[name] = digest.hexdigest()

    def evidence(name, ordinal, revision=None):
        assert 0 <= ordinal < len(data[name])
        return EvidenceRef(
            ids[name], ordinal, revision, "0" * 64, "0" * 64, hashes[name], None, None, run_id
        )

    started = perf_counter_ns()
    graph = build_topology(
        census, policy, "FIXTURE", pnet, neo, classifications, book, ids, run_id, evidence=evidence
    )
    ended = perf_counter_ns()
    assert not graph.cycles
    indices = {job: i for i, job in enumerate(graph.order)}
    assert len(indices) == expected["jobs"]
    assert len(graph.rework_links) == expected["rework_tasks"]
    for r in graph.rework_links:
        assert r.link_status == "LINKED" and not r.reasons
        assert r.root_job == census.job_index[r.line, r.parent_soi]
        assert r.child_job == census.job_index[r.line, r.child_soi]
        assert (r.injection_basis != "NONE") == (r.child_job not in census.verified_complete)
        if r.injection_basis != "NONE":
            assert r.child_job in graph.hard_preds[r.root_job]
    by_type = Counter()
    baseline = {key: job for key, job in census.by_id.items() if job.key.native_id.startswith("B-")}
    assert len(baseline) == expected["baseline_tasks"]
    incoming = Counter()
    outgoing = Counter()
    mixed = 0
    boundary = 0
    width = min(64, max(2, profile.baseline_tasks // 5))
    positions = {t.native_id: t.position for tasks in fleet.templates.values() for t in tasks}
    for edge in graph.edges:
        a, b = edge.pred_job, edge.succ_job
        assert census.by_id[a].key.line == edge.line == census.by_id[b].key.line
        assert indices[a] < indices[b] and edge.hard
        by_type[edge.type.value] += 1
        if edge.rule == "SOURCE_PNET":
            incoming[b] += 1
            outgoing[a] += 1
            pred = baseline[a].key.native_id
            succ = baseline[b].key.native_id
            boundary += positions[pred] != positions[succ]
            mixed += int(succ[-5:]) - int(pred[-5:]) > 2 * (width + 1)
    before = Counter(incoming[k] for k in baseline)
    after = Counter(outgoing[k] for k in baseline)
    assert sum(incoming.values()) == sum(outgoing.values()) == expected["aircraft_edges"]
    if network == "interwoven":
        assert set(before) == set(after) == {0, 2, 3, 4, 5}
        assert all(incoming[k] or outgoing[k] for k in baseline)
        assert set(by_type) == {"FS"} and mixed and boundary
    assert len(graph.edges) == expected["aircraft_edges"] + expected["open_rework"]
    finish = perf_counter_ns()
    return {
        "scope": "SYNTHETIC_CENSUS_AND_TOPOLOGY_ONLY",
        "profile": profile.parameters(),
        "inventory": expected,
        "observations": dict(graph.counts),
        "rework_links": len(graph.rework_links),
        "hard_edges": len(graph.edges),
        "edge_types": by_type,
        "baseline_predecessors": {str(k): v for k, v in sorted(before.items())},
        "baseline_successors": {str(k): v for k, v in sorted(after.items())},
        "baseline_cross_position": boundary,
        "baseline_over_two_layer_widths": mixed,
        "cycles": len(graph.cycles),
        "cross_aircraft_edges": 0,
        "network_inputs_sha256": hashes,
        "timings_ms": {
            "generate_jobs": (setup - begin) // 1000000,
            "census": (seeded - setup) // 1000000,
            "generate_network_and_evidence": (started - seeded) // 1000000,
            "resolve_network": (ended - started) // 1000000,
            "checks": (finish - ended) // 1000000,
            "total": (finish - begin) // 1000000,
        },
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aircraft", type=int, default=50)
    parser.add_argument("--open-percent", type=int, default=30)
    parser.add_argument("--network", choices=("interwoven", "stress"), default="interwoven")
    args = parser.parse_args()
    print(canonical_bytes(run(args.aircraft, args.open_percent, args.network)).decode())
