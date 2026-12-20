"""Audit every deferred forecast phase against its reason and defended assignment."""

from collections import Counter
from types import SimpleNamespace

from focus.codec import content_sha256
from focus.data.plan_reads import PlanReads
from focus.engine.projections import _field
from tools.benchmark_cycle import _require

ROOT = "FLOOR_AFTER_COMMITTED_START"
BLOCKED = "PREDECESSOR_UNPLACED"


def check(ok):
    _require(ok, "UNEXPLAINED_FORECAST_HOLD")


def chains(dispositions, results):
    """Walk parent pointers once. A cycle, unproved cause or unrelated deferral fails closed."""
    protected = {
        (r.job, r.phase)
        for r in results
        if r.outcome == "UNSAFE" and r.reason == ROOT and r.new_assignment_id is None
    }
    roots, parents = set(), {}
    counts = Counter()
    for job in dispositions:
        phases = job["deferred"]
        if job["disposition"] != "DEFERRED":
            check(not phases)
            continue
        check(phases and job["reason"] == phases[0][1] and job["release_minute"] is None)
        counts[job["reason"].partition(":")[0]] += 1
        for phase, detail in phases:
            check(phase not in roots and phase not in parents)
            if detail == ROOT:
                check((job["job"], phase) in protected)
                roots.add(phase)
            else:
                parent = detail.removeprefix(BLOCKED + ": ").removesuffix(" (" + ROOT + ")")
                check(parent and detail == f"{BLOCKED}: {parent} ({ROOT})")
                parents[phase] = parent
    resolved = roots.copy()
    for start in parents:
        phase = start
        path = set()
        while phase not in resolved:
            check(phase in parents and phase not in path)
            path.add(phase)
            phase = parents[phase]
        resolved.update(path)
    return {
        "jobs": dict(counts),
        "roots": len(roots),
        "links": len(parents),
        "chains_sha": content_sha256((sorted(roots), sorted(parents.items())), stream=True),
    }


def coverage(plan, by_job):
    """Recompute first-unplaced evidence from the verified, published census."""
    first = {}
    check(len(by_job) == len(plan.dispositions))
    for row in plan.dispositions:
        job = row["job"]
        check(job in by_job)
        line = by_job.pop(job)
        if row["disposition"] == "DEFERRED" and (line not in first or job < first[line][0]):
            first[line] = (job, row["reason"])
    check(not by_job and first.keys() <= {r["line"] for r in plan.aircraft_outcomes})
    for row in plan.aircraft_outcomes:
        line = row["line"]
        completion = row["completion"]
        check(
            _field(completion, "line") == line
            and _field(completion, "first_unplaced") == first.get(line)
        )
        check(
            (_field(completion, "state") == "UNKNOWN") == (line in first)
            and (_field(completion, "finish_minute") is None) == (line in first)
        )
    return {"unknown": sorted(first), "first_sha": content_sha256(sorted(first.items()))}


def audit(store, scope, plan_id, plan):
    binding = SimpleNamespace(plan_id=plan_id, snapshot_id=plan.snapshot_id)
    with PlanReads(store, scope, binding, None) as rows:
        jobs = {r["JobId"]: r["LineNumber"] for r in rows._iter("SnapshotJob", "JobId LineNumber")}
    return coverage(plan, jobs) | chains(plan.dispositions, plan.commitment_results)
