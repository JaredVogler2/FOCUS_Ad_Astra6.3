"""Precedence, rework and part dependencies for every line in the admitted inventory."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from heapq import heapify, heappop, heappush, merge
from types import MappingProxyType

from focus.contracts.runs import Phase, ReworkLink, RoleDemand
from focus.data.graph_rework import in_progress_holds, resolve_rework
from focus.data.graph_rules import (
    PhaseIndex,
    anchor_minute,
    concurrency_holds,
    edge_floors,
    edge_holds,
    materialize,
    propagate,
)
from focus.data.graph_template import Frontier, bridge_frontier, instantiate_template
from focus.data.graph_types import SIDES, Diagnostic, EdgeType, JobEdge, Side, Topology
from focus.data.parts import attach_part_releases
from focus.data.phase_checks import check_phase_model
from focus.data.phases import JobPhaseIndex, chain_edges, expand_phases
from focus.policy import Policy, PolicyError

__all__ = [
    "SIDES",
    "Diagnostic",
    "EdgeType",
    "Frontier",
    "JobEdge",
    "JobPhaseIndex",
    "Phase",
    "PhaseIndex",
    "ReworkLink",
    "RoleDemand",
    "Side",
    "Topology",
    "anchor_minute",
    "attach_part_releases",
    "bridge_frontier",
    "build_topology",
    "chain_edges",
    "check_phase_model",
    "concurrency_holds",
    "edge_floors",
    "edge_holds",
    "expand_phases",
    "in_progress_holds",
    "instantiate_template",
    "materialize",
    "propagate",
    "resolve_rework",
    "segment_limit",
    "tarjan_scc",
    "topological_order",
    "unresolved_predecessors",
]


def segment_limit(policy: Policy) -> int:
    """Upper bound on an uninterrupted production segment, applied by phase expansion."""
    minutes = policy.int("duration.max_segment_minutes")
    if minutes <= 0 or policy.str("shift.continuation_across_shifts") != "SEGMENTED_PHASES":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift.continuation_across_shifts")
    return minutes


def tarjan_scc(nodes: Iterable[str], adj: Mapping[str, Iterable[str]]) -> list[list[str]]:
    """Find strongly connected components without a Python call per dependency."""
    known = set(nodes)
    low = {}
    index = {}
    stack = []
    active = set()
    components = []
    for root in sorted(known):
        if root in index:
            continue
        low[root] = index[root] = len(index)
        stack.append(root)
        active.add(root)
        path = [(root, iter(sorted(adj.get(root, ()))))]
        while path:
            node, neighbors = path[-1]
            for other in neighbors:
                if other not in known:
                    raise ValueError("UNKNOWN_ENDPOINT")
                if other not in index:
                    low[other] = index[other] = len(index)
                    stack.append(other)
                    active.add(other)
                    path.append((other, iter(sorted(adj.get(other, ())))))
                    break
                if other in active:
                    low[node] = min(low[node], index[other])
            else:
                path.pop()
                if path:
                    parent = path[-1][0]
                    low[parent] = min(low[parent], low[node])
                if low[node] == index[node]:
                    component = []
                    while True:
                        member = stack.pop()
                        active.remove(member)
                        component.append(member)
                        if member == node:
                            break
                    components.append(sorted(component))
    return sorted(components)


def topological_order(nodes: Iterable[str], adj: Mapping[str, Iterable[str]]) -> list[str]:
    """Stable Kahn order on successor adjacency. Cyclic and stranded jobs stay visible."""
    return _kahn(nodes, adj)[0]


def _kahn(nodes, adj):
    incoming = dict.fromkeys(nodes, 0)
    iterables = adj
    for pred, targets in adj.items():
        if pred not in incoming:
            raise ValueError("UNKNOWN_ENDPOINT")
        # A caller may supply single-use iterators. Kahn needs a second traversal.
        if iter(targets) is targets:
            if iterables is adj:
                iterables = dict(adj)
            targets = tuple(targets)
            iterables[pred] = targets
        for succ in targets:
            if succ not in incoming:
                raise ValueError("UNKNOWN_ENDPOINT")
            incoming[succ] += 1
    ready = [job for job, n in incoming.items() if not n]
    heapify(ready)
    order = []
    while ready:
        job = heappop(ready)
        order.append(job)
        for succ in iterables.get(job, ()):
            incoming[succ] -= 1
            if incoming[succ] == 0:
                heappush(ready, succ)
    tail = sorted(job for job, n in incoming.items() if n) if len(order) != len(incoming) else []
    order.extend(tail)
    return order, tail


def unresolved_predecessors(topology: Topology, job: str, placed, anchors) -> tuple[str, ...]:
    """Only a placement or verified completion can meet a required dependency."""
    return tuple(
        sorted(
            p
            for p in topology.hard_preds.get(job, frozenset()) | topology.partners.get(job, frozenset())
            if p not in placed and p not in anchors
        )
    )


def _frozen(sets):
    for job, values in sets.items():
        sets[job] = frozenset(values)
    return MappingProxyType(dict(sets))


def _edge_key(edge):
    return edge.line, edge.pred_job, edge.succ_job, edge.type, edge.lag_minutes, edge.rule


def _diagnostic_key(note):
    return note.scope, note.line is None, note.line or 0, note.entity_key or "", note.code, note.detail


# Most pairs have a single type. Share those six immutable sets across the fleet.
_SINGLE_TYPES = {kind: frozenset((kind,)) for kind in EdgeType}


def _indices(edges, predecessors, partners, types):
    for edge in edges:
        if not edge.hard:
            continue
        pred, succ = edge.pred_job, edge.succ_job
        if edge.type in (EdgeType.CONCURRENT, EdgeType.NONCONCURRENT):
            partners[succ].add(pred)
        else:
            predecessors[succ].add(pred)
        pair = pred, succ
        value = types.get(pair)
        if value is None:
            types[pair] = _SINGLE_TYPES[edge.type]
        elif edge.type not in value:
            types[pair] = value | _SINGLE_TYPES[edge.type]


def _order_and_cycles(census, preds, reasons):
    anchors = census.verified_complete
    succs = defaultdict(set)
    for succ, parents in preds.items():
        if succ not in anchors:
            for pred in parents:
                succs[pred].add(succ)
    ordered, tail = _kahn(census.by_id, succs)
    order = tuple(ordered)
    if not tail:
        return order, ()
    # The unprocessed Kahn tail contains every cycle and its stranded successors.
    # No outgoing edge from this tail reaches a previously processed job.
    cycles = []
    for members in tarjan_scc(tail, succs):
        if len(members) == 1 and members[0] not in succs.get(members[0], ()):
            continue
        cycles.append(tuple(members))
        # Full component membership is recorded once. Keep the per-job diagnostic
        # bounded even for an accidental cycle through thousands of shop orders.
        labels = ", ".join(sorted(census.label(j) for j in members[:4]))
        if len(members) > 4:
            labels += f" and {len(members) - 4} more"
        reason = f"CYCLE: hard precedence cycle among {labels} (no edge deleted)"
        for job in members:
            reasons.add(job, "QUARANTINED", reason)
    return order, tuple(cycles)


def build_topology(
    census,
    policy,
    mode,
    pnet_rows,
    neo_rows,
    classification_rows,
    reasons,
    dataset_ids,
    run_id,
    *,
    evidence=None,
):
    """Resolve typed job dependencies, retaining every advisory and rejected-cycle edge."""

    if evidence is None:
        from focus.data.graph_admission import captured_evidence

        evidence = captured_evidence(dataset_ids, run_id)
    template, notes, counts = instantiate_template(census, policy, mode, pnet_rows, reasons, evidence)
    preds, partners, types = defaultdict(set), defaultdict(set), {}
    _indices(template, preds, partners, types)
    injected, links, rework_notes = resolve_rework(
        census, policy, neo_rows, classification_rows, preds, reasons, evidence
    )
    _indices(injected, preds, partners, types)
    order, cycles = _order_and_cycles(census, preds, reasons)
    diagnostics = [*notes, *rework_notes, *in_progress_holds(census, preds, types)]
    counts = {**counts, "rework_edges": len(injected), "cycles": len(cycles)}
    edges = (
        tuple(merge(template, sorted(injected, key=_edge_key), key=_edge_key))
        if injected
        else tuple(template)
    )
    return Topology(
        edges,
        tuple(sorted(links, key=lambda link: (link.line, link.child_job))),
        _frozen(preds),
        _frozen(partners),
        MappingProxyType(types),
        cycles,
        order,
        tuple(sorted(diagnostics, key=_diagnostic_key)),
        MappingProxyType(counts),
    )
