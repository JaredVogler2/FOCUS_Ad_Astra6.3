"""Carry job restrictions to dependants and map job sides to concrete phase constraints."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime
from heapq import heapify, heappop, heappush
from typing import TYPE_CHECKING, Protocol

from focus.codec import canonical_bytes
from focus.contracts.runs import Edge
from focus.data.graph_types import Side, Topology
from focus.data.readiness import DispositionBook
from focus.ids import digest_id
from focus.timebase import ceil_minute

if TYPE_CHECKING:
    from focus.data.parts import PartLink


class PhaseIndex(Protocol):
    """The first remaining work and final release, or the same completed anchor for both."""

    def start_node(self, job_id: str) -> str: ...

    def finish_node(self, job_id: str) -> str: ...


class _Completion(Protocol):
    actual_complete: datetime | None


def anchor_minute(job: _Completion, cutoff_minute: int) -> int:
    """Use the source-zone-resolved completion of a verified anchor, bounded by the cut."""
    return (
        cutoff_minute
        if job.actual_complete is None
        else min(ceil_minute(job.actual_complete), cutoff_minute)
    )


def edge_floors(etype: str, lag: int, pred_start: int, pred_end: int) -> tuple[int | None, int | None]:
    """The two components are separate lower bounds on successor start and finish."""
    if etype == "FS":
        return pred_end + lag, None
    if etype == "SS":
        return pred_start + lag, None
    if etype == "FF":
        return None, pred_end + lag
    if etype == "SF":
        return None, pred_start + lag
    raise ValueError("EDGE_TYPE_UNSUPPORTED")


def edge_holds(etype: str, lag: int, pred: tuple[int, int] | None, succ: tuple[int, int]) -> bool:
    if pred is None:
        raise ValueError("PREDECESSOR_UNRESOLVED")
    start, finish = edge_floors(etype, lag, *pred)
    return (start is None or start <= succ[0]) and (finish is None or finish <= succ[1])


def concurrency_holds(mode: str, pred: tuple[int, int] | None, succ: tuple[int, int]) -> bool:
    """P11-08 preserves the source lag for audit. None of the three modes shifts its bound."""
    if pred is None:
        raise ValueError("PREDECESSOR_UNRESOLVED")
    if mode == "REQUIRED_OVERLAP":
        return pred[0] <= succ[0] < pred[1]
    if mode == "NO_OVERLAP":
        return pred[1] <= succ[0]
    if mode == "SAME_START":
        return pred[0] == succ[0]
    raise ValueError("CONCURRENCY_MODE_UNADMITTED")


def _merge(out: dict[str, Edge], edge: Edge) -> None:
    """One binding per ID. A duplicate must never erase evidence or weaken hardness."""
    existing = out.get(edge.id)
    if existing is None:
        out[edge.id] = edge
        return
    if existing == edge:
        return
    if existing.concurrency_mode != edge.concurrency_mode or existing.basis != edge.basis:
        raise ValueError("EDGE_METADATA_CONFLICT")
    if existing.hard != edge.hard:
        winner = existing if existing.hard else edge
    else:
        winner = min((existing, edge), key=canonical_bytes)
    refs = set(existing.evidence).union(edge.evidence)
    evidence = tuple(sorted(refs, key=lambda e: (e.dataset_id, e.ordinal, canonical_bytes(e))))
    out[edge.id] = replace(winner, evidence=evidence)


def materialize(
    topology: Topology, part_links: Iterable[PartLink], index: PhaseIndex, chain_edges: Iterable[Edge]
) -> tuple[Edge, ...]:
    """Expand every gate, including advisory and anchor edges, without placing any work."""
    out: dict[str, Edge] = {}
    for edge in chain_edges:
        _merge(out, edge)
    start, finish = index.start_node, index.finish_node
    for job_edge in topology.edges:
        left, right = job_edge.sides
        pred = (finish if left is Side.FINISH else start)(job_edge.pred_job)
        succ = (finish if right is Side.FINISH else start)(job_edge.succ_job)
        kind = job_edge.type.value
        rule = job_edge.rule
        basis = "REWORK" if rule.startswith("REWORK_") else "TEMPLATE"
        key = digest_id("EDG", (pred, succ, kind, job_edge.lag_minutes, rule))
        edge = Edge(
            key,
            pred,
            succ,
            kind,
            job_edge.lag_minutes,
            job_edge.hard,
            basis,
            rule,
            job_edge.raw_type,
            job_edge.raw_hard,
            job_edge.concurrency_mode,
            job_edge.bridged_task_count,
            job_edge.evidence,
        )
        _merge(out, edge)
    for part in part_links:
        succ = start(part.job_id)
        key = digest_id("EDG", (part.milestone_id, succ, "FS", 0, "PART_RELEASE"))
        edge = Edge(
            key,
            part.milestone_id,
            succ,
            "FS",
            0,
            True,
            "PART",
            "PART_RELEASE",
            None,
            None,
            None,
            None,
            part.evidence,
        )
        _merge(out, edge)
    return tuple(sorted(out.values(), key=lambda e: e.id))


def _state(book: DispositionBook, job: str) -> tuple[bool, bool, bool]:
    return book.unschedulable(job), book.executable_only_any(job), book.conditional_any(job)


def propagate(
    topology: Topology,
    reasons: DispositionBook,
    anchors: frozenset[str],
    labels: Callable[[str], str],
) -> DispositionBook:
    """Apply R11.21 in ordered passes with a sparse worklist.

    Only changes to a job's three flags can affect its dependants. A partner may occur
    later in the order, so earlier targets of a new flag are queued for the next pass.
    No recursive walks or repeated scans of the entire fleet are needed.
    """
    order = topology.order
    affected = {job for job in order if job not in anchors and any(_state(reasons, job))}
    if not affected:
        return reasons
    successors = defaultdict(list)
    pending = {}
    for rank, job in enumerate(order):
        if job in anchors:
            continue
        preds = topology.hard_preds.get(job, frozenset()) | topology.partners.get(job, frozenset())
        for pred in preds:
            if pred in anchors:
                continue
            successors[pred].append(rank)
            if pred in affected:
                pending.setdefault((0, rank), set()).add(pred)
    todo = list(pending)
    heapify(todo)
    while todo:
        step, rank = heappop(todo)
        job = order[rank]
        before = _state(reasons, job)
        for pred in sorted(pending.pop((step, rank)), key=labels):
            blocked, limited, conditional = _state(reasons, pred)
            label = labels(pred)
            if blocked:
                reasons.add(job, "BLOCKED", f"PREDECESSOR_NOT_SCHEDULABLE: {label}")
            elif limited:
                reasons.flag_executable_only(job, f"PREDECESSOR_NOT_EXECUTABLE: {label}")
            if conditional:
                reasons.flag_conditional(
                    job, f"PREDECESSOR_CONDITIONAL: predecessor {label} is conditional"
                )
        if before == _state(reasons, job):
            continue
        for target in successors.get(job, ()):
            key = (step + (target <= rank), target)
            if key not in pending:
                pending[key] = {job}
                heappush(todo, key)
            else:
                pending[key].add(job)
    return reasons
