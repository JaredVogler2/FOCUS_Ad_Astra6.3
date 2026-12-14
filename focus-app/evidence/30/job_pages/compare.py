"""First, last and filtered pages on an ordered stream of 375,000 job/line groups."""

import json
import resource
import sys
from datetime import date
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns, process_time_ns

from focus.codec import content_sha256
from focus.data.history_store import JobOutcome
from focus.data.performance_store import StoredJob
from focus.performance import rollup
from focus.simulation.benchmark_receipts import provenance

DAY = date(2026, 10, 26)
SIZE = 50
MATCH = "unexplained_must"
CASES = (("all", 1), ("all", 7500), (MATCH, 1), (MATCH, 375), (MATCH, 376))


def records():
    for index in range(7500):
        missed = index % 10 == 0
        tier = "MUST" if index % 20 == 0 else "PLAN"
        for line in range(1301, 1351):
            job = JobOutcome(
                f"WORK-{index:04d}",
                None,
                "missed" if missed else "done",
                Fraction(60),
                index % 71 == 0,
                line,
                causes="NO_REASON_ON_RECORD" if missed else None,
                priority_tier=tier,
            )
            yield StoredJob("synthetic", "PROD-A", "DEMO:2026-10-26:S1", DAY, None, job, None)


def check(data, outcome, page):
    groups, missed, step = (375000, 37500, 1) if outcome == "all" else (18750, 18750, 20)
    details = data["jobs"]
    totals = data["totals"]
    wanted = (
        [(f"WORK-{(page - 1) * step:04d}", ln) for ln in range(1301, 1351)]
        if page * SIZE <= groups
        else []
    )
    if [(j["soi"], j["line"]) for j in details] != wanted:
        raise ValueError("PAGE_CONTENT_MISMATCH")
    if totals != {
        "groups": groups,
        "planned_minutes": groups * 60,
        "missed": missed * 60,
        "done": (groups - missed) * 60,
        "open": 0,
        "excused": 0,
        "unplanned": 0,
        "no_plan": 0,
        "out_of_sequence": SIZE * 60 * len(range(0, 7500, 71 * step)),
    }:
        raise ValueError("PAGE_TOTALS_MISMATCH")


def run():
    if sys.platform != "linux":
        raise ValueError("LINUX_RSS_REQUIRED")
    measurements = []
    for outcome, page in CASES:
        before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        start, cpu = perf_counter_ns(), process_time_ns()
        data = rollup.job_patterns(
            records(), group="job_aircraft", limit=SIZE, outcome=outcome, job_page=page
        )
        duration, used = perf_counter_ns() - start, process_time_ns() - cpu
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        check(data, outcome, page)
        measurements.append(
            {
                "outcome": outcome,
                "page": page,
                "wall_ns": duration,
                "cpu_ns": used,
                "before_kib": before,
                "peak_kib": peak,
                "rows": 375000,
                "returned": len(data["jobs"]),
                "groups": data["totals"]["groups"],
                "totals": content_sha256(data["totals"]),
                "sha": content_sha256(data),
            }
        )
    return {
        "synthetic": True,
        "driver_sha": sha256(Path(__file__).read_bytes()).hexdigest(),
        "rollup_sha": sha256(Path(rollup.__file__).read_bytes()).hexdigest(),
        "observations": measurements,
    }


if __name__ == "__main__":
    print(json.dumps({**provenance(), **run()}, indent=2, sort_keys=True))
