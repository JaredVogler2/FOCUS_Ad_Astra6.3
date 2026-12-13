"""Synthetic staggered WIP inputs for a single, ordinary, fleet-wide source cut."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from focus.calendar import CalendarService, ShiftPolicy, admit_line_calendars
from focus.data.scale_fixture import _mapping, _shortage, _workforce, build_scale_fixture
from focus.simulation.position_trial import TRIAL_STATIONS, _populate
from focus.simulation.production_workload import WorkloadProfile, build_workload, position_targets

DAY = date(2026, 10, 26)
# A 16-working-day cycle, four positions in every group of four lines.
AGES = (2, 6, 10, 14, 1, 5, 9, 13, 3, 7, 11, 15, 0, 4, 8, 12)
STATIONS = tuple(str(s) for s in TRIAL_STATIONS)
TEAMS = ("PROD-A", "PROD-B", "PROD-C", "PROD-D")


def age(line):
    return AGES[(line - 1301) % len(AGES)]


def _calendar(rows, base, aircraft, profile, policy):
    """Explicit dated source before and after the inherited October scenario."""
    previous = {r["CALENDAR_DATE"]: r for r in base["cday_op_plan"] if r["LINE_NUMBER"] == 1301}
    seed = next(iter(previous.values()))
    start = date(2026, 9, 28)
    days = [start + timedelta(i) for i in range((date(2026, 11, 20) - start).days + 1)]
    for line in aircraft:
        for day in days:
            ds = day.isoformat()
            row = previous.get(ds)
            if row is None:
                row = dict(
                    seed, CALENDAR_DATE=ds, DAY_STATUS="WORKING" if day.weekday() < 5 else "WEEKEND"
                )
            rows["cday_op_plan"].append(dict(row, LINE_NUMBER=line))
    clocks = admit_line_calendars(rows["cday_op_plan"], policy, aircraft)
    service = CalendarService(clocks, ShiftPolicy.from_policy(policy), "DEMO")
    targets = {}
    positions = {}
    for line in aircraft:
        history = [d for d in days if d <= DAY and service.day_status(line, d) == "WORKING"]
        windows = position_targets(service, line, history[-1 - age(line)], profile)
        assert tuple(d for p in windows for d in p.workdays)[age(line)] == DAY
        targets[line] = windows
        for p in windows:
            for d in p.workdays:
                positions[line, d.isoformat()] = str(p.position)
            rows["cs_windows"].append(
                dict(
                    base["cs_windows"][0],
                    LINE_NUMBER=line,
                    CONTROL_STATION=TRIAL_STATIONS[p.position],
                    CS_OP_LOAD=p.first_day.isoformat(),
                    CS_OP_UNLOAD=p.last_day.isoformat(),
                    LOAD_REF_POS=str(p.position),
                    UNLOAD_REF_POS=str(p.position),
                )
            )
        unload = windows[-1].last_day.isoformat()
        rows["cs_windows"].append(
            dict(
                base["cs_windows"][0],
                LINE_NUMBER=line,
                CONTROL_STATION=744,
                CS_OP_LOAD=unload,
                CS_OP_UNLOAD=unload,
            )
        )
    for row in rows["cday_op_plan"]:
        row["POSITION"] = positions.get((row["LINE_NUMBER"], row["CALENDAR_DATE"]))
    return targets


def _history(rows, base, templates, aircraft, targets, cutoff):
    """Use an actual completed prefix on each line and a measured continuation where possible."""
    # Replace the old synchronous-case probes. These must never attach to closed work.
    rows["etracs_active"].clear()
    rows["part_events"].clear()
    sizes = templates.profile.split(templates.profile.baseline_tasks)
    work = iter(zip(rows["master_task_list"], rows["buyoff_plan"], rows["flow_budget"], strict=True))
    children = iter(rows["neo_graph_rework"])
    for line, (_, model) in aircraft.items():
        days = tuple(d for p in targets[line] for d in p.workdays)
        positions = Counter()
        # Per-line job facts only. Baseline parents precede repair rows in source order.
        facts = {}
        carrying = None
        for job in templates.iter_jobs(line):
            task, buyoff, flow = next(work)
            soi = job.native_id
            assert task["LINE_NUMBER"] == line and task["SHOP_ORDER_IDENTIFIER"] == soi
            task["FIRST_AVAILABLE"] = None
            status = "AVAILABLE"
            if not job.rework:
                p = job.position
                day = days[4 * p + positions[p] * 4 // sizes[p]]
                positions[p] += 1
                if day < DAY:
                    # Historical timestamps establish order, without asserting who did the work.
                    start = max(
                        [
                            datetime.combine(day, time(7)),
                            *(
                                facts[templates.templates[model][pred.ordinal - 1].native_id][3]
                                for pred in job.template.predecessors
                            ),
                        ]
                    )
                    end = start + timedelta(
                        minutes=flow["CRITICAL_FLOW_MINUTES"]
                        + (105 if buyoff["FINAL_QUALITY_INSP"] else 0)
                    )
                    assert end < datetime.combine(day, time(22))
                    task["ACT_START"] = start.isoformat()
                    task["ACT_COMP"] = end.isoformat()
                    status = "COMPLETE"
                else:
                    end = None
                    if (
                        carrying is None
                        and day == DAY
                        and age(line) % 4
                        and not buyoff["FINAL_QUALITY_INSP"]
                        and all(
                            facts[templates.templates[model][p.ordinal - 1].native_id][3]
                            for p in job.template.predecessors
                        )
                    ):
                        carrying = soi
                        status = "IN WORK"
                        task["ACT_START"] = datetime.combine(
                            days[age(line) - 1], time(23, 40)
                        ).isoformat()
                        rows["work_progress"].append(
                            {
                                "LINE_NUMBER": line,
                                "SOI": soi,
                                "PERFORMED_ELAPSED_MINUTES": 15,
                                "REMAINING_ELAPSED_MINUTES": flow["CRITICAL_FLOW_MINUTES"] - 15,
                                "AS_OF_UTC": cutoff.isoformat().replace("+00:00", "Z"),
                                "EVIDENCE_REF": f"progress-{line}-{soi}",
                            }
                        )
                    elif job.template.ordinal == templates.profile.baseline_tasks:
                        if line in (1301, 1302):
                            _shortage(rows, base, line, model, soi, line - 1301)
                        elif line == 1303:
                            status = "ON HOLD"
                        elif line == 1304:
                            late = targets[line][-1].last_day + timedelta(days=3)
                            task["FIRST_AVAILABLE"] = datetime.combine(late, time(6, 15)).isoformat()
                facts[soi] = (status, task["TEAM"], day, end)
            else:
                parent_state, team, day, _ = facts[job.parent_soi]
                task["TEAM"] = team
                if parent_state in ("COMPLETE", "IN WORK"):
                    status = "COMPLETE"
                    if parent_state == "IN WORK":
                        day = days[age(line) - 1]
                    task["ACT_START"] = datetime.combine(day, time(6)).isoformat()
                    task["ACT_COMP"] = datetime.combine(day, time(7)).isoformat()
                child = next(children)
                assert (child["LINE_NUMBER"], child["CHILD_SOI"]) == (line, soi)
                child["CHILD_STATUS"] = status
            task["SHOP_ORDER_STATUS"] = buyoff["SHOP_ORDER_STATUS"] = status
        assert carrying or not age(line) % 4
    assert next(work, None) is None and next(children, None) is None


def _prepare(n, profile: WorkloadProfile, policy, *, rotate, mechanics):
    """Prepare shared inputs once. Never replicate a named worker or calendar per job."""
    if not 4 <= n <= 50 or rotate not in (0, 1) or not 8 <= mechanics <= 999:
        raise ValueError("INVALID_SYNTHETIC_COHORT")
    if (
        profile.workdays_per_position != 4
        or profile.baseline_tasks < 60
        or profile.network != "interwoven"
        or profile.open_rework_percent != 100
        or profile.position_weights != (1, 1, 1, 1)
    ):
        raise ValueError("INVALID_SYNTHETIC_PROFILE")
    fx = build_scale_fixture(n + 1, profile.seed)
    base = {k: d["rows"] for k, d in fx.datasets.items()}
    aircraft = {
        row["LineNumber"]: (row["CustomerCode"], (10, 9, 8)[(row["LineNumber"] - 1301) % 3])
        for row in base["econ_aircraft_mapping"][rotate : n + rotate]
    }
    rows = {
        k: []
        for k in (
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
            "econ_aircraft_mapping",
            "econ_mapping_revision",
            "work_progress",
            "duration_episodes",
            "shift_roster",
            "person_team_map",
            "mechanic_certs",
            "attendance_shift",
        )
    }
    rows["scope_receipt"] = [
        r for r in base["scope_receipt"] if r["LINE_NUMBER"] is None or r["LINE_NUMBER"] in aircraft
    ]
    _mapping(rows, base, aircraft)
    _workforce(rows, base, 8 * mechanics)
    # The comparable episode cohorts are deliberately synthetic for every team and model.
    sample = base["duration_episodes"][0]["MODEL"]
    for rec in base["duration_episodes"]:
        if rec["MODEL"] == sample:
            for model in sorted({m for _, m in aircraft.values()}):
                for team in TEAMS:
                    rows["duration_episodes"].append(
                        dict(
                            rec,
                            MODEL=str(model),
                            TEAM=team,
                            EPISODE_KEY=f"{team}-{model}-{rec['EPISODE_KEY']}",
                        )
                    )
    templates = build_workload({line: model for line, (_, model) in aircraft.items()}, profile)
    targets = _calendar(rows, base, aircraft, profile, policy)
    return fx, rows, base, aircraft, templates, targets


def source(n, profile: WorkloadProfile, policy, *, rotate=0, mechanics=8):
    """Replace only fixture source rows. All planner inputs still require ordinary admission."""
    fx, rows, base, aircraft, templates, targets = _prepare(
        n, profile, policy, rotate=rotate, mechanics=mechanics
    )
    _populate(rows, base, aircraft, templates, targets, TRIAL_STATIONS)
    _history(rows, base, templates, aircraft, targets, fx.cutoff)
    for name, records in rows.items():
        fx.datasets[name]["rows"] = records
        fx.datasets[name]["receipt"]["certified_empty"] = not records
    return replace(fx, size=n)
