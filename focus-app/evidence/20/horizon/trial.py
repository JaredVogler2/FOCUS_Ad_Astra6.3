"""Offline source-horizon and staffing diagnostic. Does not schedule or publish work."""

from __future__ import annotations

import gc
import json
import os
import resource
from collections import Counter, defaultdict, deque
from dataclasses import replace
from datetime import datetime, time, timedelta
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.codec import content_sha256
from focus.config import load_settings
from focus.data.snapshot_builder import admit
from focus.policy import load_policy_set
from focus.simulation.position_trial import TRIAL_STATIONS, _calendar, _populate
from focus.simulation.production_workload import WorkloadProfile, build_workload
from focus.timebase import from_minute, to_minute

fleet = import_module("evidence.20.scale.fleet")
check = fleet.check
HERE = Path(__file__).resolve().parent
LINES = fleet.NUMBERS
SAMPLES = (1301, 1302, 1303, 1304, 1349, 1350)
STATIONS = tuple(map(str, TRIAL_STATIONS))
EXTRA_WORKDAYS = ("2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20")
TEAMS = ("PROD-A", "PROD-B", "PROD-C", "PROD-D", "QA")
COMPACT = WorkloadProfile(12, 4, open_rework_percent=100, network="stress")


def limits():
    # One process, one core, no database, no persistent store.
    cap = 950_000_000
    resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
    if os.nice(0) < 15:
        os.nice(15 - os.nice(0))
    cores = sorted(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cores[len(cores) // 2]})


def compact(inputs):
    """The short production path covers every CS, price identity and line-specific exception."""
    fx, source, mapping, aircraft, _ = inputs
    rows = {
        name: []
        for name in (
            "master_task_list",
            "flow_budget",
            "pnet_dag",
            "neo_graph_rework",
            "rework_classification",
            "buyoff_plan",
            "soi_cert_requirements",
            "inspection_holds",
            "cs_windows",
            "cday_op_plan",
            "etracs_active",
            "part_events",
        )
    }
    rows.update(mapping)
    targets = _calendar(rows, source, aircraft, COMPACT, TRIAL_STATIONS)
    _populate(rows, source, aircraft, build_workload(fleet.MODELS, COMPACT), targets, TRIAL_STATIONS)
    docs = dict(fx.datasets)
    for name, records in rows.items():
        docs[name] = {
            **docs[name],
            "rows": records,
            "receipt": {**docs[name]["receipt"], "certified_empty": not records},
        }
    return replace(fx, datasets=docs)


def longer(fx):
    """Provide five explicit WORKING source dates before capture; preserve all prior dates."""
    docs = dict(fx.datasets)
    doc = docs["cday_op_plan"]
    old = doc["rows"]
    end = {r["LINE_NUMBER"]: r for r in old if r["CALENDAR_DATE"] == "2026-11-15"}
    check(len(end) == fx.size and max(r["CALENDAR_DATE"] for r in old) == "2026-11-15", "source end")
    extra = [
        dict(row, CALENDAR_DATE=day, DAY_STATUS="WORKING", POSITION=None)
        for row in end.values()
        for day in EXTRA_WORKDAYS
    ]
    docs["cday_op_plan"] = {**doc, "rows": [*old, *extra]}
    return replace(fx, datasets=docs)


def read(fx, params, tag):
    # Fresh disposable fixture store per cut. Bind the requested calendar and workload variants.
    key = ("horizon-v1", tag, COMPACT.parameters(), content_sha256(fx.datasets["cday_op_plan"]))
    with TemporaryDirectory(dir=HERE) as tmp:
        ctx = fleet.capture(fx, Path(tmp), params, key)
    result = admit(ctx)
    check(result.reconciliation.ok and len(result.census.lines) == fx.size, "admission")
    return result


def local(minute, zone):
    return from_minute(minute).astimezone(zone).isoformat()


def calendar(result):
    facts = result.sections["calendars"]
    stations = result.sections["cs_facts"]
    zone = ZoneInfo(facts.timezone)
    out = {}
    for line, cal in facts.calendars.items():
        check(cal.status == "ADMITTED" and not cal.holes and not cal.conflict_days, "calendar gaps")
        positions = []
        for pos, station in enumerate(STATIONS):
            cs = stations.cs_facts[line, station]
            days = [r.day for r in cal.days if r.position == str(pos)]
            check(cs.status == "ADMITTED" and cs.hard_latest_at is None, "station")
            check(len(days) == 4 and (days[0], days[-1]) == (cs.cs_op_load, cs.cs_op_unload), "target")
            positions.append([d.isoformat() for d in days])
        unload = stations.cs_facts[line, "744"].cs_op_unload
        econ = result.sections["economics"][line]
        due = datetime.combine(unload + timedelta(days=3), time.min, zone)
        check(stations.due[line] == (due, None) and econ.due_minute == to_minute(due), "local grace")
        check(econ.daily_rate_cents is not None and econ.minor_model == fleet.MODELS[line], "price")
        last = facts.last_eligible[line]
        gap = "CALENDAR_ENDS_BEFORE_DUE" if last <= econ.due_minute else None
        check(facts.coverage[line] == gap, "coverage mismatch")
        out[line] = {
            "position_days": positions,
            "unload": unload.isoformat(),
            "due": due.isoformat(),
            "last_calendar_date": cal.max_date.isoformat(),
            "last_eligible_end_incl_ot_geometry": local(last, zone),
            "gap": gap,
        }
    return out


def demand(result, line):
    """Person-minutes of all open phases, including held or currently blocked obligations."""
    check(len(result.census.by_id) == 7500 and len(result.sections["phases"]) == 15008, "inventory")
    rows = {station: Counter() for station in STATIONS}
    for job in result.census.by_id.values():
        check(job.key.line == line, "wrong line")
        rows[job.station]["rework" if job.is_rework else "baseline"] += 1
    for p in result.sections["phases"]:
        check(p.line == line and p.status == "OPEN", "phase")
        st = rows[result.census.by_id[p.job].station]
        for role in p.role_demands:
            check(role.team in TEAMS and role.count > 0 and role.bundle is not None, "unknown demand")
            check((role.team == "QA") == (role.role == "INSPECTOR"), "team role")
            work = p.elapsed_minutes * role.count
            st[role.team] += work
            if ("RARE",) in role.bundle.groups:
                st[role.team + "_rare"] += work
    for row in rows.values():
        check(row["baseline"] == 1125 and row["rework"] == 750, "position census")
    return rows


def path_lower_bound(result, line):
    """Finish-to-start path ignoring all resource contention, breaks, holds and part gates."""
    phases = {p.id: p for p in result.sections["phases"]}
    earliest = {}
    for p in phases.values():
        j = result.census.by_id[p.job]
        floor = result.sections["cs_facts"].cs_facts[line, j.station].earliest_at
        first = result.ctx.job_facts[p.job].earliest or floor
        earliest[p.id] = to_minute(max(floor, first, result.ctx.cutoff))
    pred = Counter()
    successors = defaultdict(list)
    for edge in result.sections["graph"].edges:
        if edge.rule == "PART_RELEASE":
            continue
        check(edge.hard and edge.type == "FS" and edge.lag_minutes == 0, "path shape")
        successors[edge.pred].append(edge.succ)
        pred[edge.succ] += 1
    ready = deque(i for i in phases if not pred[i])
    count = 0
    last = 0
    while ready:
        node = ready.popleft()
        count += 1
        finish = earliest[node] + phases[node].elapsed_minutes
        last = max(last, finish)
        for child in successors[node]:
            earliest[child] = max(earliest[child], finish)
            pred[child] -= 1
            if not pred[child]:
                ready.append(child)
    check(count == len(phases), "cycle")
    zone = ZoneInfo(result.sections["calendars"].timezone)
    due = result.sections["economics"][line].due_minute
    return {
        "uninterrupted_earliest_finish_bound": local(last, zone),
        "minimum_late_minutes": max(0, last - due),
    }


def record(result):
    return {
        "run": result.ctx.run.id,
        "jobs": len(result.census.by_id),
        "lines": len(result.census.lines),
        "sources": len(result.ctx.captures),
        "gap_counts": dict(result.gaps_summary),
        "dispositions": dict(Counter(result.book[k] for k in result.census.by_id)),
        "source_sha": content_sha256(result.ctx.run.datasets),
        "policy_id": result.ctx.policy.policy_id,
    }


def strata():
    limits()
    cfg = load_settings({})
    params = cfg, load_policy_set(cfg)
    inputs = fleet.prepare()
    for line in SAMPLES:
        start = perf_counter_ns()
        cpu = process_time_ns()
        fx = longer(fleet.line_sources(inputs, line))
        result = read(fx, params, line)
        windows = calendar(result)[line]
        check(windows["gap"] is None, "short")
        entry = {
            **record(result),
            "line": line,
            "minor_model": fleet.MODELS[line],
            "calendar": windows,
            "positions": demand(result, line),
            **path_lower_bound(result, line),
            "roster_sha": result.ctx.captures["shift_roster"].content_sha,
            "clock": {
                "wall_ns": perf_counter_ns() - start,
                "cpu_ns": process_time_ns() - cpu,
                "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            },
        }
        (HERE / f"line-{line}.json").write_text(json.dumps(entry, indent=2, sort_keys=True) + "\n")
        print(line, entry["gap_counts"], entry["clock"], flush=True)
        del result, fx
        gc.collect()


if __name__ == "__main__":
    strata()
