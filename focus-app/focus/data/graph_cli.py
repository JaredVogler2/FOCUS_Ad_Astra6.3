"""Scoped, read-only display of captured job dependencies and release evidence."""

import re
from collections import Counter, defaultdict

from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.dense_snapshot import document as snapshot_document
from focus.data.fixture_access import fixture_store, in_scope
from focus.data.graph_encoding import iter_job_edges
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.ids import require_id


def _selection(args):
    if args.job is not None:
        line, _, soi = args.job.partition("/")
        if not soi.strip():
            raise InvalidArguments()
    else:
        line, soi = args.line, None
    if not re.fullmatch("[1-9][0-9]{0,9}", line) or int(line) > 2**31 - 1:
        raise InvalidArguments()
    try:
        return require_id(args.snapshot, "SNP"), int(line), soi
    except ValueError:
        raise InvalidArguments() from None


def _dependencies(graph, line, jobs, ids, whole_line):
    """Show direct edges, but follow active hard predecessors and partners for releases."""
    line_edges = iter_job_edges(graph, line)
    if whole_line:
        return list(line_edges), ids

    active = {j["job_id"] for j in jobs if j["disposition"] != "VERIFIED_COMPLETE"}
    incoming = defaultdict(list)
    direct = []
    for edge in line_edges:
        pred, succ = edge["pred_job"], edge["succ_job"]
        if pred in ids or succ in ids:
            direct.append(edge)
        if edge["hard"] and pred in active and succ in active:
            incoming[succ].append(pred)

    # A quarantined cycle may still be present in the frozen graph.
    scope = ids.copy()
    pending = list(ids)
    while pending:
        for pred in incoming.get(pending.pop(), ()):
            if pred not in scope:
                scope.add(pred)
                pending.append(pred)
    return direct, scope


def _phase_detail(sections, line, ids, labels):
    """Report only selected phases. Keep incident gates distinct from internal chains."""
    phases = []
    peers = {}
    quality = sections.get("quality", {})
    for p in quality.get("phases", ()):
        if p["line"] != line:
            continue
        if p["job"] in ids:
            phases.append(p)
        elif p["job"] in labels:
            peers[p["id"]] = p
    if {p["job"] for p in phases} != ids:
        return {"status": "unavailable", "code": "PHASES_NOT_AVAILABLE"}
    inspection = quality["inspections"]
    triggers = inspection["triggers"]
    phases.sort(key=lambda p: (labels[p["job"]], p["sequence_in_job"]))
    nodes = {p["id"] for p in phases}
    chain, dependencies, neighbors = [], [], {}
    for edge in sections["graph"]["edges"]:
        pred, succ = edge["pred"], edge["succ"]
        if pred not in nodes and succ not in nodes:
            continue
        if edge["rule"] in ("PHASE_CHAIN", "QA_PARALLEL_BRANCH", "AND_RELEASE"):
            chain.append(edge)
        else:
            dependencies.append(edge)
            for node in (pred, succ):
                if node in peers:
                    neighbors[node] = {k: peers[node][k] for k in ("job", "kind", "ordinal")}

    minutes, effort, counts = Counter(), Counter(), Counter()
    placeholders = 0
    for phase in phases:
        kind = phase["kind"]
        counts[kind] += 1
        minutes[kind] += phase["elapsed_minutes"]
        effort[kind] += phase["standard_person_minutes"]
        if kind == "WORK" and phase["elapsed_minutes"] == 0:
            placeholders += 1
    return {
        "phases": phases,
        "inspections": {job: triggers[job] for job in ids if job in triggers},
        "inspection_diagnostics": [
            d
            for d in inspection["diagnostics"]
            if d["line"] == line and (d["scope"] != "JOB" or d["entity_key"] in ids)
        ],
        "chain_edges": chain,
        "phase_dependencies": dependencies,
        "phase_neighbors": neighbors,
        "totals": {
            "counts": {
                "jobs": len(ids),
                "phases": len(phases),
                "by_kind": dict(counts),
                "work_placeholders": placeholders,
                "chain_edges": len(chain),
                "phase_dependencies": len(dependencies),
            },
            "work_minutes": None if placeholders else minutes["WORK"],
            "work_standard_person_minutes": None if placeholders else effort["WORK"],
            "ip_qa_minutes": minutes["IP_QA"],
            "final_qa_minutes": minutes["FINAL_QA"],
            "qa_minutes": minutes["IP_QA"] + minutes["FINAL_QA"],
            "other_buyoff_minutes": minutes["OTHER_BUYOFF"],
            # Parallel buyoffs contribute to workload. This sum is not a delivery forecast.
            "summed_phase_minutes": None if placeholders else minutes.total(),
            "standard_person_minutes": None if placeholders else effort.total(),
        },
    }


def selected_graph(payload, line, soi, *, phases=False):
    graph = payload["sections"].get("graph")
    parts = payload["sections"].get("parts")
    if graph is None or parts is None:
        return {"status": "unavailable", "code": "GRAPH_NOT_AVAILABLE"}
    jobs = [item for item in payload["census"]["jobs"] if item["line"] == line]
    selected = [j for j in jobs if soi is None or j["soi"] == soi]
    if not selected:
        return {"status": "invalid", "code": "JOB_NOT_FOUND" if soi is not None else "LINE_NOT_FOUND"}
    ids = {j["job_id"] for j in selected}
    edges, release_scope = _dependencies(graph, line, jobs, ids, soi is None)
    links = [l for l in graph["rework_links"] if l["child_job"] in ids or l["root_job"] in ids]
    releases = [
        m
        for m in graph["release_milestones"]
        if m["line"] == line and (soi is None or not release_scope.isdisjoint(m["scope_keys"]))
    ]
    shortage_rows = [
        s
        for s in parts["shortages"]
        if s["line"] == line
        and (
            soi is None
            or s["used_on_job"] in ids
            or not release_scope.isdisjoint(s["scope_keys"])
            or s["status"] == "UNRESOLVED_USED_ON"
        )
    ]
    neighbors = ids.copy()
    if soi is not None:
        for edge in edges:
            neighbors.update((edge["pred_job"], edge["succ_job"]))
        for link in links:
            neighbors.update((link["child_job"], link["root_job"]))
        for release in releases:
            neighbors.update(release["scope_keys"])
    labels = {j["job_id"]: j["soi"] for j in jobs if j["job_id"] in neighbors}
    detail = _phase_detail(payload["sections"], line, ids, labels) if phases else {}
    if "code" in detail:
        return detail
    return {
        "status": "ok",
        "line": line,
        "source_run_id": payload["source_run_id"],
        "cutoff": payload["cutoff_utc"],
        "policy_id": payload["policy_id"],
        "dispositions": selected,
        "labels": labels,
        **detail,
        "edges": edges,
        "rework_links": links,
        "release_milestones": releases,
        "shortages": shortage_rows,
        "cycles": [c for c in graph["cycles"] if not ids.isdisjoint(c)],
        "diagnostics": [
            d
            for group in (graph, parts)
            for d in group["diagnostics"]
            if d["line"] == line and (soi is None or d["scope"] != "JOB" or d["entity_key"] in ids)
        ],
    }


@_guard
def snapshot_graph(argv):
    parser = _Parser("snapshot-graph")
    parser.add_argument("--snapshot", required=True)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--line")
    selection.add_argument("--job")
    parser.add_argument("--phases", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    identity, line, soi = _selection(args)
    cfg = load_settings()
    missing = {"status": "unavailable", "code": "SNAPSHOT_UNAVAILABLE"}
    if cfg.role not in ("source", "app") or cfg.mode != "fixture":
        return missing
    try:
        store = fixture_store(cfg)
        if store is None or not in_scope(store, cfg.scope_key, identity, snapshot=True):
            return missing
        value = Snapshots(store).get(identity)
        if not value or value.scope != cfg.scope_key:
            return missing
        result = selected_graph(
            snapshot_document(
                value.payload.raw,
                keep={
                    ("sections", "parts"),
                    ("sections", "quality", "inspections"),
                    ("sections", "quality", "phases"),
                    ("sections", "graph"),
                },
            ),
            line,
            soi,
            phases=args.phases,
        )
        return {"snapshot_id": identity, **result}
    except SqlError as exc:
        return {"status": "error", "code": exc.code}
