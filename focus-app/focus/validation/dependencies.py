"""Independent event times, inherited part floors, and census reconciliation."""

from collections import defaultdict
from dataclasses import dataclass

from focus.timebase import ceil_minute, next_local_midnight, to_minute


@dataclass(frozen=True, slots=True)
class _Parts:
    floor: int | None = None
    labels: frozenset[str] = frozenset()
    blocked: frozenset[str] = frozenset()

    def include(self, other):
        if other is None or self == other:
            return self
        if self is _EMPTY:
            return other
        floor = other.floor
        if floor is None or self.floor is not None and self.floor > floor:
            floor = self.floor
        return _Parts(floor, self.labels | other.labels, self.blocked | other.blocked)


_EMPTY = _Parts()


def _shortage(row, executable, timezone):
    """Use receipt and ETA evidence, independent of the material release projection."""
    if row.received_at is not None and row.reopened_at is None:
        return _Parts(ceil_minute(row.received_at))
    forecast = row.eta_at
    if not forecast and row.ecd and "SOURCE_ROW_INVALID" not in row.reasons:
        forecast = next_local_midnight(row.ecd, timezone)
    errors = set()
    if executable:
        errors.add("PART_NOT_RECEIVED")
        if row.reopened_at and forecast:
            errors.add("PART_RELEASE_BLOCKED")
    if not forecast:
        errors.add("PART_SHORTAGE_BLOCKED")
        if not executable:
            errors.add("PART_RELEASE_BLOCKED")
    if errors:
        return _Parts(blocked=frozenset(errors))
    if row.reopened_at:
        forecast = max(forecast, row.reopened_at)
    label = "REOPENED" if row.reopened_at else "TIMED_ETA" if row.eta_at else "DATE_ONLY_ECD_FLOOR"
    return _Parts(ceil_minute(forecast), frozenset({label}))


def _parts(inp, run):
    executable = inp.purpose == "EXECUTABLE"
    inherited, own, unresolved = {}, {}, {}
    sections = inp.snapshot.sections
    for row in sections["parts"].shortages:
        run.counts["V9"] += 1
        if row.used_on_job is None:
            unresolved[row.line] = (
                _Parts(blocked=frozenset({"PART_SHORTAGE_BLOCKED"}))
                if executable
                else _Parts(labels=frozenset({"MATERIAL_SCOPE_UNRESOLVED"}))
            )
            continue
        state = _shortage(row, executable, sections["calendars"].timezone)
        for job in row.scope_keys:
            own[job] = own.get(job, _EMPTY).include(state)
        if row.release_id not in inp.releases:
            run.report("V9", "PART_RELEASE_MISSING", "JOB", row.used_on_job)
            continue
        inherited[row.release_id] = state
        if state.floor is not None:
            run.times[row.release_id] = state.floor, state.floor
            run.require_labels(row.release_id, state.labels)
    for key, release in inp.releases.items():
        if key not in inherited:
            run.report("V9", "PART_EVIDENCE_MISSING", "AIRCRAFT", str(release.line), key)
            run.counts["V9"] += 1
    return inherited, own, unresolved


def _release_bounds(inp, p):
    snap = inp.snapshot
    earliest = snap.job_facts[p.job].earliest
    minute = inp.cutoff
    if earliest:
        minute = max(minute, ceil_minute(earliest))
    cs = snap.sections["cs_facts"].cs_facts.get((p.line, snap.census.by_id[p.job].station or ""))
    if cs and cs.earliest_at:
        minute = max(minute, ceil_minute(cs.earliest_at))
    return minute, to_minute(cs.hard_latest_at) if cs and cs.hard_latest_at else None


def _manifest(inp, run, p, edges, parts):
    group = run.groups.get(p.id, ())
    if not group:
        return
    ids = tuple(sorted({e.pred for e in edges if e.type not in ("CONCURRENT", "NONCONCURRENT")}))
    labels = tuple(sorted(run.conditional.get(p.id, ())))
    for a in group:
        if a.release_ids != ids:
            run.report("V2", "RELEASE_IDS_MISMATCH", "ASSIGNMENT", a.id)
        if a.conditional_reasons != labels:
            run.report("E_INVENTORY", "CONDITIONAL_MISLABELLED", "ASSIGNMENT", a.id)
        if parts.labels and not parts.labels.issubset(a.conditional_reasons):
            run.report("V9", "PART_CONDITIONAL_UNLABELLED", "ASSIGNMENT", a.id)
    if parts is not _EMPTY:
        run.counts["V9"] += 1
        for code in parts.blocked:
            run.report("V9", code, "PHASE", p.id)
        if parts.floor is not None and run.times[p.id][0] < parts.floor:
            code = "BEFORE_PART_RELEASE" if inp.purpose == "EXECUTABLE" else "BEFORE_PART_FLOOR"
            run.report("V9", code, "PHASE", p.id)


def _concurrency(run, edge):
    interval = run.times.get(edge.succ)
    if interval is None:
        return
    partner = run.times.get(edge.pred)
    if partner is None:
        run.report("V2", "PREDECESSOR_UNRESOLVED", "EDGE", edge.id)
        return
    left, right = partner
    mode = edge.concurrency_mode
    valid = (
        (mode == "REQUIRED_OVERLAP" and left <= interval[0] < right)
        or (mode == "NO_OVERLAP" and right <= interval[0])
        or (mode == "SAME_START" and left == interval[0])
    )
    if not valid:
        run.report("V2", "CONCURRENCY_VIOLATION", "EDGE", edge.id)


def check_graph(inp, plan, run):
    """One topological traversal. Combine ancestor summaries instead of copying paths."""
    inherited, own, unresolved = _parts(inp, run)
    snap = inp.snapshot
    admissions = snap.dispositions
    if len(inp.order) != len(inp.phases):
        run.report("V2", "PRECEDENCE_CYCLE", "PLAN", plan.id)
    concurrent = []
    for succ, edges in inp.incoming.items():
        run.counts["V2"] += len(edges)
        for edge in edges:
            if succ not in inp.phases or (
                edge.pred not in inp.phases and edge.pred not in inp.releases
            ):
                run.report("V2", "UNKNOWN_ENDPOINT", "EDGE", edge.id)
    for key in inp.order:
        p = inp.phases[key]
        if p.status == "COMPLETE":
            actual = snap.job_facts[p.job].actual_complete
            anchor = min(inp.cutoff, ceil_minute(actual)) if actual else inp.cutoff
            run.times[key] = anchor, anchor
            continue
        parts = own.get(p.job, _EMPTY).include(unresolved.get(p.line))
        incoming = inp.incoming.get(key, ())
        scheduled = key in run.groups
        release = p.kind == "RELEASE"
        possible = admissions[p.job] == "ADMITTED" and not (
            inp.purpose == "EXECUTABLE" and admissions.reasons(p.job, "executable_only")
        )
        if scheduled and not possible:
            run.report("E_INVENTORY", "SCHEDULED_NOT_ADMITTED", "PHASE", key)
        if inp.purpose != "EXECUTABLE":
            notes = admissions.reasons(p.job, "conditional") or admissions.reasons(
                p.job, "executable_only"
            )
            run.require_labels(key, tuple(reason.partition(":")[0] for reason in notes))
        floor, latest = _release_bounds(inp, p) if release else (inp.cutoff, None)
        for e in incoming:
            parts = parts.include(inherited.get(e.pred))
            run.require_labels(key, run.conditional.get(e.pred))
            if e.type in ("CONCURRENT", "NONCONCURRENT"):
                concurrent.append(e)
                possible &= e.pred in run.times
                if release and possible:
                    partner_start, partner_end = run.times[e.pred]
                    if e.concurrency_mode == "NO_OVERLAP":
                        floor = max(floor, partner_end)
                    elif e.concurrency_mode in ("REQUIRED_OVERLAP", "SAME_START"):
                        floor = max(floor, partner_start)
                        upper = (
                            partner_end - 1
                            if e.concurrency_mode == "REQUIRED_OVERLAP"
                            else partner_start
                        )
                        latest = upper if latest is None else min(latest, upper)
                    else:
                        possible = False
                continue
            pred = run.times.get(e.pred)
            if pred is None:
                possible = False
                if scheduled:
                    run.report("V2", "PREDECESSOR_UNRESOLVED", "EDGE", e.id)
                continue
            bound = pred[e.type[0] == "F"] + e.lag_minutes
            floor = max(floor, bound)
            if scheduled and run.times[key][e.type[1] == "F"] < bound:
                run.report("V2", "PRECEDENCE_VIOLATION", "EDGE", e.id)
        if parts is not _EMPTY:
            inherited[key] = parts
            if parts.floor is not None:
                run.part_floors[key] = parts.floor
            run.require_labels(key, parts.labels)
        if (
            release
            and possible
            and incoming
            and not parts.blocked
            and (latest is None or floor <= latest)
        ):
            run.times[key] = floor, floor
        _manifest(inp, run, p, incoming, parts)
    for e in concurrent:
        _concurrency(run, e)


def check_inventory(inp, plan, run):
    jobs = inp.snapshot.census.by_id
    rows = defaultdict(list)
    for item in plan.dispositions:
        rows[item["job"]].append(item)
    run.counts["E_INVENTORY"] += len(jobs)
    for job in rows.keys() - jobs.keys():
        run.report("E_INVENTORY", "INVENTORY_UNKNOWN_JOB", "JOB", str(job))
    for job in jobs:
        if not rows.get(job):
            run.report("E_INVENTORY", "INVENTORY_MISSING", "JOB", job)
            continue
        if len(rows[job]) != 1:
            run.report("E_INVENTORY", "INVENTORY_DUPLICATE", "JOB", job)
        item = rows[job][0]
        status = item.get("disposition")
        admission = inp.snapshot.dispositions[job]
        phases = inp.by_job.get(job, ())
        release = next((p.id for p in phases if p.kind == "RELEASE"), None)
        stamp = run.times.get(release)
        timed = stamp[1] if stamp is not None else None
        if admission != "ADMITTED":
            if status != admission:
                run.report("E_INVENTORY", "DISPOSITION_CONFLICT", "JOB", job)
        else:
            limited = inp.purpose == "EXECUTABLE" and inp.snapshot.dispositions.reasons(
                job, "executable_only"
            )
            allowed = ("BLOCKED",) if limited else ("SCHEDULED", "CONDITIONAL", "DEFERRED")
            if status not in allowed:
                run.report("E_INVENTORY", "DISPOSITION_CONFLICT", "JOB", job)
        if status in ("SCHEDULED", "CONDITIONAL"):
            if admission != "ADMITTED":
                run.report("E_INVENTORY", "SCHEDULED_NOT_ADMITTED", "JOB", job)
            if not phases or any(p.id not in run.times for p in phases if p.kind != "RELEASE"):
                run.report("E_INVENTORY", "SCHEDULED_INCOMPLETE", "JOB", job)
            if timed is None or item.get("release_minute") != timed:
                run.report("E_INVENTORY", "SCHEDULED_UNRELEASED", "JOB", job)
            if any(p.id in run.conditional for p in phases) != (status == "CONDITIONAL"):
                run.report("E_INVENTORY", "CONDITIONAL_LABEL_MISMATCH", "JOB", job)
        elif status == "VERIFIED_COMPLETE":
            if item.get("release_minute") != timed:
                run.report("E_INVENTORY", "DISPOSITION_CONFLICT", "JOB", job)
        elif item.get("release_minute") is not None or timed is not None:
            run.report("E_INVENTORY", "DISPOSITION_CONFLICT", "JOB", job)
        if status in ("DEFERRED", "BLOCKED") and not item.get("reason"):
            run.report("E_INVENTORY", "DEFERRED_WITHOUT_REASON", "JOB", job)
        if status in ("CONDITIONAL", "QUARANTINED", "EXCLUDED") and not item.get("reason"):
            run.report("E_INVENTORY", "DISPOSITION_REASON_MISSING", "JOB", job)
        deferred = item.get("deferred", ())
        missing = {p.id for p in phases if p.id not in run.times}
        if len(missing) != len(deferred) or missing != {phase for phase, _ in deferred}:
            run.report("E_INVENTORY", "DEFERRED_INVENTORY_MISMATCH", "JOB", job)
        for phase, reason in deferred:
            if not reason:
                run.report("E_INVENTORY", "DEFERRED_WITHOUT_REASON", "PHASE", phase)
            if phase not in inp.phases or inp.phases[phase].job != job or phase in run.times:
                run.report("E_INVENTORY", "DISPOSITION_CONFLICT", "JOB", job)
