"""Run separate sequential SQLite read benchmarks on a disposable Linux file."""

from __future__ import annotations

import gc
import json
import os
import platform
import sqlite3
import statistics
import subprocess
import sys
from contextlib import closing
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from resource import RUSAGE_SELF, getrusage
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from fixture import DAYS, JOBS, START, TEAMS, build
from lab import PAGE, Selection, connection, encode, misses, summary
from reference import reconcile

END = START + timedelta(days=DAYS - 1)
FALL = date(2024, 11, 3)
CASES = {
    "shift": ("manager-A", Selection("A", FALL, FALL, team="T00", shift=3)),
    "day": ("director-A", Selection("A", FALL, FALL)),
    "week": ("director-A", Selection("A", date(2024, 12, 2), date(2024, 12, 8))),
    "quarter": ("director-A", Selection("A", date(2024, 4, 1), date(2024, 6, 30))),
    "position": ("director-A", Selection("A", date(2024, 4, 1), date(2024, 6, 30), position=2)),
    "custom_400": ("director-A", Selection("A", END - timedelta(days=399), END)),
    "custom_401": ("director-A", Selection("A", END - timedelta(days=400), END)),
    "four_years": ("director-A", Selection("A", START, END)),
    "team_history": ("manager-A", Selection("A", START, END, team="T00")),
    "detail": ("director-A", Selection("A", END - timedelta(days=89), END)),
}
SAMPLES = 20


def rss():
    fields = Path("/proc/self/status").read_text().splitlines()
    return int(next(s for s in fields if s.startswith("VmRSS:")).split()[1])


def stats(samples):
    return {
        "n": len(samples),
        "median_us": int(statistics.median(samples)),
        "p95_us": sorted(samples)[(95 * len(samples) - 1) // 100],
        "max_us": max(samples),
    }


def read_case(path, name):
    subject, q = CASES[name]
    secret = os.urandom(32)

    def query():
        if name == "detail":
            result = misses(db, subject, q, secret)
            if len(result["rows"]) != PAGE or not result["next"]:
                raise ValueError("INSUFFICIENT_DETAIL")
        else:
            result = summary(db, subject, q)
        return encode(result)

    baseline = rss()
    started = perf_counter_ns()
    with closing(connection(path)) as db:
        first = query()
        initial = (perf_counter_ns() - started) // 1000
        times = []
        for _ in range(SAMPLES):
            started = perf_counter_ns()
            if query() != first:
                raise ValueError("NONREPEATABLE_RANGE")
            times.append((perf_counter_ns() - started) // 1000)
        peak = getrusage(RUSAGE_SELF).ru_maxrss
        settled = rss()
        statements = []
        db.set_trace_callback(statements.append)
        query()
        db.set_trace_callback(None)
        sql = max(statements, key=len)
        explain = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + sql)]
        result = {
            "fresh_connection_first_us": initial,
            "warm": stats(times),
            "response_bytes": len(first),
            "peak_process_kib": peak,
            "rss_before_open_kib": baseline,
            "rss_after_repeats_kib": settled,
            "query_plan": explain,
        }
        if name != "detail":
            parsed = json.loads(first)
            result["summary"] = parsed
            started = perf_counter_ns()
            result["reference_rows_checked"] = reconcile(db, q, parsed)
            result["reference_us"] = (perf_counter_ns() - started) // 1000
        else:
            result["returned"] = PAGE
            result["page_digest"] = sha256(encode(json.loads(first)["rows"])).hexdigest()
        return result


def mixed(path):
    sequence = ["shift", "day", "week", "position", "team_history", "quarter"]
    with closing(connection(path)) as db:
        for key in sequence:
            summary(db, *CASES[key])
        gc.collect()
        before = rss()
        times = []
        for index in range(1000):
            subject, q = CASES[sequence[index % len(sequence)]]
            started = perf_counter_ns()
            encode(summary(db, subject, q))
            times.append((perf_counter_ns() - started) // 1000)
        gc.collect()
        return {
            "sequence": sequence,
            "latency": stats(times),
            "rss_warm_kib": before,
            "rss_settled_kib": rss(),
            "peak_process_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        }


def child(path, name):
    cmd = [sys.executable, str(Path(__file__).resolve()), str(path), name]
    return json.loads(subprocess.check_output(cmd))


def seed(path):
    started = perf_counter_ns()
    with closing(connection(path, reader=False)) as db:
        build(db)
        counts = {
            name: db.execute("SELECT COUNT(*) FROM " + name).fetchone()[0]
            for name in ("inventory", "obligations", "summary", "outcomes")
        }
        groups = db.execute("SELECT line,count(*) AS n FROM inventory GROUP BY line").fetchall()
        if len(groups) != 50 or counts["inventory"] != JOBS or {g["n"] for g in groups} != {7500}:
            raise ValueError("VOLUME_MISMATCH")
        if db.execute("SELECT COUNT(DISTINCT job) FROM inventory").fetchone()[0] != JOBS:
            raise ValueError("DUPLICATE_JOBS")
        counts["team_shifts"] = db.execute("SELECT COUNT(DISTINCT slot) FROM obligations").fetchone()[0]
        if counts["team_shifts"] != DAYS * TEAMS * 3:
            raise ValueError("CALENDAR_MISMATCH")
        counts["absent_summaries"] = db.execute(
            "SELECT COUNT(*) FROM obligations o WHERE NOT EXISTS(SELECT 1 FROM summary s WHERE s.id=o.id)"
        ).fetchone()[0]
        return {
            "rows": counts,
            "db_bytes": path.stat().st_size,
            "build_and_check_us": (perf_counter_ns() - started) // 1000,
            "builder_peak_process_kib": getrusage(RUSAGE_SELF).ru_maxrss,
        }


def benchmark():
    with TemporaryDirectory() as root:
        path = Path(root) / "range.db"
        return {
            "synthetic": True,
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
            "scope": "Disposable SQLite read laboratory. No application, production grading, network or scheduling.",
            "first_day": START.isoformat(),
            "last_day": END.isoformat(),
            "teams": TEAMS,
            "build": child(path, "build"),
            "queries": {name: child(path, name) for name in CASES},
            "mixed": child(path, "mixed"),
        }


if __name__ == "__main__":
    if platform.system() != "Linux":
        raise RuntimeError("Linux required for process RSS")
    if hasattr(os, "sched_getaffinity"):
        os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    if len(sys.argv) == 3:
        path, name = Path(sys.argv[1]), sys.argv[2]
        output = (
            seed(path) if name == "build" else mixed(path) if name == "mixed" else read_case(path, name)
        )
    else:
        output = benchmark()
    print(json.dumps(output, indent=2, sort_keys=True))
