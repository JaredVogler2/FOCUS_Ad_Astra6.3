"""Inspection call board from accepted slots, persisted dispatch and qualification projections."""

from collections import Counter, defaultdict

from focus.codec import strict_loads
from focus.publication.dispatch import dispatch_max_age
from focus.web.envelope import reason
from focus.web.plan_views import _readiness

_KINDS = ("IP_QA", "FINAL_QA", "OTHER_BUYOFF")
_MISSING = ("UNKNOWN_LOCATION", "ALLOCATION_MISMATCH", "DUPLICATE_POSITION", "POSITION_INVALID")


def _competition(read, shifts, slots):
    """Report distinct whole-window qualifications, never inferred attendance or idle capacity."""
    bundles = {
        r["PhaseId"]: r["BundleId"]
        for r in read.stream(
            "SnapshotRoleDemand",
            "PhaseId BundleId BlockedReason",
            PhaseId=set(slots),
            RoleCode="INSPECTOR",
        )
        if not r["BlockedReason"] and r["BundleId"]
    }
    required = defaultdict(set)
    for phase, assignments in slots.items():
        for a in assignments:
            required[a["Team"], a["ShiftId"]].add(bundles.get(phase))
    pools = {
        (r["Team"], r["ShiftId"]): r
        for r in read.stream(
            "SnapshotPool",
            "PoolId Team ShiftId NExecutable CapExecutable EligibilityProjected UnknownAvailabilityCount",
            Team={team for team, _ in required},
            ShiftId=set(shifts),
        )
        if (r["Team"], r["ShiftId"]) in required
    }
    projected = {p["PoolId"] for p in pools.values() if p["EligibilityProjected"]}
    members = defaultdict(set)
    for m in read.stream("SnapshotPoolMember", "PoolId PersonId", PoolId=projected, IsExecutable=True):
        members[m["PoolId"]].add(m["PersonId"])
    decisions = defaultdict(dict)
    for q in read.stream(
        "SnapshotQualification",
        "PoolId PersonId BundleId Decision",
        PoolId=projected,
        BundleId=set(bundles.values()),
    ):
        if q["PersonId"] in members[q["PoolId"]]:
            decisions[q["PoolId"], q["BundleId"]][q["PersonId"]] = q["Decision"]

    people = defaultdict(set)
    partial = defaultdict(set)
    capacity = Counter()
    gaps = defaultdict(set)
    rows = []
    for key, needed in sorted(required.items()):
        team, shift = key
        pool = pools.get(key)
        if not pool:
            gaps[shift].add("QA_POOL_UNKNOWN")
            continue
        pid = pool["PoolId"]
        qualified = set()
        reason_code = None
        if not pool["EligibilityProjected"]:
            reason_code = "ELIGIBILITY_NOT_PROJECTED"
        elif len(members[pid]) != pool["NExecutable"]:
            reason_code = "POOL_MEMBERS_INCOMPLETE"
        elif None in needed:
            reason_code = "REQUIREMENTS_UNKNOWN"
        else:
            for bundle in needed:
                results = decisions[pid, bundle]
                if results.keys() != members[pid]:
                    reason_code = "QUALIFICATION_UNKNOWN"
                    break
                for person, decision in results.items():
                    if decision in ("QUALIFIED_WHOLE_WINDOW", "NO_REQUIREMENTS"):
                        qualified.add(person)
                    elif decision == "QUALIFIED_PART_WINDOW":
                        partial[shift].add(person)
        if reason_code:
            gaps[shift].add(reason_code)
        else:
            people[shift].update(qualified)
            capacity[shift] += min(pool["CapExecutable"], len(qualified))
        rows.append(
            {
                "team": team,
                "shift": shift,
                "roster": pool["NExecutable"],
                "cap": pool["CapExecutable"],
                "unknown_attendance": pool["UnknownAvailabilityCount"],
                "qualified_inspectors": None if reason_code else len(qualified),
                "eligibility_projected": pool["EligibilityProjected"],
                "reason": reason_code,
            }
        )

    competition = [
        {
            "shift": shift,
            "demand": minutes,
            "qualified_inspectors": None if gaps[shift] else len(people[shift]),
            "part_window_inspectors": None if gaps[shift] else len(partial[shift] - people[shift]),
            "qualified_activation_limit": None if gaps[shift] else capacity[shift],
            "reasons": sorted(gaps[shift]),
        }
        for shift, minutes in sorted(shifts.items())
    ]
    return rows, competition


def _priority(hold):
    # Compare dispatch rank within the same shift. The assignment order
    # remains a forecast until a current dispatch check confirms release.
    calls = hold["calls"]
    return (
        not any(c["dispatchable"] is True for c in calls),
        calls[0]["shift_id"] if calls else "~",
        min((c["rank"] for c in calls if c["rank"] is not None), default=float("inf")),
        calls[0]["start"] if calls else "~",
        hold["phase"] or hold["job"],
    )


def _quality(ctx, read):
    slots = defaultdict(list)
    shifts = Counter()
    jobs = set()
    assignments = read.rows(
        "PlanAssignment",
        "AssignmentId PhaseId JobId Team ShiftId StartUtc EndUtc ElapsedMinutes Soi",
        PhaseKind=_KINDS,
    )
    for a in assignments:
        shifts[a["ShiftId"]] += a["ElapsedMinutes"]
        slots[a["PhaseId"]].append(a)
        jobs.add(a["JobId"])
    checks = read.latest_checks(assignments)
    pools, competition = _competition(read, shifts, slots)
    outcomes = read.outcomes()
    now = ctx.services.clock.now()
    age = dispatch_max_age(ctx.services.policies.planning)
    holds = []
    totals = Counter()
    for p in read.inspection_phases(_KINDS, jobs):
        team = p["DemandTeam"]
        restricted = read.teams is not None and team not in read.teams
        calls = []
        for a in sorted(slots[p["PhaseId"]], key=lambda a: (a["StartUtc"], a["AssignmentId"])):
            readiness = _readiness(checks.get(a["AssignmentId"]), now, age)
            available = readiness["dispatchable"]
            state = (
                ("DISPATCHABLE" if available else "BLOCKED")
                if available is not None
                else ("STALE" if readiness["checked_at"] else "PROJECTED")
            )
            totals[state] += 1
            calls.append(
                {
                    "assignment_id": a["AssignmentId"],
                    "soi": a["Soi"],
                    "shift_id": a["ShiftId"],
                    "start": a["StartUtc"],
                    "end": a["EndUtc"],
                    "state": state,
                    **readiness,
                }
            )
        holds.append(
            {
                "job": p["JobId"],
                "phase": p["PhaseId"],
                "line": p["LineNumber"],
                "phase_kind": p["PhaseKind"],
                "buyoff": p["BuyoffKind"],
                "minutes": p["ElapsedMinutes"],
                "location_known": p["PhaseKind"] != "IP_QA" or p["HoldAfterWorkMinutes"] is not None,
                "after_work_minutes": p["HoldAfterWorkMinutes"],
                "scheduled": None if restricted else bool(calls),
                "inspector_pool": team,
                "calls": calls,
                "criticality": outcomes.get(p["LineNumber"], {}).get("CriticalityState"),
                "weight": outcomes.get(p["LineNumber"], {}).get("CriticalityDisplay"),
                "blocked_reasons": strict_loads(p["BlockedReasonsJson"])
                if p["BlockedReasonsJson"]
                else [],
            }
        )

    # No IP phase is created when a required hold has no verified location.
    # Keep the missing requirement visible without inventing a slot or minutes.
    for row in read.stream(
        "SnapshotJob",
        "JobId LineNumber IpHoldStatus Disposition",
        InProcessQaRequired=True,
        IpHoldStatus=_MISSING,
    ):
        if row["Disposition"] != "VERIFIED_COMPLETE":
            holds.append(
                {
                    "job": row["JobId"],
                    "phase": None,
                    "line": row["LineNumber"],
                    "phase_kind": "IP_QA",
                    "minutes": None,
                    "location_known": False,
                    "scheduled": False,
                    "inspector_pool": None,
                    "calls": [],
                    "criticality": outcomes.get(row["LineNumber"], {}).get("CriticalityState"),
                    "weight": outcomes.get(row["LineNumber"], {}).get("CriticalityDisplay"),
                    "blocked_reasons": ["IP_HOLD_" + row["IpHoldStatus"]],
                }
            )
    unscheduled = {h["job"] for h in holds if h["scheduled"] is False}
    reasons = {
        r["JobId"]: r["ReasonCode"]
        for r in read.stream("PlanJobDisposition", "JobId ReasonCode", JobId=unscheduled)
        if r["ReasonCode"]
    }
    for hold in holds:
        code = reasons.get(hold["job"])
        if hold["scheduled"] is False and code and code not in hold["blocked_reasons"]:
            hold["blocked_reasons"].append(code)
    holds.sort(key=_priority)
    known = Counter(h["scheduled"] for h in holds)
    messages = []
    if known[None]:
        messages.append(
            reason(
                "QA_SLOTS_RESTRICTED",
                "Inspector schedules are outside your team scope.",
                "Ask Quality for the current call board.",
            )
        )
    if totals["STALE"]:
        messages.append(
            reason(
                "DISPATCH_CHECK_STALE",
                "Some inspection checks have expired.",
                "Ask a team lead for a recheck.",
            )
        )
    if totals["PROJECTED"]:
        messages.append(
            reason(
                "DISPATCH_NOT_CHECKED",
                "Projected inspections depend on upstream work and a dispatch check.",
                "Confirm release with a team lead before starting.",
            )
        )
    if any(r["reasons"] for r in competition):
        messages.append(
            reason(
                "QUALIFICATION_UNKNOWN",
                "Inspector counts are unavailable for some shifts.",
                "Review the qualification horizon and roster.",
            )
        )
    return {
        "data": {
            "holds": holds,
            "demand_minutes_by_shift": dict(shifts) if not known[None] or shifts else None,
            "qa_pools": pools,
            "competition": competition,
            "counts": {
                "total": len(holds),
                "scheduled": None if known[None] else known[True],
                "blocked": None if known[None] else known[False],
                "unknown": known[None],
            },
            "call_counts": dict(totals),
        },
        "status": "stale"
        if totals["STALE"]
        else "unknown"
        if messages
        else "ready"
        if holds
        else "empty",
        "reasons": messages,
    }
