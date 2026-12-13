"""Measure row rehashing only for synthetic, pre-ordered, lazy display rows."""

import gc
import json
import platform
import subprocess
import sys
import tracemalloc
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from time import perf_counter_ns, process_time_ns

from focus.codec import content_sha256
from focus.data.plan_store import _rows, _without_nulls
from focus.data.publication_projections import _digest

JOBS = 7500
PLAN = "PLN-" + "1" * 64


def inventory(aircraft, jobs):
    for index in range(aircraft * jobs):
        line, job = divmod(index, jobs)
        yield {
            "PlanId": PLAN,
            "JobId": f"JOB-{index:064x}",
            "LineNumber": line + 1,
            "Soi": f"TEST-{job:04}",
            "Team": "Test β",
            "Disposition": "BLOCKED",
            "ReasonCode": "PART_UNAVAILABLE",
            "ReasonDetail": None,
            "ReleaseUtc": None,
        }


def outcomes(aircraft, jobs):
    for line in range(1, aircraft + 1):
        yield {
            "PlanId": PLAN,
            "LineNumber": line,
            "FinishState": "UNKNOWN",
            "CostState": "UNKNOWN",
            "CostUnknownReason": "COMPLETION_UNKNOWN",
            "CriticalityState": "FINISH_UNKNOWN",
            "OpenJobs": jobs,
            "UnplannedOpenJobs": jobs,
        }


def rows(aircraft, jobs):
    return {
        "PlanJobDisposition": inventory(aircraft, jobs),
        "PlanAircraftOutcome": outcomes(aircraft, jobs),
        "PlanCrewMember": (),
        "PlanAssignment": (),
        "PlanDuty": (),
        "CommitmentResult": (),
    }


def rss_kib():
    raw = Path("/proc/self/status").read_text().splitlines()
    return int(next(row for row in raw if row.startswith("VmRSS:")).split()[1])


def sample(aircraft, traced):
    gc.collect()
    rss = rss_kib()
    peak = getrusage(RUSAGE_SELF).ru_maxrss
    if traced:
        tracemalloc.start()
    cpu = process_time_ns()
    start = perf_counter_ns()
    counts, manifest = _digest(rows(aircraft, JOBS))
    elapsed = perf_counter_ns() - start
    used = process_time_ns() - cpu
    memory = tracemalloc.get_traced_memory() if traced else (None, None)
    if traced:
        tracemalloc.stop()
    if counts["PlanJobDisposition"] != aircraft * JOBS or counts["PlanAircraftOutcome"] != aircraft:
        raise ValueError("MISSING_ROWS")
    return {
        "counts": counts,
        "manifest_sha": manifest,
        "wall_ns": elapsed,
        "cpu_ns": used,
        "traced_python_current_bytes": memory[0],
        "traced_python_peak_bytes": memory[1],
        "process_high_water_before_kib": peak,
        "process_high_water_after_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        "process_rss_before_kib": rss,
        "process_rss_after_kib": rss_kib(),
    }


def compare():
    reference = _rows(PLAN, rows(2, 257))
    expected = content_sha256(_without_nulls(reference))
    if _digest(rows(2, 257))[1] != expected:
        raise ValueError("CANONICAL_REFERENCE_MISMATCH")
    results = {}
    for size in (1, 50):
        trials = {}
        for mode in ("timed", "traced"):
            cmd = [sys.executable, "-m", "evidence.19.manifest.digest", str(size), mode]
            trials[mode] = json.loads(subprocess.check_output(cmd))
        if trials["timed"]["manifest_sha"] != trials["traced"]["manifest_sha"]:
            raise ValueError("MANIFEST_MISMATCH")
        results[str(size)] = trials
    return {
        "synthetic": True,
        "scope": "Lazy row generation and canonical digest only. No SQL, source, planning, projection build, signed data or publication.",
        "jobs_per_line": JOBS,
        "reference_514_jobs_sha": expected,
        "platform": platform.system(),
        "python": platform.python_version(),
        "by_aircraft_count": results,
    }


if __name__ == "__main__":
    if platform.system() != "Linux":
        raise RuntimeError("Requires Linux ru_maxrss")
    output = sample(int(sys.argv[1]), sys.argv[2] == "traced") if len(sys.argv) == 3 else compare()
    print(json.dumps(output, indent=2, sort_keys=True))
