"""Resolve exact same-line rework links and retain the history of started work."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet

from focus.contracts.runs import ReworkLink
from focus.data.durations import rework_classes
from focus.data.graph_types import Diagnostic, EdgeType, Evidence, JobEdge
from focus.data.parts import root_chain
from focus.data.readiness import DispositionBook
from focus.data.registry import REGISTRY
from focus.data.scope import Census, StatusClass, classify_status
from focus.data.source_values import SourceValueError, canonical_value
from focus.policy import Policy, PolicyError

type Row = Mapping[str, object]
type Group = list[tuple[int, Row]]
type Predecessors = Mapping[str, AbstractSet[str]]


def _by_child(rows: Iterable[Row], dataset: str) -> dict[tuple[int, str], Group]:
    # Captures retain invalid source values as evidence. The source step already
    # reported those rows. Keep a usable key for reconciliation, but never take
    # a root, lifecycle, or defect origin from a malformed record.
    spec = REGISTRY[dataset]
    groups = defaultdict(list)
    for ordinal, row in enumerate(rows):
        try:
            line = canonical_value("int", row.get("LINE_NUMBER"), False)
            child = canonical_value(spec.types["CHILD_SOI"], row.get("CHILD_SOI"), False)
        except SourceValueError:
            continue
        try:
            for column, kind in spec.types.items():
                if column not in ("LINE_NUMBER", "CHILD_SOI"):
                    canonical_value(kind, row.get(column), spec.nullable[column], column=column)
        except SourceValueError:
            row = {}
        groups[line, child].append((ordinal, row))
    return groups


def _agreed(group, *fields):
    """Never select a winner by input order if a supposedly unique source key is repeated."""
    values = []
    conflict = False
    for field in fields:
        observed = {row.get(field) for _, row in group}
        conflict |= len(observed) > 1
        values.append(observed.pop() if len(observed) == 1 else None)
    return conflict, *values


class _Ancestry:
    """Check same-line ancestry without repeatedly walking a long production chain."""

    def __init__(self, parents):
        self.parents = parents
        self.remaining = len(parents)
        self.bounds = None

    def _intervals(self):
        # In preorder each subtree occupies one contiguous interval. A cyclic
        # chain cannot be reached from a root, so it gets no interval.
        children = defaultdict(list)
        for job, parent in self.parents.items():
            if parent is not None:
                children[parent].append(job)
        stack = [job for job in children if self.parents.get(job) is None]
        bounds = {}
        while stack:
            job = stack.pop()
            if job in bounds:
                bounds[job] = (bounds[job][0], len(bounds))
            else:
                bounds[job] = (len(bounds), None)
                stack.append(job)
                stack.extend(children.get(job, ()))
        return bounds

    def contains(self, job, ancestor, *, reject_cycles=False):
        if self.parents.get(job) is None:
            return job == ancestor
        # Ordinary one-level repairs need no index. Once visits cost a full
        # pass over the inventory, answer further tree queries in constant time.
        if self.remaining <= 0:
            if self.bounds is None:
                self.bounds = self._intervals()
            if job in self.bounds:
                start, end = self.bounds.get(ancestor, (0, 0))
                return start <= self.bounds[job][0] < end
            if reject_cycles:
                return True
            # A differing NEO parent still needs exact membership on the
            # visited prefix of a malformed chain for the conflict diagnostic.
        chain, cyclic = root_chain(job, self.parents)
        self.remaining -= len(chain)
        return (cyclic and reject_cycles) or ancestor in chain


def _root(census, child, line, neo, classification, reasons, ancestry):
    neo_conflict, parent_soi, status = _agreed(neo, "PARENT_SOI", "CHILD_STATUS")
    cls_conflict, requested, cls, origin = _agreed(
        classification, "ROOT_SOI", "REWORK_CLASS", "DEFECT_ORIGIN_TEAM"
    )
    root_soi = requested or parent_soi
    why = []
    if cls_conflict or neo_conflict:
        # Both source keys normally have a uniqueness constraint. Distinct alternative
        # roots cannot be represented by a single link. Keep every ordinal as evidence.
        candidates = {row.get("ROOT_SOI") for _, row in classification}
        if not candidates or not all(candidates):
            candidates.update(row.get("PARENT_SOI") for _, row in neo)
        candidates.discard(None)
        candidates.discard("")
        root_soi = next(iter(candidates)) if len(candidates) == 1 else None
        why.append("REWORK_LINK_CONFLICT: conflicting records for one rework child")
        for soi in sorted(candidates):
            candidate = census.job_index.get((line, soi))
            if candidate is not None:
                reasons.add(candidate, "QUARANTINED", why[-1])

    root = census.job_index.get((line, root_soi)) if root_soi else None
    if requested and neo and requested != parent_soi and not neo_conflict:
        parent = census.job_index.get((line, parent_soi))
        if parent is None or not ancestry.contains(parent, root):
            why.append(
                f"REWORK_LINK_CONFLICT: classification root {requested!r} vs rework parent {parent_soi!r}"
            )
    if root is None:
        why.append(f"REWORK_ROOT_UNRESOLVED: root {root_soi!r} not on line {line}")
    elif ancestry.contains(root, child, reject_cycles=True):
        why.append("REWORK_CYCLE: reversed or cyclic parent chain")
    if why:
        reasons.add(child, "QUARANTINED", why[-1])
        if root is not None:
            reasons.add(root, "QUARANTINED", why[-1])
        elif cls_conflict or neo_conflict:
            reasons.add(child, "QUARANTINED", why[0])
    return root, root_soi if root else None, parent_soi, status, cls, origin, why


def _injection(census: Census, child: str, root: str, hold: str) -> str:
    if child in census.verified_complete:
        return "NONE"
    if root in census.verified_complete:
        return "REWORK_REOPENED_ROOT"
    if census.status_class[root] == StatusClass.IN_PROGRESS:
        return f"REWORK_{hold}_HOLD"
    return "REWORK_INJECTED"


def _inject(census: Census, links: list[ReworkLink], hard_preds: Predecessors, diagnostics):
    # Look up only reopened roots. Do not copy the full graph or change it as we scan it.
    reopened = {link.root_job: [] for link in links if link.injection_basis == "REWORK_REOPENED_ROOT"}
    if reopened:
        for succ, preds in hard_preds.items():
            for pred in preds:
                if pred in reopened:
                    reopened[pred].append(succ)

    edges = []
    for link in links:
        rule = link.injection_basis
        if rule == "NONE":
            continue
        if rule == "REWORK_REOPENED_ROOT":
            successors = sorted(reopened[link.root_job])
            diagnostics.append(
                Diagnostic(
                    "ROOT_CLOSURE_REOPENED",
                    "JOB",
                    link.root_job,
                    link.line,
                    f"Open child {census.label(link.child_job)} must release before the root's hard successors",
                )
            )
        else:
            successors = (link.root_job,)
        for succ in successors:
            edges.append(
                JobEdge(
                    link.child_job,
                    succ,
                    link.line,
                    EdgeType.FF if rule == "REWORK_CLOSURE_HOLD" else EdgeType.FS,
                    0,
                    True,
                    rule,
                    None,
                    None,
                    None,
                    None,
                    link.evidence,
                )
            )
    return edges


def resolve_rework(
    census: Census,
    policy: Policy,
    neo_rows: Iterable[Row],
    classification_rows: Iterable[Row],
    hard_preds: Predecessors,
    reasons: DispositionBook,
    evidence: Evidence,
) -> tuple[list[JobEdge], list[ReworkLink], list[Diagnostic]]:
    """Produce one link per captured child, one release gate per open repair and target."""
    hold = policy.str("rework.started_root_hold")
    if hold not in ("CONTINUATION", "CLOSURE"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "rework.started_root_hold")
    if policy.str("rework.classification_source") != "SUPPLEMENTAL_CLASSIFICATION":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "rework.classification_source")
    allowed = rework_classes(policy)
    neo = _by_child(neo_rows, "neo_graph_rework")
    classifications = _by_child(classification_rows, "rework_classification")
    ancestry = _Ancestry(census.parent_of)
    links = []
    diagnostics = []
    for key in sorted(neo.keys() | classifications.keys()):
        line, soi = key
        child = census.job_index.get(key)
        if child is None:
            diagnostics.append(
                Diagnostic(
                    "REWORK_CHILD_NOT_IN_CENSUS",
                    "LINE",
                    soi or None,
                    line,
                    f"Rework child {soi!r} is absent from line {line}",
                )
            )
            continue
        n = neo.get(key, ())
        c = classifications.get(key, ())
        root, root_soi, parent_soi, status, cls, origin, why = _root(
            census, child, line, n, c, reasons, ancestry
        )
        basis = "NONE"
        if why:
            link_status = "UNRESOLVED" if root is None else "QUARANTINED"
        else:
            link_status = "LINKED"
            if status is not None:
                neo_done = classify_status(status, policy) == StatusClass.TERMINAL_COMPLETE
                if neo_done != (child in census.verified_complete):
                    why.append(
                        f"REWORK_STATUS_CONFLICT: NEO child status {status!r} disagrees with census {census.status_class[child]}"
                    )
                    reasons.flag_executable_only(root, why[-1])
            basis = _injection(census, child, root, hold)
        refs = tuple(evidence("neo_graph_rework", i) for i, _ in n) + tuple(
            evidence("rework_classification", i) for i, _ in c
        )
        links.append(
            ReworkLink(
                line,
                child,
                soi,
                root_soi,
                parent_soi,
                root,
                cls if cls in allowed else None,
                status,
                link_status,
                basis,
                origin,
                tuple(why),
                refs,
            )
        )
    return _inject(census, links, hard_preds, diagnostics), links, diagnostics


def in_progress_holds(
    census: Census, hard_preds: Predecessors, edge_types: Mapping[tuple[str, str], AbstractSet[str]]
) -> list[Diagnostic]:
    """Preserve the actual start. Only the incoming edge's target side determines what waits."""
    diagnostics = []
    started = sorted(
        job for job, status in census.status_class.items() if status == StatusClass.IN_PROGRESS
    )
    for job in started:
        current = census.by_id[job]
        for pred in sorted(hard_preds.get(job, ())):
            if pred in census.verified_complete:
                continue
            kinds = edge_types[pred, job]
            label = census.label(pred)
            if "FS" in kinds or "SS" in kinds:
                diagnostics.append(
                    Diagnostic(
                        "SEQUENCE_VIOLATION",
                        "JOB",
                        job,
                        current.key.line,
                        f"Started at {current.actual_start or 'an unrecorded time'} while hard predecessor {label} was incomplete",
                    )
                )
                diagnostics.append(
                    Diagnostic(
                        "IN_PROGRESS_CONTINUATION_HOLD",
                        "JOB",
                        job,
                        current.key.line,
                        f"Remaining work must respect the incoming start constraint from {label}",
                    )
                )
            if "FF" in kinds or "SF" in kinds:
                diagnostics.append(
                    Diagnostic(
                        "IN_PROGRESS_CLOSURE_HOLD",
                        "JOB",
                        job,
                        current.key.line,
                        f"Release must respect the incoming finish constraint from {label}",
                    )
                )
    return diagnostics
