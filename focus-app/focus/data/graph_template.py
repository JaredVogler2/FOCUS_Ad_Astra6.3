"""Line-effective typed PNET dependencies and option bridges (C01, G07–G08)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from operator import attrgetter
from typing import NamedTuple

from focus.data.graph_types import SIDES, Diagnostic, EdgeType, Evidence, JobEdge, Side
from focus.data.readiness import DispositionBook
from focus.data.scope import Census
from focus.policy import Policy

# Only a fixture source may install an authenticated admission trial. The app,
# independent replay and other workers never resolve through this variable.
_source_trial = ContextVar("fixture_template_pair", default=None)
_direct_lookup = ContextVar("fixture_template_lookup", default=None)

_PRECEDENCE = frozenset(("FS", "SS", "FF", "SF"))
_MODES = frozenset(("REQUIRED_OVERLAP", "NO_OVERLAP", "SAME_START"))
_COMPOSE = {SIDES[k]: EdgeType(k) for k in _PRECEDENCE}


def advisory_mandatory(policy: Policy) -> bool:
    return policy.bool("edges.advisory_mandatory")


def template_rules(policy: Policy) -> tuple:
    """All effective relationship and concurrency settings bound to direct templates."""
    return (
        policy.map("edges.relationship_map"),
        policy.map("edges.hard_flag_map"),
        advisory_mandatory(policy),
        policy.raw("edges.concurrent_mode"),
        policy.raw("edges.nonconcurrent_mode"),
    )


def _effective(template, job):
    return template is None or job is None or template == job


def _lag(value):
    if value is None:
        return 0
    if type(value) is int and -(2**31) <= value < 2**31:
        return value
    return None


class Frontier(NamedTuple):
    ancestor: str
    side: Side
    lag: int
    hard: bool
    path: tuple[int, ...]


class _Arc(NamedTuple):
    ordinal: int
    pred: str
    relation: str | None
    hardness: str | None
    lag: int | None
    pred_model: str | None
    succ_model: str | None


@dataclass(slots=True, frozen=True)
class _Path:
    # One cell per added hop. Long chains must not copy each prefix on each step.
    ordinal: int
    previous: _Path | None

    def ordinals(self) -> tuple[int, ...]:
        result = []
        cell = self
        while cell is not None:
            result.append(cell.ordinal)
            cell = cell.previous
        result.reverse()
        return tuple(result)


@dataclass(slots=True)
class _Search:
    soi: str
    incoming: Sequence
    best: dict = field(default_factory=dict)
    cursor: int = 0
    cyclic: bool = False


def _retain(best, key, lag, path):
    # P11-03. Prefer the greatest signed lag, then the smallest evidence sequence.
    old = best.get(key)
    if old is None or lag > old[0] or (lag == old[0] and path.ordinals() < old[1].ordinals()):
        best[key] = lag, path


def _extend(best, reached, arc, mandatory):
    hard = mandatory or arc.hardness == "HARD"
    for (ancestor, side, prior_hard), (lag, path) in reached.items():
        _retain(best, (ancestor, side, hard and prior_hard), lag + arc.lag, _Path(arc.ordinal, path))


def _search(line, model, soi, template_in, present, memo, mandatory, invalid):
    """Walk missing tasks iteratively, stopping at each nearest carried ancestor.

    A result depending on a blocked back edge is not safe to reuse from another
    root. Only cache frontiers whose search was independent of the active stack.
    """
    if (line, soi) in memo:
        return memo[line, soi]
    stack = [_Search(soi, template_in.get(soi, ()))]
    active = {soi}
    while stack:
        current = stack[-1]
        if current.cursor == len(current.incoming):
            stack.pop()
            active.remove(current.soi)
            if not current.cyclic:
                memo[line, current.soi] = current.best
            if not stack:
                return current.best
            parent = stack[-1]
            parent.cyclic |= current.cyclic
            _extend(parent.best, current.best, parent.incoming[parent.cursor - 1], mandatory)
            continue
        arc = current.incoming[current.cursor]
        current.cursor += 1
        if not (_effective(arc.pred_model, model) and _effective(arc.succ_model, model)):
            continue
        if arc.relation not in _PRECEDENCE or arc.hardness is None or arc.lag is None:
            invalid(arc.ordinal)
            continue
        if present(arc.pred):
            key = arc.pred, SIDES[arc.relation][0], mandatory or arc.hardness == "HARD"
            _retain(current.best, key, arc.lag, _Path(arc.ordinal, None))
        elif arc.pred in active:
            current.cyclic = True
        elif (line, arc.pred) in memo:
            _extend(current.best, memo[line, arc.pred], arc, mandatory)
        else:
            active.add(arc.pred)
            stack.append(_Search(arc.pred, template_in.get(arc.pred, ())))


def bridge_frontier(line, model, soi, template_in, carried, memo, *, advisory_mandatory=False):
    """Return nearest carried jobs, summed lags, hardness and original ordinal paths.

    Incoming tuples are (ordinal, predecessor, mapped type, mapped hardness,
    signed lag, predecessor model, successor model). Reuse memo within a cut.
    """

    class Incoming:
        def get(self, key, default):
            return [_Arc(*arc) for arc in template_in.get(key, default)]

    reached = _search(
        line,
        model,
        soi,
        Incoming(),
        lambda pred: line in carried(pred),
        memo,
        advisory_mandatory,
        lambda _: None,
    )
    return [
        Frontier(a, s, lag, h, path.ordinals()) for (a, s, h), (lag, path) in sorted(reached.items())
    ]


def _index(rows, policy):
    relations = policy.map("edges.relationship_map")
    flags = policy.map("edges.hard_flag_map")
    index = defaultdict(list)
    for ordinal, row in enumerate(rows):
        raw_type = row.get("RELATIONSHIP_TYPE")
        raw_hard = row.get("IS_HARD")
        relation = relations.get(raw_type) if isinstance(raw_type, str) else None
        hardness = flags.get(raw_hard) if isinstance(raw_hard, str) else None
        index[row["SUCCESSOR_SOI"]].append(
            _Arc(
                ordinal,
                row["PREDECESSOR_SOI"],
                relation if relation in SIDES else None,
                hardness if hardness in ("HARD", "ADVISORY") else None,
                _lag(row.get("OFFSET_MINUTES")),
                row.get("PRED_MINOR_MODEL"),
                row.get("SUC_MINOR_MODEL"),
            )
        )
    return index


class _Direct(NamedTuple):
    pred: str
    relation: EdgeType
    lag: int
    hard: bool
    raw_type: str
    raw_hard: str
    ordinal: int


def _direct_template(soi, arcs, model, rows, mandatory):
    """Compile only unambiguous direct precedence for one effective successor.

    The template contains no line, transport ID or captured evidence. Duplicate
    resolution, concurrency, mixed model effects and all invalid rows stay with
    the full path. A model-specific successor mismatch is always inapplicable.
    """
    seen = set()
    direct = []
    for arc in arcs:
        if not _effective(arc.succ_model, model):
            continue
        key = arc.pred, arc.relation, arc.lag
        if (
            type(arc.pred) is not str
            or not _effective(arc.pred_model, model)
            or arc.pred == soi
            or arc.relation not in _PRECEDENCE
            or arc.lag is None
            or arc.hardness is None
            or key in seen
        ):
            return None
        seen.add(key)
        raw = rows[arc.ordinal]
        direct.append(
            _Direct(
                arc.pred,
                EdgeType(arc.relation),
                arc.lag,
                mandatory or arc.hardness == "HARD",
                raw["RELATIONSHIP_TYPE"],
                raw["IS_HARD"],
                arc.ordinal,
            )
        )
    return direct


def _instantiate_direct(target, template, jobs, ids, output, counts, singleton):
    """Resolve every endpoint anew before emitting even one edge for this line."""
    line, model = target.key.line, target.model
    predecessors = []
    for arc in template:
        try:
            pred = ids[line, arc.pred]
        except KeyError:
            return False
        if pred == target.job_id:
            return False
        job = jobs[pred]
        if job.model != model or job.row_count != 1 or job.is_rework or job.parent_soi is not None:
            return False
        predecessors.append(pred)
    for pred, (_, relation, lag, hard, raw_type, raw_hard, ordinal) in zip(
        predecessors, template, strict=True
    ):
        output.append(
            JobEdge(
                pred,
                target.job_id,
                line,
                relation,
                lag,
                hard,
                "SOURCE_PNET",
                raw_type,
                raw_hard,
                None,
                None,
                singleton(ordinal),
            )
        )
        if not hard:
            counts["advisory_edges"] += 1
    return True


def instantiate_template(
    census: Census, policy: Policy, mode: str, pnet_rows, reasons: DispositionBook, evidence: Evidence
):
    """Instantiate only carried successors. Duplicate groups are local to one successor."""
    rows = pnet_rows if isinstance(pnet_rows, Sequence) else tuple(pnet_rows)
    incoming = _index(rows, policy)
    compile_direct = _direct_lookup.get() or _direct_template
    # Only successors participate in this outer scan. Predecessors and
    # optional paths always resolve against the complete line-specific index.
    carriers = defaultdict(list)
    for key, job in census.jobs.items():
        if key.native_id in incoming:
            carriers[key.native_id].append(job)
    mandatory = advisory_mandatory(policy)
    admitted_modes = {
        "CONCURRENT": policy.raw("edges.concurrent_mode"),
        "NONCONCURRENT": policy.raw("edges.nonconcurrent_mode"),
    }
    counts = {
        "template_rows": len(rows),
        "template_absent": 0,
        "template_pred_absent": 0,
        "template_bridged": 0,
        "duplicates_merged": 0,
        "hardness_duplicates": 0,
        "advisory_edges": 0,
        "concurrency_edges": 0,
    }
    by_line, notes = defaultdict(list), []
    memo = {}
    # One pointer per source ordinal. A template row reused across lines shares
    # the *entire* immutable evidence tuple, including its EvidenceRef.
    refs = [None] * len(rows)
    ids = census.job_index
    jobs = census.by_id
    unbridgeable = set()

    def singleton(ordinal):
        if refs[ordinal] is None:
            refs[ordinal] = (evidence("pnet_dag", ordinal),)
        return refs[ordinal]

    for soi, arcs in incoming.items():
        if soi not in carriers:
            counts["template_absent"] += len(arcs)
            continue
        lines = carriers[soi]
        templates = {}
        for target in lines:
            line, succ = target.key.line, target.job_id
            output = by_line[line]
            model = census.model_by_line.get(line)
            if (
                len(lines) > 1
                and type(model) is str
                and model == target.model
                and target.row_count == 1
                and not target.is_rework
                and target.parent_soi is None
            ):
                if model not in templates:
                    templates[model] = compile_direct(soi, arcs, model, rows, mandatory)
                template = templates[model]
                if template is not None and _instantiate_direct(
                    target, template, jobs, ids, output, counts, singleton
                ):
                    continue

            direct = {}
            bridges = {}
            errors = set()

            def invalid(ordinal, line=line):
                if (line, ordinal) not in unbridgeable:
                    unbridgeable.add((line, ordinal))
                    notes.append(
                        Diagnostic(
                            "EDGE_NOT_BRIDGEABLE",
                            "LINE",
                            None,
                            line,
                            f"Cannot bridge pnet_dag row {ordinal} on line {line}",
                        )
                    )

            for arc in arcs:
                if not _effective(arc.succ_model, jobs[succ].model):
                    continue
                pred = ids.get((line, arc.pred))
                if pred is None:
                    if not (_effective(arc.pred_model, model) and _effective(arc.succ_model, model)):
                        continue
                    counts["template_pred_absent"] += 1
                    if arc.relation not in _PRECEDENCE or arc.hardness is None:
                        invalid(arc.ordinal)
                        continue
                    if arc.lag is None:
                        errors.add(f"EDGE_LAG_INVALID: {arc.pred} to {soi}")
                        continue
                    reached = _search(
                        line,
                        model,
                        arc.pred,
                        incoming,
                        lambda a, line=line: (line, a) in ids,
                        memo,
                        mandatory,
                        invalid,
                    )
                    for (ancestor, side, hard), (lag, path) in reached.items():
                        first = ids[line, ancestor]
                        if first == succ:
                            errors.add(f"CYCLE_SELF_EDGE: {soi} through {arc.pred} on line {line}")
                            continue
                        composed = _COMPOSE[side, SIDES[arc.relation][1]]
                        key = first, composed, hard and (mandatory or arc.hardness == "HARD")
                        _retain(bridges, key, lag + arc.lag, _Path(arc.ordinal, path))
                    continue
                if not _effective(arc.pred_model, jobs[pred].model):
                    continue
                if (
                    pred != succ
                    and arc.hardness is not None
                    and arc.relation is not None
                    and arc.lag is not None
                ):
                    direct.setdefault((pred, arc.relation, arc.lag), []).append(arc)
                    continue
                detail = f"{arc.pred} to {soi} on line {line}"
                if pred == succ:
                    errors.add(f"CYCLE_SELF_EDGE: {detail}")
                elif arc.hardness is None:
                    errors.add(f"EDGE_HARDNESS_UNKNOWN: {detail}")
                elif arc.relation is None:
                    if mandatory or arc.hardness == "HARD":
                        errors.add(f"EDGE_TYPE_UNSUPPORTED: {detail}")
                    else:
                        notes.append(
                            Diagnostic("EDGE_TYPE_UNSUPPORTED_ADVISORY", "JOB", succ, line, detail)
                        )
                elif arc.lag is None:
                    errors.add(f"EDGE_LAG_INVALID: {detail}")

            for (pred, relation, lag), group in direct.items():
                counts["duplicates_merged"] += len(group) - 1
                # Resolve the original flags before applying the mandatory advisory policy.
                winner = group[0]
                if len(group) > 1:
                    if any(a.hardness != winner.hardness for a in group):
                        counts["hardness_duplicates"] += 1
                        notes.append(
                            Diagnostic(
                                "EDGE_HARDNESS_DUPLICATE",
                                "JOB",
                                succ,
                                line,
                                f"{winner.pred} to {soi}, {relation} with lag {lag}",
                            )
                        )
                    winner = min(
                        group,
                        key=lambda a: (
                            a.hardness != "HARD",
                            rows[a.ordinal]["RELATIONSHIP_TYPE"],
                            rows[a.ordinal]["IS_HARD"],
                        ),
                    )
                raw = rows[winner.ordinal]
                hard = mandatory or winner.hardness == "HARD"
                concurrency = None
                if relation in admitted_modes:
                    mode_entry = admitted_modes[relation]
                    concurrency = mode_entry.value
                    if concurrency not in _MODES:
                        reason = f"CONCURRENCY_MODE_UNADMITTED: {relation}"
                    elif hard and mode.upper() == "LIVE" and mode_entry.authority == "open_decision":
                        reason = (
                            f"CONCURRENCY_SEMANTICS_UNRESOLVED: hard {raw['RELATIONSHIP_TYPE']} "
                            "meaning not admitted (OD-07)"
                        )
                    else:
                        reason = None
                    if reason:
                        reasons.add(pred, "QUARANTINED", reason)
                        errors.add(reason)
                        continue
                    counts["concurrency_edges"] += 1
                output.append(
                    JobEdge(
                        pred,
                        succ,
                        line,
                        EdgeType(relation),
                        lag,
                        hard,
                        "SOURCE_PNET",
                        raw["RELATIONSHIP_TYPE"],
                        raw["IS_HARD"],
                        concurrency,
                        None,
                        singleton(winner.ordinal)
                        if len(group) == 1
                        else tuple(singleton(a.ordinal)[0] for a in group),
                    )
                )
                if not hard:
                    counts["advisory_edges"] += 1
            for (pred, relation, hard), (lag, path) in bridges.items():
                if _lag(lag) is None:
                    errors.add(f"EDGE_LAG_INVALID: composed lag {lag} outside SQL int range")
                    continue
                ordinals = path.ordinals()
                raw = rows[path.ordinal]
                output.append(
                    JobEdge(
                        pred,
                        succ,
                        line,
                        relation,
                        lag,
                        hard,
                        "BRIDGED_PNET",
                        raw["RELATIONSHIP_TYPE"],
                        raw["IS_HARD"],
                        None,
                        len(ordinals) - 1,
                        tuple(singleton(o)[0] for o in ordinals),
                    )
                )
                counts["template_bridged"] += 1
                if not hard:
                    counts["advisory_edges"] += 1
            for reason in sorted(errors):
                reasons.add(succ, "QUARANTINED", reason)
    # Preserve stable ordering of equal keys. Sort one line at a time to
    # bound the temporary sort-key storage to one aircraft's dependencies.
    output = []
    order = attrgetter("pred_job", "succ_job", "type", "lag_minutes", "rule", "hard")
    for line in sorted(by_line):
        group = by_line.pop(line)
        group.sort(key=order)
        output.extend(group)
    notes.sort(key=lambda n: (n.line, n.entity_key or "", n.code, n.detail))
    return output, notes, counts
