"""Measure a single fresh 50-line trial and optionally inspect the validated schedule."""

import argparse
import resource
from collections import Counter, defaultdict
from contextlib import nullcontext
from itertools import pairwise
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes
from focus.simulation import position_trial
from focus.simulation.production_workload import WorkloadProfile


def inspect_candidate(snapshot, plan):
    """Reduce the final candidate only. No additional input or decisions enter the scheduler."""
    by_person = defaultdict(list)
    by_line = {str(line): Counter() for line in snapshot.census.lines}
    deferred = Counter()
    for r in plan.dispositions:
        line = snapshot.census.by_id[r["job"]].key.line
        by_line[str(line)][r["disposition"]] += 1
        if r["disposition"] == "DEFERRED":
            deferred[r["reason"].partition(":")[0]] += 1
    for a in plan.assignments:
        line = a.phase.job.line
        by_line[str(line)]["assignments"] += 1
        for role in a.crew:
            by_person[role.person].append((a.start, a.end, line))
    crossings = 0
    for events in by_person.values():
        events.sort()
        if any(left[1] > right[0] for left, right in pairwise(events)):
            raise ValueError("CREW_ASSIGNMENT_OVERLAP")
        crossings += len({event[2] for event in events}) > 1
    kinds = Counter()
    cross_position = 0
    jobs = snapshot.census.by_id
    for e in snapshot.sections["graph"].topology.edges:
        if not jobs[e.pred_job].key.line == jobs[e.succ_job].key.line == e.line:
            raise ValueError("CROSS_AIRCRAFT_EDGE")
        kinds[str(e.type)] += 1
        if e.rule == "SOURCE_PNET":
            cross_position += jobs[e.pred_job].station != jobs[e.succ_job].station
    return {
        "by_line": by_line,
        "deferred_jobs_by_primary_reason": deferred,
        "workers_assigned_to_multiple_aircraft": crossings,
        "crew_assignment_overlaps": 0,
        "relationships": kinds,
        "cross_aircraft_links": 0,
        "baseline_links_across_positions": cross_position,
    }


def measure(inspect=False):
    original_comparisons = position_trial._placements
    audit = {}

    def observe(snapshot, plan, stations, profile):
        checks = original_comparisons(snapshot, plan, stations, profile)
        before = perf_counter_ns()
        audit.update(inspect_candidate(snapshot, plan))
        audit["inspection_ms"] = (perf_counter_ns() - before) // 1_000_000
        return checks

    # The observer runs after validation and all normal assignment checks.
    observer = patch.object(position_trial, "_placements", observe) if inspect else nullcontext()
    with observer:
        start = perf_counter_ns()
        result = position_trial.run_position_trial(
            50, profile=WorkloadProfile(72, 48, open_rework_percent=100)
        )
        result["elapsed_ms"] = (perf_counter_ns() - start) // 1_000_000
        result["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    if inspect:
        result["post_validation_audit"] = audit
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true")
    print(canonical_bytes(measure(parser.parse_args().inspect)).decode())
