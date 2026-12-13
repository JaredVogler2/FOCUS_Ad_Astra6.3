"""Isolated synthetic comparison of two publication tier indexes on Linux.

Both read the same work and release graph. Neither index constructs a schedule.
"""

from __future__ import annotations

import gc
import json
import platform
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from multiprocessing import get_context
from resource import RUSAGE_SELF, getrusage
from time import perf_counter_ns, process_time_ns
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.codec import content_sha256
from focus.config import load_settings
from focus.ids import JobKey, PhaseKey
from focus.policy import load_policy_set
from focus.publication.serializer import obligation_dates
from focus.timebase import from_minute, to_minute
from focus.valuation import priority

LINES = 50
BASELINE = 4_500
REWORK = 3_000
DAYS = 16
# Line cohorts span the slip and the horizon thresholds. Each successor
# has four predecessors after its cohort's initial unconstrained work.
DISTANCES = (9, 160, 500)


@dataclass(slots=True)
class Phase:
    id: str
    kind: str
    standard_person_minutes: int
    status: str = "OPEN"


@dataclass(slots=True)
class Edge:
    pred: str
    succ: str
    type: str = "FS"
    lag_minutes: int = 0
    hard: bool = True


@dataclass(slots=True)
class Placement:
    phase: PhaseKey
    pool: object
    start: datetime
    end: datetime
    segment: int = 1


def synthetic():
    policy = load_policy_set(load_settings({})).planning
    zone = ZoneInfo(site_timezone(policy))
    start = datetime(2026, 10, 5, tzinfo=zone)
    pools = [SimpleNamespace(shift_date=start.date() + timedelta(days=i)) for i in range(DAYS)]
    first = to_minute(start)
    instants = [from_minute(first + i) for i in range(DAYS * 1440 + 20)]
    phases, edges, placements = [], [], []
    total = BASELINE + REWORK
    for line in range(1, LINES + 1):
        distance = DISTANCES[(line - 1) % len(DISTANCES)]
        releases = []
        for i in range(total):
            native = f"B-{i}" if i < BASELINE else f"R-{line}-{i}"
            job = JobKey("DEMO", "787", line, native, None, None, None, None)
            key = PhaseKey(job, "WORK", 1)
            work = Phase(key.id, "WORK", 20)
            release = Phase(PhaseKey(job, "RELEASE", 0).id, "RELEASE", 0)
            phases.extend((work, release))
            edges.append(Edge(work.id, release.id))
            for offset in range(distance, distance + 4):
                if i >= offset:
                    edges.append(Edge(releases[i - offset], work.id))
            releases.append(release.id)
            minute = i * DAYS * 1440 // total
            placements.append(
                Placement(key, pools[minute // 1440], instants[minute], instants[minute + 20])
            )
    snap = SimpleNamespace(
        policy=policy,
        cutoff=start,
        sections={"phases": phases, "graph": SimpleNamespace(edges=edges)},
    )
    plan = SimpleNamespace(assignments=placements, purpose="EXECUTABLE", commitment_results=())
    return plan, snap


def all_windows(plan, snap):
    """Pre-optimization reference for these inputs only. Share the graph and classifier."""
    days = frozenset(obligation_dates(snap))
    phases = {p.id: p for p in snap.sections["phases"]}
    placements = defaultdict(list)
    covered = defaultdict(list)
    for a in plan.assignments:
        ident = a.phase.id
        start, finish = to_minute(a.start), to_minute(a.end)
        placements[ident].append((start, finish))
        if a.pool.shift_date in days:
            covered[ident].append((a.segment, start, finish))
    outgoing = defaultdict(list)
    for edge in snap.sections["graph"].edges:
        if (
            edge.hard
            and edge.type in ("FS", "SS", "FF", "SF")
            and (edge.pred in covered or phases[edge.pred].kind == "RELEASE")
        ):
            outgoing[edge.pred].append(edge)
    result = {}
    for ident, segments in covered.items():
        successors = tuple(priority._next_work(ident, phases, outgoing))
        for segment, start, finish in segments:
            key = ident, segment if len(placements[ident]) > 1 else None
            result[key] = priority._classify(start, finish, successors, placements)
    return result


def trial(func, plan, snap, stream):
    initial = getrusage(RUSAGE_SELF).ru_maxrss
    begin = perf_counter_ns()
    cpu_begin = process_time_ns()
    tiers = func(plan, snap)
    cpu_end = process_time_ns()
    end = perf_counter_ns()
    peak = getrusage(RUSAGE_SELF).ru_maxrss
    stream.send(
        {
            "index": func.__name__,
            "elapsed_us": (end - begin) // 1000,
            "cpu_us": (cpu_end - cpu_begin) // 1000,
            "initial_peak_rss_kib": initial,
            "peak_rss_kib": peak,
            "incremental_peak_rss_kib": peak - initial,
            "counts": dict(Counter(t.tier for t in tiers.values())),
            "tier_sha256": content_sha256(tuple(sorted(tiers.items()))),
        }
    )


def main():
    if platform.system() != "Linux":
        raise RuntimeError("The RSS units and fork isolation in this trial require Linux")
    plan, snap = synthetic()
    days = obligation_dates(snap)
    if len(days) != 1 or plan.commitment_results:
        raise ValueError("This experiment requires one obligation day without incumbent work")
    report = {
        "scope": "Synthetic tier indexing only, no schedule or publication",
        "python": platform.python_version(),
        "policy_id": snap.policy.policy_id,
        "tier_rule": priority.TIER_RULE_VERSION,
        "lookahead_minutes": priority.TIER_HORIZON_MIN,
        "lines": LINES,
        "baseline_per_line": BASELINE,
        "rework_per_line": REWORK,
        "days": DAYS,
        "placements": len(plan.assignments),
        "phases": len(snap.sections["phases"]),
        "hard_edges": len(snap.sections["graph"].edges),
        "obligation_day": days[0].isoformat(),
        "trials": [],
    }
    context = get_context("fork")
    gc.collect()
    gc.freeze()
    for func in (all_windows, priority.unit_tiers, priority.unit_tiers, all_windows):
        receive, send = context.Pipe(duplex=False)
        process = context.Process(target=trial, args=(func, plan, snap, send))
        process.start()
        send.close()
        process.join()
        if process.exitcode:
            raise RuntimeError(f"{func.__name__} child failed with exit code {process.exitcode}")
        report["trials"].append(receive.recv())
        receive.close()
        process.close()
    rows = report["trials"]
    if len({row["tier_sha256"] for row in rows}) != 1:
        raise AssertionError("Tiers differ between trials")
    if set(rows[0]["counts"]) != {"MUST", "PLAN", "FILL"}:
        raise AssertionError("Expected all tiers in the synthetic trial")
    report["same_tiers"] = True
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
