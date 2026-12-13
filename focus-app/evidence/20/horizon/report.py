"""Measure calendar reach and a shared regular capacity ceiling from real admission facts."""

import json
import resource
from collections import Counter, defaultdict
from datetime import date
from time import perf_counter_ns, process_time_ns
from zoneinfo import ZoneInfo

from focus.calendar import CalendarService
from focus.config import load_settings
from focus.eligibility import HoldingIndex
from focus.policy import load_policy_set
from focus.timebase import to_minute

from .trial import (
    EXTRA_WORKDAYS,
    HERE,
    LINES,
    SAMPLES,
    STATIONS,
    TEAMS,
    calendar,
    check,
    compact,
    fleet,
    limits,
    local,
    longer,
    read,
    record,
)


def capacity(result, deadline):
    """Upper bound per team before travel, fragmentation and shared skill use."""
    facts = result.sections["calendars"]
    site = result.ctx.scope.site
    zone = ZoneInfo(facts.timezone)
    service = CalendarService(facts.calendars, facts.shift_policy, site)
    earliest = to_minute(result.ctx.cutoff)
    shifts = {s.id: s for line in LINES for s in service.line_shifts(line, earliest, deadline)}
    upper = Counter()
    roster = {}
    slots = defaultdict(set)
    totals = result.sections["pools"]
    book = totals.book
    observed = Counter()
    holdings = HoldingIndex(result.sections["qualifications"].holdings)
    last_open = earliest
    person_shifts = set()
    geometry = {}
    # Every crew resource is counted once, however many lines can run in this shift.
    for pool in book.pools():
        if pool.team not in TEAMS or pool.shift_id not in shifts:
            continue
        shift = shifts[pool.shift_id]
        slots[shift.id].add(pool.team)
        members = pool.purpose_members["EXECUTABLE"]
        cap = pool.activation_cap["EXECUTABLE"]
        roster.setdefault(pool.team, {"rostered": len(members), "activated": cap})
        check(roster[pool.team] == {"rostered": len(members), "activated": cap}, "variable cap")
        check(pool.purpose_members["FORECAST"] == members, "forecast membership")
        geometry[shift.id] = sum(
            max(0, min(end, deadline) - max(start, earliest)) for start, end in shift.regular_windows
        )
        remainder = []
        rare = []
        for person in members:
            check((person, shift.id) not in person_shifts, "duplicate person")
            person_shifts.add((person, shift.id))
            m = book.member(pool.id, person)
            check(m.executable and m.basis == "SCHEDULED_ROSTER" and not m.ot_cap, "availability")
            base = special = 0
            for a, b in m.regular_windows:
                left, right = max(a, earliest), min(b, deadline)
                if left < right:
                    base += right - left
                    last_open = max(last_open, right)
                    if pool.team != "QA":
                        special += sum(
                            y - x for x, y in holdings.held_intervals(person, "RARE", (left, right))
                        )
            remainder.append(min(m.regular_cap, base))
            rare.append(min(m.regular_cap, special))
        upper[pool.team] += sum(sorted(remainder, reverse=True)[:cap])
        if pool.team != "QA":
            upper[pool.team + "_rare"] += sum(sorted(rare, reverse=True)[:cap])
    check(
        all(slots[k] == set(TEAMS) for k in geometry) and geometry.keys() == shifts.keys(),
        "shift pools",
    )
    for key, minutes in geometry.items():
        if minutes:
            observed["S" + str(shifts[key].number)] += 1
    return {
        "through": local(deadline, zone),
        "last_regular_open_end": local(last_open, zone),
        "activation": [totals.activation_numerator, totals.activation_denominator],
        "teams_per_shift": roster,
        "eligible_shifts_with_regular_time": dict(observed),
        "upper_person_minutes": dict(upper),
        "mechanic_upper_minutes": sum(upper[k] for k in TEAMS[:-1]),
        "qa_upper_minutes": upper["QA"],
    }


def by_calendar(rows):
    groups = []
    for line, fact in rows.items():
        group = next((g for g in groups if g["dates"] == fact), None)
        if not group:
            group = {"lines": [], "dates": fact}
            groups.append(group)
        group["lines"].append(line)
    return groups


def fleet_calendars():
    cfg = load_settings({})
    params = cfg, load_policy_set(cfg)
    fx = compact(fleet.prepare())
    old = read(fx, params, "compact-base")
    new = read(longer(fx), params, "compact-supplied")
    check(
        {
            name
            for name, src in new.ctx.captures.items()
            if src.content_sha != old.ctx.captures[name].content_sha
        }
        == {"cday_op_plan"},
        "intervention",
    )
    base, offered = calendar(old), calendar(new)
    check(base.keys() == offered.keys() == set(LINES), "fleet identity")
    check(len(old.census.by_id) == len(new.census.by_id) == 800, "calendar sample")
    check([k for k in sorted(base) if base[k]["gap"]] == list(LINES[1:]), "control gap")
    check(not any(v["gap"] for v in offered.values()), "offered gap")
    for line in LINES:
        check(
            all(base[line][k] == offered[line][k] for k in ("position_days", "unload", "due")),
            "moved CS",
        )
        check(new.sections["economics"][line] == old.sections["economics"][line], "changed price")
    horizon = max(new.sections["calendars"].last_eligible.values())
    original = max(old.sections["calendars"].last_eligible.values())
    due = max(row.due_minute for row in new.sections["economics"].values())
    result = {
        "synthetic": True,
        "schedule_run": False,
        "calendar_trial_jobs_per_line": 16,
        "cutoff_utc": old.ctx.cutoff.isoformat(),
        "timezone": new.sections["calendars"].timezone,
        "explicit_new_working_dates": list(EXTRA_WORKDAYS),
        "roster_sha": new.ctx.captures["shift_roster"].content_sha,
        "original": {"admission": record(old), "cohorts": by_calendar(base)},
        "supplied": {"admission": record(new), "cohorts": by_calendar(offered)},
        "capacity": {
            "original_calendar": capacity(old, original),
            "supplied_calendar_through_latest_due": capacity(new, due),
            "supplied_calendar_through_last_shift": capacity(new, horizon),
        },
    }
    return result, new


def weighted(result, cal):
    """Scale only staffing demand, never graph decisions, release times or staffing supply."""
    by_line = {n: json.loads((HERE / f"line-{n}.json").read_text()) for n in SAMPLES}
    representatives = {fleet.MODELS[n]: n for n in (1302, 1303, 1304)}
    mult = Counter(n if n in SAMPLES else representatives[fleet.MODELS[n]] for n in LINES)
    cohorts = result["supplied"]["cohorts"]
    for line, facts in by_line.items():
        check(facts["line"] == line and facts["minor_model"] == fleet.MODELS[line], "sample identity")
        check(facts["jobs"] == 7500 and facts["sources"] == 46 and facts["lines"] == 1, "inventory")
        check(facts["positions"].keys() == set(STATIONS), "stations")
        check(
            facts["roster_sha"] == result["roster_sha"]
            and facts["policy_id"] == cal.ctx.policy.policy_id,
            "mixed inputs",
        )
        check(
            facts["calendar"] == next(g["dates"] for g in cohorts if line in g["lines"]),
            "calendar mismatch",
        )
    full = Counter()
    by_station = {}
    shifts = cal.sections["calendars"].shifts
    # A transparent workday normalization. These dates are targets, never latest constraints.
    for i, station in enumerate(STATIONS):
        days = {date.fromisoformat(d) for d in by_line[1302]["calendar"]["position_days"][i]}
        regular = sum(s.regular_cap for s in shifts if s.start_date in days)
        check(sum(s.start_date in days for s in shifts) == 12, "four workdays")
        demand = Counter()
        for n, count in mult.items():
            demand.update({k: v * count for k, v in by_line[n]["positions"][station].items()})
        total = sum(demand[k] for k in TEAMS[:-1])
        by_station[station] = {
            "position": i,
            "one_active_slot_per_shift_minutes_over_target": regular,
            "mechanic_minutes": total,
            "qa_minutes": demand["QA"],
            "average_line_mechanic_active_slots_per_shift": round(total / (regular * len(LINES)), 3),
            "all_lines_mechanic_active_slots_per_shift": round(total / regular, 3),
            "minutes_and_counts": dict(demand),
        }
        full.update(demand)
    check((full["baseline"], full["rework"]) == (225000, 150000), "inventory")
    roles = {k: full[k] for k in (*TEAMS, *(team + "_rare" for team in TEAMS[:-1]))}
    mechanic = sum(full[k] for k in TEAMS[:-1])
    # Every measured phase on the three ordinary lines is admitted. The fleet
    # has just one source roster, even if those three lines receive all of it.
    ordinary = sorted(representatives.values())
    check(all(by_line[n]["dispositions"] == {"ADMITTED": 7500} for n in ordinary), "control holds")
    measured = sum(
        by_line[n]["positions"][st][team] for n in ordinary for st in STATIONS for team in TEAMS[:-1]
    )
    ceiling = result["capacity"]["supplied_calendar_through_last_shift"]["mechanic_upper_minutes"]
    check(measured > ceiling, "measured overload")
    result["measured_subset"] = {
        "lines": ordinary,
        "jobs": sum(by_line[n]["jobs"] for n in ordinary),
        "mechanic_minutes": measured,
        "entire_fleet_mechanic_ceiling_minutes": ceiling,
        "mechanic_minute_shortfall_even_if_all_other_lines_ignored": measured - ceiling,
    }
    result["staffing_projection"] = {
        "full_admissions": len(by_line),
        "sample_census_jobs": sum(m["jobs"] for m in by_line.values()),
        "weights": dict(mult),
        "per_position": by_station,
        "mechanic_minutes": mechanic,
        "qa_minutes": full["QA"],
        "team_minutes_and_rare_subset": roles,
    }
    for c in result["capacity"].values():
        upper = c["upper_person_minutes"]
        c["demand_minus_ceiling_minutes"] = {k: minutes - upper[k] for k, minutes in roles.items()}
        c["mechanic_minute_shortfall"] = max(0, mechanic - c["mechanic_upper_minutes"])
        c["mechanic_demand_to_capacity"] = round(mechanic / c["mechanic_upper_minutes"], 3)
        c["team_demand_to_capacity"] = {k: round(roles[k] / upper[k], 3) for k in roles}
    check(
        result["capacity"]["supplied_calendar_through_last_shift"]["mechanic_minute_shortfall"] > 0,
        "unexpected headroom",
    )


def main():
    limits()
    start, cpu = perf_counter_ns(), process_time_ns()
    result, cal = fleet_calendars()
    weighted(result, cal)
    result["calendar_trial_and_report_clock"] = {
        "wall_ns": perf_counter_ns() - start,
        "cpu_ns": process_time_ns() - cpu,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }
    (HERE / "report.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    for period, c in result["capacity"].items():
        print(
            period,
            c["mechanic_upper_minutes"],
            c["mechanic_minute_shortfall"],
            c["mechanic_demand_to_capacity"],
        )


if __name__ == "__main__":
    main()
