"""Linux experiment. Run from focus-app with python -m evidence.06.census_memory.

Use the dimensions, four fields and labels in test_census_375k_plus_rows_preserves_full_fleet.
Allocate each input string dynamically, as a reader would, in both cases. Only
the second worker passes each field through the bounded per-dataset TextPool.
Rows and indexes stay live during reconciliation. No source or application writes.
"""

import argparse
import json
import os
import platform
import resource
import statistics
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[2]
AIRCRAFT = 50
PER_AIRCRAFT = 7501
COMPLETE = 3000
COLUMNS = ("LINE_NUMBER", "SHOP_ORDER_IDENTIFIER", "SHOP_ORDER_STATUS", "TEAM")
VARIANTS = ("independent", "reuse")
MIB = 1024**2


def peak():
    # Linux getrusage reports KiB and includes transients between checkpoints.
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024


def current():
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    raise RuntimeError("The Linux process RSS metric is unavailable")


def source_rows(pool):
    for line in range(AIRCRAFT):
        for n in range(PER_AIRCRAFT):
            soi = f"JOB-{n}"
            status = (b"COMPLETE" if n < COMPLETE else b"AVAILABLE").decode("ascii")
            team = b"TEAM-1".decode("ascii")
            number = line
            if pool is not None:
                number = pool.share(line)
                soi = pool.share(soi)
                status = pool.share(status)
                team = pool.share(team)
            yield {
                "LINE_NUMBER": number,
                "SHOP_ORDER_IDENTIFIER": soi,
                "SHOP_ORDER_STATUS": status,
                "TEAM": team,
            }


def worker(mode):
    from focus.data.datasets import CaptureResult
    from focus.data.scope import ScopeConfig, build_census, reconcile
    from focus.data.source_values import RowHasher, TextPool
    from focus.policy import load_policy

    policy = load_policy(ROOT, "rebuild-v1")
    scope = ScopeConfig("DEMO", "787")
    pool = TextPool() if mode == "reuse" else None
    baseline = current()
    start = perf_counter_ns()
    capture = CaptureResult("master_task_list", "ROWS", tuple(source_rows(pool)))
    materialized = perf_counter_ns()
    rows_rss = current()
    # Confirm repeated fields really are separate objects in the baseline.
    for key in COLUMNS[1:]:
        if (capture.rows[0][key] is capture.rows[PER_AIRCRAFT][key]) != (pool is not None):
            raise RuntimeError(f"Unexpected reference sharing in {key}")

    hasher = RowHasher(COLUMNS)
    for row in capture.rows:
        hasher.add(row)
    hashed = perf_counter_ns()
    census = build_census(capture, scope, policy)
    indexed = perf_counter_ns()
    index_rss = current()
    index_peak = peak()
    result = reconcile(census, ((k, j.disposition) for k, j in census.jobs.items()))
    reconciled = perf_counter_ns()
    high_water = peak()
    expected = {
        "VERIFIED_COMPLETE": AIRCRAFT * COMPLETE,
        "ADMITTED": AIRCRAFT * (PER_AIRCRAFT - COMPLETE),
    }
    if not (
        result.ok
        and result.counts == expected
        and census.lines == tuple(range(AIRCRAFT))
        and census.rows == len(census.job_index) == len(census.by_id) == AIRCRAFT * PER_AIRCRAFT
    ):
        raise RuntimeError("Unexpected census or reconciliation")
    ids = sha256()
    outcomes = sha256()
    for job in census.jobs.values():
        if census.job_index[job.key_bytes] != job.job_id or census.by_id[job.job_id] is not job:
            raise RuntimeError("Job ID index mismatch")
        ids.update((job.job_id + "\n").encode())
        outcomes.update((job.job_id + " " + job.disposition + "\n").encode())
    return {
        "variant": mode,
        "pool_entries": len(pool) if pool is not None else 0,
        "pool_max_entries": TextPool.MAX_ENTRIES,
        "pool_max_chars": TextPool.MAX_CHARS,
        "rss_bytes": {
            "before_rows": baseline,
            "rows_retained": rows_rss,
            "census_retained": index_rss,
            "peak_through_index": index_peak,
            "peak_through_reconciliation": high_water,
            "peak_through_verification": peak(),
        },
        "elapsed_ms": {
            "materialize": (materialized - start) // 1_000_000,
            "row_hash": (hashed - materialized) // 1_000_000,
            "build_census": (indexed - hashed) // 1_000_000,
            "reconcile": (reconciled - indexed) // 1_000_000,
        },
        "verified": {
            "aircraft": len(census.lines),
            "rows": census.rows,
            "indexed_jobs": len(census.job_index),
            "counts": result.counts,
            "row_jsonl_sha256": hasher.hexdigest(),
            "ordered_job_ids_sha256": ids.hexdigest(),
            "ordered_dispositions_sha256": outcomes.hexdigest(),
        },
    }


def run(pairs):
    samples = []
    first = None
    for pair in range(pairs):
        # Reverse order on alternate repetitions. Never run workers concurrently.
        for mode in VARIANTS[:: -1 if pair % 2 else 1]:
            child = subprocess.run(
                [sys.executable, "-m", "evidence.06.census_memory", "--worker", mode],
                cwd=ROOT,
                env={**os.environ, "PYTHONHASHSEED": "0"},
                timeout=180,
                check=True,
                capture_output=True,
                text=True,
            )
            sample = json.loads(child.stdout)
            verified = sample.pop("verified")
            if first is None:
                first = verified
            elif first != verified:
                raise RuntimeError("Identity, disposition, or source bytes differ")
            samples.append(sample)
    summary = {}
    for stage in ("rows_retained", "census_retained", "peak_through_reconciliation"):
        values = [
            statistics.median(s["rss_bytes"][stage] for s in samples if s["variant"] == m)
            for m in VARIANTS
        ]
        base, shared = values
        summary[stage] = {
            "independent_mib": round(base / MIB, 2),
            "reuse_mib": round(shared / MIB, 2),
            "saved_mib": round((base - shared) / MIB, 2),
            "saved_percent": round(100 * (base - shared) / base, 2),
        }
    return {
        "scenario": "tests/unit/test_scope.py::test_census_375k_plus_rows_preserves_full_fleet",
        "runtime": f"{platform.python_implementation()} {platform.python_version()} Linux {platform.machine()}",
        "command": f"python -m evidence.06.census_memory --pairs {pairs}",
        "method": "Fresh processes, sequential alternating pairs, fixed hash seed 0. Linux VmRSS for live memory and getrusage ru_maxrss for process peaks. Medians include interpreter, imports and policy.",
        "workload": "50 lines with 7,501 rows each. Equal field names are already shared. Baseline decodes team and status and formats SOI per row. Reuse passes every field value through one bounded TextPool retained through verification.",
        "limits": "Four projected fields with deliberately high repetition. No SQL, compression, full-width rows, solver or publication. Savings depend on text cardinality, allocator and interpreter. Durations are descriptive only.",
        "columns": COLUMNS,
        "identical_in_all_workers": first,
        "medians": summary,
        "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=2, choices=(1, 2, 3))
    parser.add_argument("--worker", choices=VARIANTS, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("Linux is required for comparable RSS readings")
    print(json.dumps(worker(args.worker) if args.worker else run(args.pairs), indent=2))


if __name__ == "__main__":
    main()
