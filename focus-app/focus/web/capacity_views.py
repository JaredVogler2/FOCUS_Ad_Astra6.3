"""Scoped staffing, labor capacity and elapsed budgets for one published calendar date."""

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from heapq import nlargest

from focus.engine.ledger import counted_duty_kinds
from focus.web.serializers import _active


def _day(ctx, reader, params):
    if "date" in params:
        return params["date"]
    target = reader.binding.target_shift
    if target:
        return target[0].isoformat()
    shift, today = _active(ctx)
    return (shift.start_date if shift else today).isoformat()


def _roster(reader, day, shift):
    pools = {
        p["PoolId"]: p
        for p in reader.stream(
            "SnapshotPool",
            "PoolId Team ShiftId ShiftDate ShiftNumber NExecutable NForecast CapExecutable CapForecast "
            "UnknownAvailabilityCount EligibilityProjected",
            ShiftDate=day,
            ShiftNumber=shift,
        )
    }
    members = defaultdict(dict)
    for m in reader.stream(
        "SnapshotPoolMember",
        "PoolId PersonId AvailabilityBasis AdmittedPresence IsExecutable IsForecast RegularCapMinutes "
        "OtCapMinutes",
        PoolId=set(pools),
    ):
        members[m["PoolId"]][m["PersonId"]] = m
    return pools, members


def _capacities(ctx, reader, pools, members):
    """A duty activates its owner at most once. Count travel, waits and carry-in in labor time."""
    counted = counted_duty_kinds(ctx.services.policies.planning)
    executable = reader.binding.purpose == "EXECUTABLE"
    admitted = "IsExecutable" if executable else "IsForecast"
    owners = defaultdict(dict)
    rows = {}
    for pid, p in pools.items():
        owners[p["ShiftId"]].update(dict.fromkeys(members[pid], pid))
        minutes = [
            m["RegularCapMinutes"] + m["OtCapMinutes"] for m in members[pid].values() if m[admitted]
        ]
        cap = p["CapExecutable" if executable else "CapForecast"]
        rows[pid] = {
            "team": p["Team"],
            "shift": p["ShiftNumber"],
            "date": p["ShiftDate"],
            "cap": cap,
            "unknown_attendance": p["UnknownAvailabilityCount"],
            "planned_duty_minutes": 0,
            "nva_minutes": 0,
            "regular_nva_minutes": 0,
            "regular_non_nva_minutes": 0,
            "max_person_ot_minutes": 0,
            "ot_minutes": 0,
            "available_minutes": sum(minutes),
            "capacity_minutes": sum(nlargest(cap, minutes)),
        }
    activated = defaultdict(set)
    for shift, people in owners.items():
        overtime = Counter()
        # Never request another shift's duties for the same person.
        for duty in reader.stream(
            "PlanDuty",
            "PersonId Kind RegularMinutes OvertimeMinutes",
            ShiftId=shift,
            PersonId=set(people),
        ):
            person = duty["PersonId"]
            pid = people[person]
            row = rows[pid]
            minutes = duty["RegularMinutes"] + duty["OvertimeMinutes"]
            row["planned_duty_minutes"] += minutes
            row["ot_minutes"] += duty["OvertimeMinutes"]
            overtime[person] += duty["OvertimeMinutes"]
            row["max_person_ot_minutes"] = max(row["max_person_ot_minutes"], overtime[person])
            if duty["Kind"] in ("TRAVEL", "WAIT"):
                row["nva_minutes"] += minutes
                row["regular_nva_minutes"] += duty["RegularMinutes"]
            else:
                row["regular_non_nva_minutes"] += duty["RegularMinutes"]
            if duty["Kind"] in counted:
                activated[pid].add(person)
    for pid, row in rows.items():
        row["activated"] = len(activated[pid])
        # Utilization uses all admitted minutes. The activation-limited ceiling is separate.
        if available := row["available_minutes"]:
            ratio = Fraction(row["planned_duty_minutes"], available)
            row["utilization"] = {"num": ratio.numerator, "den": ratio.denominator}
        else:
            row["utilization"] = None
    return dict(sorted(rows.items(), key=lambda pair: (pair[1]["shift"], pair[1]["team"])))


def _demand(reader, pools):
    """A split phase consumes one set of slots per shift. Keep alternatives identifiable."""
    pool_for = {(p["ShiftId"], p["Team"]): key for key, p in pools.items()}
    shifts = defaultdict(set)
    for a in reader.stream(
        "PlanAssignment", "ShiftId PhaseId", ShiftId={p["ShiftId"] for p in pools.values()}
    ):
        shifts[a["PhaseId"]].add(a["ShiftId"])
    slots = defaultdict(Counter)
    for r in reader.stream(
        "SnapshotRoleDemand", "PhaseId DemandTeam BundleId CrewCount", PhaseId=set(shifts)
    ):
        if not r["BundleId"]:
            continue
        for shift in shifts[r["PhaseId"]]:
            if pid := pool_for.get((shift, r["DemandTeam"])):
                slots[r["BundleId"]][pid] += r["CrewCount"]
    options = {}
    groups = defaultdict(set)
    for opt in reader.stream(
        "SnapshotRequirementOption",
        "BundleId GroupOrdinal OptionOrdinal CertId",
        BundleId=set(slots),
    ):
        group = opt["BundleId"], opt["GroupOrdinal"]
        groups[group].add(opt["CertId"])
        options[(*group, opt["OptionOrdinal"])] = opt["CertId"]
    codes = {
        r["CertId"]: r["CertCode"]
        for r in reader.stream("SnapshotCertification", "CertId CertCode", CertId=set(options.values()))
    }
    demand = Counter()
    optional = Counter()
    for (bundle, _), certs in groups.items():
        for pid, n in slots[bundle].items():
            for cert in certs:
                demand[pid, cert] += n
                if len(certs) > 1:
                    optional[pid, cert] += n
    return demand, optional, slots, options, codes


def _skills(reader, pools, members):
    """Use the admitted whole-window reasons only. XP never confers a certification."""
    demand, optional, slots, options, codes = _demand(reader, pools)
    qualified = defaultdict(set)
    holdings = set()
    for q in reader.stream(
        "SnapshotQualificationReason",
        "PoolId PersonId BundleId GroupOrdinal OptionOrdinal HoldingId",
        PoolId={key for key, pool in pools.items() if pool["EligibilityProjected"]},
        BundleId=set(slots),
        Reason="VALID",
    ):
        pid, person, bundle = q["PoolId"], q["PersonId"], q["BundleId"]
        if pid not in slots[bundle] or not members[pid][person]["IsExecutable"]:
            continue
        cert = options[bundle, q["GroupOrdinal"], q["OptionOrdinal"]]
        qualified[pid, cert].add(person)
        holdings.add(q["HoldingId"])
    skills = []
    for (pid, cert), n in sorted(demand.items(), key=lambda item: codes[item[0][1]]):
        people = qualified[pid, cert] if pools[pid]["EligibilityProjected"] else None
        skills.append((pid, codes[cert], n, optional[pid, cert], people))
    return skills, holdings


def skill_gaps(ctx, reader):
    """Distinct qualified people, even when scheduled in several shifts on the same day."""
    pools, members = _roster(reader, _day(ctx, reader, {}), None)
    slots, alternatives = Counter(), Counter()
    people, expiring = defaultdict(set), defaultdict(set)
    skills, holdings = _skills(reader, pools, members)
    unknown = set()
    for _, code, demand, optional, qualified in skills:
        slots[code] += demand
        alternatives[code] += optional
        if qualified is None:
            unknown.add(code)
        else:
            people[code].update(qualified)
    now = ctx.services.clock.now()
    until = now + timedelta(days=30)
    certs = defaultdict(set)
    for h in reader.stream("SnapshotPersonHolding", "PersonId CertId ValidToUtc", HoldingId=holdings):
        if h["ValidToUtc"] and now < datetime.fromisoformat(h["ValidToUtc"]) <= until:
            certs[h["CertId"]].add(h["PersonId"])
    for r in reader.stream("SnapshotCertification", "CertId CertCode", CertId=set(certs)):
        expiring[r["CertCode"]].update(certs[r["CertId"]])
    return [
        {
            "cert": code,
            "demanded_slots": n,
            "alternative_slots": alternatives[code],
            "qualified_people": None if code in unknown else len(people[code]),
            "expiring_30d": None if code in unknown else len(expiring[code]),
        }
        for code, n in slots.items()
    ]


def _workforce(reader, pools, members, rows):
    absent, leave = Counter(), Counter()
    for exclusion in reader.stream("SnapshotPoolExclusion", "PoolId Reason", PoolId=set(pools)):
        (absent if exclusion["Reason"] == "ABSENT" else leave)[exclusion["PoolId"]] += 1
    for pid, row in rows.items():
        pool = pools[pid]
        row.update(
            n_executable=pool["NExecutable"],
            n_forecast=pool["NForecast"],
            cap_executable=pool["CapExecutable"],
            cap_forecast=pool["CapForecast"],
            present=sum(int(m["AdmittedPresence"]) for m in members[pid].values()),
            absent=absent[pid],
            leave=leave[pid],
            virtual_count=sum(m["AvailabilityBasis"] == "SYNTHETIC" for m in members[pid].values()),
            eligibility_projected=bool(pool["EligibilityProjected"]),
            skill_demand=[],
        )
    skills, _ = _skills(reader, pools, members)
    for pid, code, demand, optional, qualified in skills:
        rows[pid]["skill_demand"].append(
            {
                "cert": code,
                "demanded": demand,
                "alternative_slots": optional,
                "qualified": len(qualified) if qualified is not None else None,
            }
        )
    # Totals count memberships across selected shifts, not distinct people across days.
    measures = (
        "activated",
        "n_executable",
        "cap_executable",
        "n_forecast",
        "cap_forecast",
        "virtual_count",
        "unknown_attendance",
    )
    return {
        "pools": list(rows.values()),
        "skill_basis": "EXECUTABLE_WHOLE_SHIFT",
        "totals": {name: sum(row[name] for row in rows.values()) for name in measures},
    }


def _budget(reader, day, rows, params, after, limit):
    line = int(params["line"]) if "line" in params else None
    records, marker = reader.page(
        "SnapshotJob",
        "JobId Soi Team LineNumber CriticalFlowMinutes CrewDemand",
        "JobId",
        after,
        limit,
        LineNumber=line,
    )
    jobs = {
        j["JobId"]: {
            "job": j["JobId"],
            "soi": j["Soi"],
            "team": j["Team"],
            "line": j["LineNumber"],
            "flow_budget_minutes": j["CriticalFlowMinutes"],
            "crew_demand": j["CrewDemand"],
            "planned_elapsed": None,
            "crew": None,
        }
        for j in records
    }
    standard = defaultdict(Decimal)
    for a in reader.stream(
        "PlanAssignment",
        "Team ShiftNumber JobId PhaseKind StandardPersonMinutesDisplay ElapsedMinutes CrewSize",
        ShiftDate=day,
    ):
        standard[a["Team"], a["ShiftNumber"]] += Decimal(a["StandardPersonMinutesDisplay"])
        if a["PhaseKind"] == "WORK" and a["JobId"] in jobs:
            job = jobs[a["JobId"]]
            job["planned_elapsed"] = (job["planned_elapsed"] or 0) + a["ElapsedMinutes"]
            job["crew"] = max(job["crew"] or 0, a["CrewSize"])
    for row in rows.values():
        row["standard_person_minutes"] = str(standard[row["team"], row["shift"]])
    # Team totals include non-assignment duties and are deliberately independent of paging
    # or a line filter. No travel minutes are arbitrarily attributed to an aircraft.
    return {
        "team_shifts": list(rows.values()),
        "team_shift_scope": "ALL_SCOPED_LINES",
        "jobs": list(jobs.values()),
        "lines": reader.line_numbers(),
    }, marker


def capacity_view(ctx, reader, name, params, after, limit):
    day = _day(ctx, reader, params)
    pools, members = _roster(reader, day, params.get("shift"))
    rows = _capacities(ctx, reader, pools, members)
    marker = None
    if name == "get_capacity":
        data = {"pools": list(rows.values()), "unscheduled_reason_codes": reader.unscheduled_counts()}
    elif name == "get_workforce":
        data = _workforce(reader, pools, members, rows)
    elif name == "get_budget":
        data, marker = _budget(reader, day, rows, params, after, limit)
    else:
        raise ValueError("UNREGISTERED_VIEW")
    data["date"] = day
    return {
        "data": data,
        "next_key": marker,
        "status": "ready" if rows or data.get("jobs") else "empty",
    }
