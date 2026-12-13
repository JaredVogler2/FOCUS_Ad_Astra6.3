"""Derive historical ordering conflicts without changing dispatch or planning.

Physical evidence establishes whether an edge was satisfied. Classification uses
only what had been recorded by the time work started, never a later disclosure.
"""

from collections import defaultdict
from datetime import timedelta

from focus.contracts.sequence import SequenceViolation
from focus.ids import digest_id


def _active_intervals(intervals, as_of=None):
    from focus.performance.lifecycle import effective_intervals

    return effective_intervals(intervals, as_of=as_of)


def charge_reason(violation, intervals):
    if violation.trigger_source == "INTERVAL" and not any(
        i.id == violation.trigger_id for i in _active_intervals(intervals)
    ):
        return "TRIGGER_EVIDENCE_VOIDED"
    return violation.classification


def oos_for(phase, violations, intervals=(), *, start=None, end=None):
    """Has this phase a discretionary trigger in [start, end)? None means unknown."""
    active = None
    unknown = False
    for v in violations:
        if v.work != phase or start is not None and v.effective_at < start:
            continue
        if end is not None and v.effective_at >= end:
            continue
        if v.trigger_source == "INTERVAL":
            if active is None:
                active = {i.id for i in _active_intervals(intervals)}
            if v.trigger_id not in active:
                continue
        if v.is_discretionary:
            return True
        unknown |= v.is_discretionary is None
    return None if unknown else False


def _triggers(events, intervals):
    starts = []
    finishes = []
    for e in events:
        if e.origin != "SOURCE":
            continue
        if e.kind in {"STARTED", "SEQUENCE_VIOLATION"}:
            starts.append((e.effective_at, "EVENT", e.id))
        elif e.verified and e.kind in {"COMPLETED", "PROGRESS"}:
            starts.append((e.effective_at, "EVENT", e.id))
            if e.kind == "COMPLETED":
                finishes.append((e.effective_at, "EVENT", e.id))
    starts.extend((i.start, "INTERVAL", i.id) for i in intervals)
    if starts:
        yield "START", min(starts)
    for finish in sorted(finishes):
        yield "FINISH", finish


def _classified(kind, at_start, current, incomplete, evidence, completed):
    earlier = [e for e in current if e.recorded_at < at_start and e.origin == "SOURCE"]
    # An explicit directive on the source start itself is contemporaneous
    # only when recorded at that start. A backdated note cannot authorize it.
    if any(e.directive_sha and e.recorded_at <= at_start and e.origin == "SOURCE" for e in current):
        return "DIRECTED", False
    # A subsequently voided completion can have been a valid reason to proceed.
    # Reconstruct the records visible at start separately from physical truth.
    relied = True
    known = any(e.kind == "OOS_DISCRETIONARY" for e in earlier)
    for p in incomplete:
        before = [e for e in evidence[p] if e.recorded_at < at_start and e.origin == "SOURCE"]
        if completed(before, None):
            continue
        relied = False
        known |= any(
            e.kind in {"STARTED", "PROGRESS", "REOPENED", "SEQUENCE_VIOLATION"} for e in before
        )
    if known:
        verb = "STARTED" if kind == "START" else "FINISHED"
        return verb + "_WITH_KNOWN_INCOMPLETE_PREDECESSOR", True
    if relied and incomplete:
        return "RELIED_ON_RECORDED_COMPLETION", False
    return "UNCLASSIFIED", None


def derive_violations(snapshot, history, policy, as_of, *, include=None):
    """Walk only the incoming hard dependencies of observed work, including AND leaves.

    A triggered phase can have several predecessors at once. Record the full
    set and a stable identity once per trigger. The caller persists it append-only.
    """
    from focus.performance.lifecycle import effective_events, phase_lifecycle

    graph = snapshot.sections["graph"]
    phases = {p.id: p for p in snapshot.sections["phases"]}
    incoming = defaultdict(list)
    for edge in graph.edges:
        if not edge.hard or edge.type not in {"FS", "SS", "FF"}:
            continue
        pred, succ = phases.get(edge.pred), phases.get(edge.succ)
        # Material milestones have their own readiness evidence. They are not
        # predecessor phases, and must never be cast to a fictitious job.
        if pred is None or succ is None:
            continue
        if pred.line != succ.line:
            raise ValueError("CROSS_AIRCRAFT_PRECEDENCE")
        incoming[edge.succ].append(edge)
    events = defaultdict(list)
    intervals = defaultdict(list)
    job_events = defaultdict(list)
    for e in history.events:
        if e.ingested_at > as_of:
            continue
        if e.work:
            events[e.work].append(e)
        elif e.job:
            job_events[e.job].append(e)
    if job_events:
        for phase in phases.values():
            if phase.kind != "RELEASE" and phase.key.job in job_events:
                events[phase.key].extend(job_events[phase.key.job])
    for interval in _active_intervals(history.intervals, as_of):
        intervals[interval.work].append(interval)

    def completion(rows, cutoff):
        return phase_lifecycle(rows, policy, as_of=cutoff).completed_at

    def leaves(phase, kind, at):
        # Retain the earliest applicable deadline per intermediate node so
        # commingled QA paths cannot duplicate or hide a tighter constraint.
        pending = [(phase.transport_id, at, kind)]
        visited = {}
        missing = set()
        while pending:
            node, deadline, trigger = pending.pop()
            for edge in incoming.get(node, ()):
                if (edge.type == "FF") != (trigger == "FINISH"):
                    continue
                limit = deadline - timedelta(minutes=edge.lag_minutes)
                pred = phases[edge.pred]
                token = (pred.id, edge.type)
                if token in visited and visited[token] <= limit:
                    continue
                visited[token] = limit
                if pred.kind == "RELEASE":
                    pending.append((pred.id, limit, "START"))
                    continue
                past = [
                    e
                    for e in events[pred.key]
                    if e.effective_at <= limit or e.kind in ("VOIDED", "CORRECTION")
                ]
                if edge.type == "SS":
                    prior = phase_lifecycle(past, policy, as_of=as_of)
                    satisfied = prior.started_at or prior.completed_at or pred.actual_start
                    if any(r.start <= limit for r in intervals[pred.key]):
                        continue
                else:
                    satisfied = completion(past, as_of)
                    if satisfied is None and not any(
                        e.kind in {"REOPENED", "VOIDED", "CORRECTION"} for e in past
                    ):
                        satisfied = pred.actual_end
                if satisfied is None or satisfied > limit:
                    missing.add(pred.key)
        return tuple(sorted(missing, key=lambda p: p.transport_id))

    result = []
    for phase in sorted(events.keys() | intervals.keys(), key=lambda k: k.transport_id):
        if phase.transport_id not in incoming:
            continue
        active = effective_events(events[phase], as_of=as_of)
        triggers = tuple(_triggers(active, intervals[phase]))
        for kind, (effective_at, source, identity) in triggers:
            if effective_at > as_of or (include and not include(phase, effective_at)):
                continue
            missing = leaves(phase, kind, effective_at)
            if not missing:
                continue
            classification, discretionary = _classified(
                kind, triggers[0][1][0], events[phase], missing, events, completion
            )
            key = digest_id("SQV", (snapshot.scope, phase.transport_id, kind, identity))
            result.append(
                SequenceViolation(
                    key,
                    phase,
                    effective_at,
                    kind,
                    source,
                    identity,
                    discretionary,
                    classification,
                    snapshot.id,
                    as_of,
                    missing,
                )
            )
    return tuple(result)
