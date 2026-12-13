"""Scoped, read-only display of captured job dependencies and release evidence."""

import re
from collections import defaultdict

from focus.codec import strict_loads
from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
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


def selected_graph(payload, line, soi):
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
    return {
        "status": "ok",
        "line": line,
        "source_run_id": payload["source_run_id"],
        "cutoff": payload["cutoff_utc"],
        "policy_id": payload["policy_id"],
        "dispositions": selected,
        "labels": {j["job_id"]: j["soi"] for j in jobs if j["job_id"] in neighbors},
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
    parser.add_argument("--json", action="store_true")
    identity, line, soi = _selection(parser.parse_args(argv))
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
        return {"snapshot_id": identity, **selected_graph(strict_loads(value.payload.raw), line, soi)}
    except SqlError as exc:
        return {"status": "error", "code": exc.code}
