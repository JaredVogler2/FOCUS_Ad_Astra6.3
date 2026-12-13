"""Dependency components, deterministic order and retained constraints on synthetic WIP."""

from random import Random

import pytest

from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data.datasets import CaptureResult
from focus.data.graph import (
    build_topology,
    edge_floors,
    edge_holds,
    propagate,
    segment_limit,
    tarjan_scc,
    topological_order,
    unresolved_predecessors,
)
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.ids import digest_id
from focus.policy import load_policy_set

RUN = digest_id("RUN", ("fixture", "topology"))
DS = digest_id("DS", (RUN, "pnet_dag"))


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def edge(pred, succ, kind="FINISH <= START", lag=0, hard="Y"):
    return {
        "PREDECESSOR_SOI": pred,
        "SUCCESSOR_SOI": succ,
        "RELATIONSHIP_TYPE": kind,
        "OFFSET_MINUTES": lag,
        "IS_HARD": hard,
    }


def topology(policy, edges, completed=(), lines=(1301,), mode="FIXTURE", neo=(), classification=()):
    jobs = tuple(
        {
            "LINE_NUMBER": line,
            "SHOP_ORDER_IDENTIFIER": soi,
            "SHOP_ORDER_STATUS": "COMPLETE" if soi in completed else "AVAILABLE",
            "TEAM": "PROD-A",
            "MINOR_MODEL_IDENT": "9",
        }
        for line in lines
        for soi in "ABCDE"
    )
    census = build_census(
        CaptureResult("master_task_list", "ROWS", jobs), ScopeConfig("DEMO", "787"), policy
    )
    ids = {job.key.native_id: k for k, job in census.by_id.items() if job.key.line == 1301}
    book = DispositionBook(census)

    def ref(name, index, revision=None):
        return EvidenceRef(
            digest_id("DS", (RUN, name)), index, revision, "0" * 64, "0" * 64, "0" * 64, None, None, RUN
        )

    topo = build_topology(
        census, policy, mode, edges, neo, classification, book, {"pnet_dag": DS}, RUN, evidence=ref
    )
    propagate(topo, book, census.verified_complete, census.label)
    return topo, ids, book


def test_two_links_to_one_successor(policy):
    topo, ids, _ = topology(policy, [edge("A", "C"), edge("B", "C", "START <= START", 15)])
    assert topo.hard_preds[ids["C"]] == {ids["A"], ids["B"]}
    windows = {ids["A"]: (10, 80), ids["B"]: (75, 200)}
    floors = [edge_floors(e.type, e.lag_minutes, *windows[e.pred_job])[0] for e in topo.edges]
    assert max(floors) == 90
    assert not all(
        edge_holds(e.type, e.lag_minutes, windows[e.pred_job], (89, 100)) for e in topo.edges
    )
    assert all(edge_holds(e.type, e.lag_minutes, windows[e.pred_job], (90, 100)) for e in topo.edges)
    assert segment_limit(policy) == 240


def test_absent_predecessor_never_satisfies(policy):
    t, ids, _ = topology(policy, [edge("A", "C"), edge("B", "C", "CONCURRENT")])
    assert unresolved_predecessors(t, ids["C"], {ids["B"]}, set()) == (ids["A"],)
    assert unresolved_predecessors(t, ids["C"], {ids["A"]}, set()) == (ids["B"],)
    with pytest.raises(ValueError, match="PREDECESSOR_UNRESOLVED"):
        edge_holds("FS", 0, None, (10, 20))


def test_self_edge_and_cycle_quarantined_no_deletion(policy):
    t, ids, book = topology(
        policy, [edge("A", "B"), edge("B", "C"), edge("C", "A"), edge("C", "D"), edge("E", "E")]
    )
    assert t.cycles == (tuple(sorted(ids[x] for x in "ABC")),)
    assert len(t.edges) == 4
    for name in "ABC":
        assert book.final(ids[name]) == "QUARANTINED"
        assert book.reasons(ids[name])[0].startswith("CYCLE:")
    assert book.final(ids["D"]) == "BLOCKED"
    assert book.reasons(ids["E"])[0].startswith("CYCLE_SELF_EDGE")
    assert sorted(t.order) == sorted(ids.values())


def test_cycle_through_anchor_is_not_a_cycle(policy):
    t, ids, book = topology(policy, [edge("A", "B"), edge("B", "A")], completed={"B"})
    assert not t.cycles and len(t.edges) == 2
    assert book.final(ids["A"]) == "ADMITTED"
    assert t.order.index(ids["B"]) < t.order.index(ids["A"])
    assert not unresolved_predecessors(t, ids["A"], {}, book.census.verified_complete)


def test_cycle_created_by_rework_propagates_only_on_its_line(policy):
    neo = ({"LINE_NUMBER": 1301, "PARENT_SOI": "A", "CHILD_SOI": "B", "CHILD_STATUS": "OPEN"},)
    t, ids, book = topology(policy, [edge("A", "B"), edge("B", "D")], lines=(1301, 1302), neo=neo)
    assert t.cycles == (tuple(sorted((ids["A"], ids["B"]))),)
    assert book.final(ids["D"]) == "BLOCKED"
    assert all(
        book.final(j) == "ADMITTED" for j, job in book.census.by_id.items() if job.key.line == 1302
    )
    assert sum(e.rule == "REWORK_INJECTED" for e in t.edges) == 1


def test_advisory_and_concurrency_are_outside_precedence_cycles(policy):
    t, ids, book = topology(
        policy, [edge("A", "B"), edge("B", "A", hard="N"), edge("B", "A", "CONCURRENT", 30)]
    )
    assert not t.cycles and len(t.edges) == 3
    assert t.partners[ids["A"]] == {ids["B"]}
    assert ids["A"] not in t.hard_preds
    assert all(value == "ADMITTED" for value in book.values())


def test_iterative_components_on_a_deep_graph():
    nodes = [f"j{i:05d}" for i in range(12500)]
    adj = {j: [nodes[i + 1]] for i, j in enumerate(nodes[:-1])}
    assert topological_order(reversed(nodes), {j: iter(ns) for j, ns in adj.items()}) == nodes
    adj[nodes[-1]] = [nodes[0]]
    assert tarjan_scc(reversed(nodes), adj) == [nodes]
    with pytest.raises(ValueError, match="UNKNOWN_ENDPOINT"):
        topological_order(nodes[:-1], adj)


def test_tarjan_against_independent_reachability():
    rng = Random(6951)
    nodes = list("abcdefghij")
    for _ in range(90):
        adjacency = {n: [m for m in nodes if rng.random() < 0.18] for n in nodes}
        reachable = {n: {n, *targets} for n, targets in adjacency.items()}
        for pivot in nodes:
            for n in nodes:
                if pivot in reachable[n]:
                    reachable[n].update(reachable[pivot])
        expected = {tuple(sorted(m for m in reachable[n] if n in reachable[m])) for n in nodes}
        assert tarjan_scc(nodes, adjacency) == [list(c) for c in sorted(expected)]


def test_dependency_encoding_preserves_exact_source_values_and_line_filter(policy):
    from focus.codec import canonical_bytes, strict_loads
    from focus.data.graph_encoding import encode_job_edges, iter_job_edges

    topo, _, _ = topology(
        policy,
        [edge("A", "C"), edge("A", "C", hard="N"), edge("D", "B", "START <= START", -7)],
        lines=(1301, 1303, 1308),
    )
    data = encode_job_edges(topo.edges, topo.order)
    assert len(data["attributes"]) == 2
    graph = strict_loads(canonical_bytes({"job_edges": data, "topo_order": topo.order}))
    assert canonical_bytes(list(iter_job_edges(graph))) == canonical_bytes(topo.edges)
    for line in (1301, 1303, 1308, 1309):
        expected = [e for e in topo.edges if e.line == line]
        assert canonical_bytes(list(iter_job_edges(graph, line))) == canonical_bytes(expected)
    graph["job_edges"]["lines"][0][1][0] = -1
    with pytest.raises(ValueError, match="INVALID_JOB_EDGE_INDEX"):
        list(iter_job_edges(graph))


def test_kahn_still_accepts_single_use_successor_streams():
    assert topological_order(("A", "B", "C"), {"C": iter(["B"]), "B": iter(["A"])}) == ["C", "B", "A"]
