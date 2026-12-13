"""Stage 26 plan-backed views. The display consumes persisted facts only."""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import get_args
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.codec import strict_loads
from focus.data.plan_reads import PlanReads
from focus.ids import IdentityError, PersonKey
from focus.money import display_decimal
from focus.performance import history, rollup
from focus.publication.dispatch import (
    RecordedActions,
    dispatch_max_age,
    ranked_actions,
)
from focus.publication.dispatch import recorded_readiness as _readiness
from focus.valuation.criticality import State
from focus.web.envelope import ApiError, reason
from focus.web.serializers import _active, _team

_EXEC = "EXECUTABLE"
_FC = "FORECAST"


def _missing():
    return ApiError("NOT_FOUND", "Resource not found.", 404)


def _shift(ctx, reader, params):
    target = reader.binding.target_shift
    # Before the new shift starts, the handover board shows the published
    # target. A delayed or missed publication must not freeze the date forever.
    active, day = _active(ctx)
    if active and (not target or (active.start_date, active.number) > target):
        target = (active.start_date, active.number)
    if target is None:
        target = (day, None)
    day = params.get("date", target[0].isoformat())
    number = params.get("shift", target[1])
    shift_id = f"{ctx.settings.site}:{day}:S{number}" if number is not None else None
    return day, number, shift_id


def _first(rows):
    return rows[0] if rows else None


def _restricted():
    return reason(
        "ECONOMICS_RESTRICTED",
        "Cost and rate details are restricted.",
        "Ask a manager for an authorized review.",
    )


def _visible(data, reader):
    return {"data": data, "reasons": [] if reader.economics else [_restricted()]}


def _summary(row):
    return {
        "assignment_id": row["AssignmentId"],
        "job": row["JobId"],
        "soi": row["Soi"],
        "phase_id": row["PhaseId"],
        "phase_kind": row["PhaseKind"],
        "line": row["LineNumber"],
        "team": row["Team"],
        "shift_id": row["ShiftId"],
        "start": row["StartUtc"],
        "end": row["EndUtc"],
        "commitment_outcome": row["CommitmentOutcome"],
        "crew_count": row["CrewSize"],
        "conditional": row["Conditional"],
        "conditional_reasons": row["ConditionalReasons"],
        "standard_minutes": row["StandardPersonMinutesDisplay"],
        "duration_basis": row["DurationBasis"],
    }


def _actions(ctx, reader, assignments, *, forecast=None, dispatch=True):
    crew = reader.crews(assignments)
    details = reader.job_details({a["JobId"] for a in assignments})
    checks = reader.latest_checks(assignments) if dispatch else {}
    states = forecast.outcomes() if forecast and forecast.snapshot_id == reader.snapshot_id else {}
    now = ctx.services.clock.now()
    age = dispatch_max_age(ctx.services.policies.planning)
    actions = []
    stale = missing = 0
    for row in assignments:
        aid = row["AssignmentId"]
        action = dict(
            _summary(row), crew=crew[aid], description=details.get(row["JobId"], {}).get("Description")
        )
        if dispatch:
            action.update(
                criticality=states.get(row["LineNumber"], {}).get("CriticalityState"),
                **_readiness(checks.get(aid), now, age),
            )
            if not action["checked_at"]:
                missing += 1
            elif action["dispatchable"] is None:
                stale += 1
        actions.append(action)
    reasons = []
    recheck = (
        "Recheck now."
        if ctx.identity.grants & {"manager", "team_lead"}
        else "Ask a team lead for a recheck."
    )
    if stale:
        reasons.append(
            reason(
                "DISPATCH_CHECK_STALE",
                "Some dispatch checks have expired.",
                recheck,
                {"actions": stale},
            )
        )
    if missing:
        reasons.append(
            reason(
                "DISPATCH_NOT_CHECKED",
                "Readiness has not been checked for every action.",
                recheck,
                {"actions": missing},
            )
        )
    return actions, {
        "status": "stale" if stale else "unknown" if missing else "ready",
        "reasons": reasons,
    }


def _proposals(ctx, reader, goal):
    if not goal:
        return None, [
            reason("NO_GOAL", "No frozen goal covers this team and shift.", "Review the plan.")
        ]
    now = ctx.services.clock.now()
    if now < goal["window_start"]:
        return [], [
            reason("SHIFT_NOT_STARTED", "The shift has not started.", "Check again at shift start.")
        ]
    if now >= goal["window_end"]:
        return [], [reason("SHIFT_ENDED", "The shift has ended.", "Choose the current shift.")]
    if reader.plan_id != goal["plan_id"]:
        return None, [
            reason("PLAN_NOT_OF_RECORD", "Another plan owns the goal.", "Review the shift book.")
        ]
    proposals = reader.proposals(goal["team"], goal["shift_id"])
    if proposals:
        return proposals, []
    return None, [
        reason(
            "NO_ADDITION_ASSESSMENT",
            "No emergency additions have been assessed.",
            "Request a dispatch check during the shift.",
        )
    ]


def _team_view(ctx, reader, forecast, params, *, lead):
    from focus.web.command_api import goal_of_record

    team = _team(ctx, params)
    day, number, shift_id = _shift(ctx, reader, params)
    if not shift_id:
        return {
            "data": {},
            "status": "unknown",
            "reasons": [reason("NO_CURRENT_SHIFT", "No shift is active.", "Choose a shift.")],
        }
    assignments = reader.assignments(team=team, shift_id=shift_id)
    actions, meta = _actions(ctx, reader, assignments, forecast=forecast, dispatch=lead)
    goal = goal_of_record(ctx, team, shift_id)
    if goal and isinstance(goal.get("b0"), dict):
        b = goal["b0"]
        goal = dict(goal, b0_display=str(display_decimal(Fraction(b["num"], b["den"]))))
    data = {
        "team": team,
        "date": day,
        "shift": number,
        "shift_id": shift_id,
        "goal": goal,
        "plan_id": reader.plan_id,
    }
    if lead:
        actions = list(
            ranked_actions(reader.plan_id, team, shift_id, RecordedActions(reader.plan_id, actions))
        )
        assessed = max(
            (a["checked_at"] for a in actions if a["checked_at"]),
            key=datetime.fromisoformat,
            default=None,
        )
        known = sum(a["dispatchable"] is not None for a in actions)
        allowed = sum(a["dispatchable"] is True for a in actions)
        proposals, proposal_reasons = _proposals(ctx, reader, goal)
        data.update(
            assessed_at=assessed,
            actions=actions,
            counts={
                "actions": len(actions),
                "dispatchable": allowed if known or not actions else None,
                "blocked": known - allowed if known or not actions else None,
                "unchecked": len(actions) - known,
            },
            proposals=proposals,
            proposal_reasons=proposal_reasons,
            commitment_outcomes=dict(
                Counter(a["commitment_outcome"] for a in actions if a["commitment_outcome"])
            ),
        )
    else:
        evaluation = history.canonical(ctx.services, team, shift_id)
        crew = {m["person_id"] for a in actions for m in a["crew"]}
        data.update(
            assignments=actions,
            crew_count=len(crew) if all(len(a["crew"]) == a["crew_count"] for a in actions) else None,
            evaluation=rollup.result_data(evaluation) if evaluation else None,
        )
    if not actions and not goal:
        meta.update(
            status="unknown",
            reasons=[
                reason(
                    "NO_PLAN_FOR_SHIFT",
                    "No executable assignments or frozen goal cover this shift.",
                    "Choose another shift or team.",
                )
            ],
        )
    return {"data": data, **meta}


def _shifts(reader, day):
    rows = reader.rows("SnapshotShift", "ShiftId StartUtc EndUtc ProtectedWindowsJson", ShiftDate=day)
    return [
        {
            "shift_id": s["ShiftId"],
            "start": s["StartUtc"],
            "end": s["EndUtc"],
            "protected": strict_loads(s["ProtectedWindowsJson"]) if s["ProtectedWindowsJson"] else None,
        }
        for s in sorted(rows, key=lambda s: s["StartUtc"])
    ]


def _certifications(reader, person_id, now, duties):
    """Summarize validity for upcoming duty windows without claiming job eligibility."""
    intervals = [
        (max(now, datetime.fromisoformat(r["start"])), datetime.fromisoformat(r["end"]))
        for r in duties
        if datetime.fromisoformat(r["end"]) > now
    ] or [(now, now + timedelta(microseconds=1))]
    revoked = defaultdict(list)
    for row in reader.rows(
        "SnapshotHoldingRevocation", "CertId RevokedAtUtc ReinstatedAtUtc", PersonId=person_id
    ):
        revoked[row["CertId"]].append(
            (
                datetime.fromisoformat(row["RevokedAtUtc"]),
                datetime.fromisoformat(row["ReinstatedAtUtc"]) if row["ReinstatedAtUtc"] else None,
            )
        )

    def readiness(h):
        if h["Status"] != "ACTIVE":
            return h["Status"]
        for start, end in intervals:
            if any(a < end and (b is None or b > start) for a, b in revoked[h["CertId"]]):
                return "REVOKED"
        if h["Validity"] == "UNKNOWN" or not h["ValidFromUtc"]:
            return "UNKNOWN"
        if datetime.fromisoformat(h["ValidFromUtc"]) > intervals[0][0]:
            return "NOT_YET_VALID"
        if h["ValidToUtc"]:
            expiry = datetime.fromisoformat(h["ValidToUtc"])
            if expiry < intervals[-1][1]:
                return "EXPIRED"
            if expiry <= intervals[-1][1] + timedelta(days=30):
                return "EXPIRING"
        return "VALID"

    holdings = reader.rows(
        "SnapshotPersonHolding",
        "HoldingId CertId ValidFromUtc ValidToUtc Status Validity RevokedAtUtc",
        PersonId=person_id,
    )
    codes = {
        r["CertId"]: r["CertCode"]
        for r in reader.rows(
            "SnapshotCertification", "CertId CertCode", CertId={h["CertId"] for h in holdings}
        )
    }
    return [
        {
            "cert_code": codes[h["CertId"]],
            "readiness": readiness(h),
            "assessed_at": intervals[0][0],
            "valid_from": h["ValidFromUtc"],
            "valid_to": h["ValidToUtc"],
            "status": h["Status"],
            "validity": h["Validity"],
            "revoked_at": h["RevokedAtUtc"],
        }
        for h in sorted(holdings, key=lambda row: (codes[row["CertId"]], row["HoldingId"]))
    ]


def _myday(ctx, reader, params):
    person = params.get("person") or ctx.identity.scope.person
    if not person:
        raise ApiError("PERSON_REQUIRED", "Choose a person.", 400)
    day, _, _ = _shift(ctx, reader, params)
    try:
        candidates = {PersonKey(person, ns).id for ns in ("BEMS", "fixture-demo")}
    except IdentityError:
        raise _missing() from None
    visible = reader.people(candidates)
    if len(visible) != 1 or person not in visible.values():
        raise _missing()
    pid = next(iter(visible))
    shifts = _shifts(reader, day)
    duties = reader.duties({pid}, {s["shift_id"] for s in shifts})
    assignments = reader.assignments(ids={d["AssignmentId"] for d in duties if d["AssignmentId"]})
    actions, meta = _actions(ctx, reader, assignments)
    by_id = {a["assignment_id"]: a for a in actions}
    upstream = defaultdict(set)
    for edge in reader.rows(
        "SnapshotEdge",
        "FromJobId ToJobId LineNumber",
        ToJobId={a["job"] for a in actions},
        IsHard=True,
        EdgeType=("FS", "SS", "FF", "SF"),
    ):
        if edge["FromJobId"] and edge["FromJobId"] != edge["ToJobId"]:
            upstream[edge["ToJobId"], edge["LineNumber"]].add(edge["FromJobId"])
    visible_jobs = {
        j["JobId"]: {"job_id": j["JobId"], "line": j["LineNumber"], "soi": j["Soi"]}
        for j in reader.rows(
            "SnapshotJob", "JobId LineNumber Soi", JobId=set().union(*upstream.values())
        )
    }
    now = ctx.services.clock.now()
    rows = []
    totals = dict.fromkeys(("work", "travel", "wait", "tool", "other", "carry_in", "ot"), 0)
    current = None
    for d in duties:
        action = by_id.get(d["AssignmentId"])
        if d["AssignmentId"] and not action:
            # An out-of-scope transfer must not expose the other team's work.
            continue
        totals[d["Kind"].lower()] += d["RegularMinutes"] + d["OvertimeMinutes"]
        totals["ot"] += d["OvertimeMinutes"]
        key = f"{reader.plan_id}:{pid}:{d['DutySeq']}"
        if datetime.fromisoformat(d["StartUtc"]) <= now < datetime.fromisoformat(d["EndUtc"]):
            current = key
        rows.append(
            {
                "duty_id": key,
                "seq": d["DutySeq"],
                "kind": d["Kind"],
                "start": d["StartUtc"],
                "end": d["EndUtc"],
                "line": action["line"] if action else d["ToLine"],
                "from_line": d["FromLine"],
                "to_line": d["ToLine"],
                "assignment": d["AssignmentId"],
                "job": action["job"] if action else None,
                "soi": action["soi"] if action else None,
                "description": action["description"] if action else None,
                "phase_kind": action["phase_kind"] if action else None,
                "phase_id": action["phase_id"] if action else None,
                "predecessors": [
                    visible_jobs[job]
                    for job in sorted(upstream[action["job"], action["line"]])
                    if job in visible_jobs and visible_jobs[job]["line"] == action["line"]
                ]
                if action
                else [],
                "crewmates": [m for m in action["crew"] if m["person_id"] != pid] if action else None,
                "regular_minutes": d["RegularMinutes"],
                "ot_minutes": d["OvertimeMinutes"],
                "readiness": {
                    k: action[k] for k in ("dispatchable", "checked_at", "reasons", "last_dispatchable")
                }
                if action
                else None,
            }
        )
    teams = reader.rows("SnapshotTeamAuthority", "EffectiveTeam", PersonId=pid)
    return {
        "data": {
            "person": person,
            "person_id": pid,
            "teams": sorted({t["EffectiveTeam"] for t in teams if t["EffectiveTeam"]}),
            "date": day,
            "duties": rows,
            "carry_in": [r for r in rows if r["kind"] == "CARRY_IN"],
            "totals_minutes": totals,
            "current_duty_id": current,
            "first_arrival": rows[0]["start"] if rows else None,
            "last_release": rows[-1]["end"] if rows else None,
            "certifications": _certifications(reader, pid, now, rows),
        },
        **meta,
    }


def _gantt(ctx, reader, params):
    day, _, _ = _shift(ctx, reader, params)
    team = _team(ctx, params)
    shifts = _shifts(reader, day)
    assignments = reader.assignments(team=team, day=day)
    crew = reader.crews(assignments)
    people = {m["person_id"]: m["display_name"] for group in crew.values() for m in group}
    by_id = {a["AssignmentId"]: a for a in assignments}
    rows = defaultdict(list)
    for d in reader.duties(set(people), {s["shift_id"] for s in shifts}):
        a = by_id.get(d["AssignmentId"])
        if d["AssignmentId"] and not a:
            continue
        rows[d["PersonId"]].append(
            {
                "kind": d["Kind"],
                "start": d["StartUtc"],
                "end": d["EndUtc"],
                "line": a["LineNumber"] if a else d["ToLine"],
                "phase_kind": a["PhaseKind"] if a else None,
                "soi": a["Soi"] if a else None,
                "conditional": a["Conditional"] if a else None,
                "ot": d["OvertimeMinutes"],
                "assignment_id": d["AssignmentId"],
            }
        )
    return {
        "data": {
            "date": day,
            "team": team,
            "purpose": reader.binding.purpose,
            "shifts": shifts,
            "people": [
                {"person_id": pid, "display_name": people[pid], "rows": r} for pid, r in rows.items()
            ],
        }
    }


def _forecast_for(reader, forecasts):
    """Do not join a new executable head to an older forecast on line alone."""
    if forecasts and forecasts.snapshot_id == reader.snapshot_id:
        return forecasts
    return None


def _completion(row):
    if not row:
        return None
    return {
        "finish_state": row["FinishState"],
        "finish_utc": row["FinishUtc"],
        "due_utc": row["DueUtc"],
        "minutes_late": row["MinutesLate"],
        "criticality_state": row["CriticalityState"],
    }


def _fleet(ctx, executable, forecast):
    reader = forecast or executable
    counts, finishing = reader.dispositions(ZoneInfo(site_timezone(ctx.services.policies.planning)))
    outcomes = reader.outcomes()
    states = Counter()
    rows = []
    for line, r in outcomes.items():
        states[r["FinishState"]] += 1
        rows.append(
            {
                "line": line,
                "model": r["MinorModel"],
                "customer": r["CustomerCode"],
                "open_jobs": r["OpenJobs"],
                "dispositions": dict(counts[line]),
                "cost_state": r["CostState"],
                "cost_reason": r["CostUnknownReason"],
                "controllable_cost_cents": r.get("ControllableCostCentsDisplay"),
                **_completion(r),
            }
        )
    remaining = sum(r["open_jobs"] for r in rows)
    burndown = []
    for day, n in sorted(finishing.items()):
        remaining -= n
        burndown.append({"day": day, "finishing": n, "remaining": remaining})
    totals = {
        "aircraft": len(rows),
        "jobs": sum(c.total() for c in counts.values()),
        "verified_complete": sum(c["VERIFIED_COMPLETE"] for c in counts.values()),
        "completion_known": states["KNOWN"],
        "completion_conditional": states["CONDITIONAL"],
        "completion_unknown": states["UNKNOWN"],
    }
    result = _visible(
        {
            "aircraft": rows,
            "totals": totals,
            "cutoff": reader.binding.cutoff_utc,
            "forecast_plan_id": forecast.plan_id if forecast else None,
            "executable_plan_id": executable.plan_id,
            "outcome_purpose": reader.binding.purpose,
            "economics_visible": reader.economics,
            "burndown": burndown,
            "jobs_without_release": remaining,
            "gaps": reader.gaps(),
        },
        reader,
    )
    if not forecast:
        result["status"] = "unknown"
        result["reasons"].append(
            reason(
                "NO_MATCHING_FORECAST",
                "Only executable outcomes are available for this data cut.",
                "Review the forecast publication.",
            )
        )
    return result


def _criticality(reader):
    states = dict.fromkeys(get_args(State), 0)
    lines = []
    highest = None
    known = 0
    for line, row in reader.outcomes().items():
        state = row["CriticalityState"]
        states[state] += 1
        if row["CriticalityDisplay"] is not None:
            known += 1
        cents = row.get("MarginalDayCostCentsDisplay")
        dollars = Decimal(cents) / 100 if cents is not None else None
        if dollars is not None and (highest is None or dollars > highest):
            highest = dollars
        lines.append(
            {
                "line": line,
                "state": state,
                "weight": row["CriticalityDisplay"],
                "cost_per_day_usd": str(dollars) if dollars is not None else None,
            }
        )
    return _visible(
        {
            "aircraft": len(lines),
            "known": known,
            "unknown": len(lines) - known,
            "highest_cost_per_day_usd": str(highest) if highest is not None else None,
            "states": states,
            "lines": lines,
        },
        reader,
    )


def _objective(readers):
    plans = dict.fromkeys((_EXEC, _FC))
    window = None
    for purpose, reader in readers.items():
        report = reader.report()
        if not report:
            continue
        objective = report.get("objective", {}).get(purpose)
        if objective:
            plans[purpose] = {"plan_id": reader.plan_id, **objective}
        if purpose == _EXEC:
            window = report.get("window")
    result = {"data": {"plans": plans, "window": window}}
    if any(plans[purpose] is None for purpose in readers):
        result.update(
            status="unknown",
            reasons=[
                reason(
                    "OBJECTIVE_REPORT_MISSING",
                    "The accepting run has no objective report.",
                    "Check the pipeline run for this plan.",
                )
            ],
        )
    return result


def _costs(row):
    if not row:
        return None
    return {
        "line": row["LineNumber"],
        "rate_authority": row.get("RateAuthority"),
        "daily_rate_cents": row.get("DailyRateCentsDisplay"),
        "due_utc": row["DueUtc"],
        "finish_utc": row["FinishUtc"],
        "minutes_late": row["MinutesLate"],
        "controllable_cents": row.get("ControllableCostCentsDisplay"),
        "unavoidable_cents": row.get("UnavoidableCostCentsDisplay"),
        "marginal_day_cents": row.get("MarginalDayCostCentsDisplay"),
        "cost_state": row["CostState"],
        "reason": row["CostUnknownReason"],
    }


def _economics(readers, primary):
    if not primary.economics:
        raise ApiError("FORBIDDEN", "This operation requires another grant.", 403)
    plans = dict.fromkeys((_EXEC, _FC))
    lines = []
    for purpose, reader in readers.items():
        totals = reader.candidate_totals()
        entries = []
        unknown = []
        displayed = Counter()
        for line, row in reader.outcomes().items():
            costs = _costs(row)
            entries.append(costs)
            if costs["cost_state"] == "UNKNOWN":
                unknown.append(line)
            else:
                bucket = "conditional" if costs["cost_state"] == "CONDITIONAL" else "known"
                displayed[bucket] += Decimal(costs["controllable_cents"]) + Decimal(
                    costs["unavoidable_cents"]
                )
        plans[purpose] = {
            "plan_id": reader.plan_id,
            "unknown_lines": unknown,
            "complete_fleet": not unknown,
            "known_total_cents": str(displayed["known"]) if "known" in displayed else None,
            "conditional_total_cents": str(displayed["conditional"])
            if "conditional" in displayed
            else None,
            "controllable_known_cents": totals["ControllableCostCentsDisplay"],
            "unavoidable_cents": totals["UnavoidableCostCentsDisplay"],
        }
        if reader is primary:
            lines = entries
    return {
        "data": {
            "plans": plans,
            "lines": lines,
            "purpose": primary.binding.purpose,
            "terms_note": "Known and conditional subtotals sum displayed line amounts. Candidate totals preserve the planner’s rounding. Unpriced outcomes are excluded.",
        }
    }


def _list_item(row, extra):
    return {
        "job_id": row["JobId"],
        "line": row["LineNumber"],
        "soi": row["Soi"],
        "team": row["Team"],
        "description": extra.get("Description"),
        "status": extra.get("StatusClass"),
        "admission": extra.get("Disposition"),
        "disposition": row["Disposition"],
        "reason_code": row["ReasonCode"],
        "release_utc": row["ReleaseUtc"],
    }


def _job_page(reader, params, after, limit):
    if after is not None and (len(after) != 1 or not isinstance(after[0], str)):
        raise ApiError("BAD_CURSOR", "The page token is invalid.", 400)
    rows, total, marker = reader.jobs(
        line=int(params["line"]) if "line" in params else None,
        team=params.get("team"),
        disposition=params["disposition"].upper() if "disposition" in params else None,
        after=after[0] if after else None,
        limit=limit,
    )
    extra = reader.job_details({r["JobId"] for r in rows})
    return {
        "data": {"total": total, "jobs": [_list_item(r, extra.get(r["JobId"], {})) for r in rows]},
        "next_key": marker,
    }


def _materials(reader, line, visible, job_id=None):
    releases = {}
    for row in reader.rows(
        "SnapshotReleaseMilestone",
        "MilestoneId ReleaseStatus ForecastFloorUtc ReadyAtUtc ReopenedAtUtc ScopeJobIdsJson ReasonCodesJson",
        LineNumber=line,
    ):
        affected = set(strict_loads(row["ScopeJobIdsJson"]))
        if (job_id and job_id not in affected) or (
            reader.teams is not None and not affected.intersection(visible)
        ):
            continue
        releases[row["MilestoneId"]] = {
            "id": row["MilestoneId"],
            "status": row["ReleaseStatus"],
            "forecast_floor_utc": row["ForecastFloorUtc"],
            "ready_at": row["ReadyAtUtc"],
            "reopened_at": row["ReopenedAtUtc"],
            "reasons": strict_loads(row["ReasonCodesJson"]),
        }
    parts = []
    for row in reader.rows(
        "SnapshotPartShortage",
        "RecordId ItemNumber UsedOnJobId ShortageStatus EcdDate EtaUtc ReceivedAtUtc ReleaseMilestoneId",
        LineNumber=line,
    ):
        if (
            (job_id or reader.teams is not None)
            and row["ReleaseMilestoneId"] not in releases
            and not (row["UsedOnJobId"] == job_id if job_id else row["UsedOnJobId"] in visible)
        ):
            continue
        parts.append(
            {
                "record_id": row["RecordId"],
                "item": row["ItemNumber"],
                "status": row["ShortageStatus"],
                "ecd": row["EcdDate"],
                "eta_utc": row["EtaUtc"],
                "received_at": row["ReceivedAtUtc"],
                "release_id": row["ReleaseMilestoneId"],
            }
        )
    return {
        "releases": [releases[k] for k in sorted(releases)],
        "shortages": sorted(parts, key=lambda p: p["record_id"]),
    }


def _station_loads(stations, station_by_job, cutoff):
    """Compare scheduled loads to this accepted cut, never to the current source head."""
    # The due proxy may have its own row ("744") alongside a job's exact
    # station key ("0744"). Only stations represented in scoped jobs belong here.
    facts = {s["StationText"]: s["EarliestUtc"] for s in stations if s["FactStatus"] == "ADMITTED"}
    counts = Counter(station_by_job.values())
    loads = []
    for station in sorted(counts, key=lambda key: (key is None, key)):
        earliest = facts.get(station) if station else None
        state = "LOAD_UNKNOWN"
        if earliest and cutoff is not None:
            state = "LOAD_REACHED" if datetime.fromisoformat(earliest) <= cutoff else "AWAITING_LOAD"
        loads.append(
            {
                "station": station,
                "released_jobs": counts[station],
                "earliest_utc": earliest,
                "state": state,
            }
        )
    return loads


def _aircraft(reader, forecast, line):
    current = reader.outcomes(line).get(line)
    if not current:
        raise _missing()
    projected = forecast.outcomes(line).get(line) if forecast else None
    chosen = projected or current
    census = _first(
        reader.rows(
            "SnapshotAircraft",
            "CensusJobs AdmittedOpenJobs VerifiedCompleteJobs BlockedJobs QuarantinedJobs ExcludedJobs "
            "CalendarMinDate CalendarMaxDate CalendarStatus Cs744UnloadDate",
            LineNumber=line,
        )
    )
    days = reader.rows("SnapshotCalendarDay", "DayStatus", LineNumber=line)
    stations = reader.rows(
        "SnapshotControlStationFact",
        "ControlStation StationText FactStatus EarliestUtc GateDate DueUtc IsDueStation",
        LineNumber=line,
    )
    cs = next((s for s in stations if s["IsDueStation"]), None)
    terms = (
        _first(
            reader.rows(
                "SnapshotAircraftEconomics",
                "DueBasis OperatorName SelectorType ReasonCodes",
                LineNumber=line,
            )
        )
        if reader.economics
        else None
    )
    page = _job_page(reader, {"line": line}, None, 100)
    # The due station and each job's own station are independent. Bind by
    # the scoped job identity so shared SOIs never cross aircraft.
    station_by_job = {
        r["JobId"]: r["ControlStation"]
        for r in reader.rows("SnapshotJob", "JobId ControlStation", LineNumber=line)
    }
    visible = station_by_job.keys()
    data = {
        "line": line,
        "customer": chosen["CustomerCode"],
        "model": chosen["MinorModel"],
        "census": None
        if not census
        else {
            "jobs": census["CensusJobs"],
            "admitted_open": census["AdmittedOpenJobs"],
            "verified_complete": census["VerifiedCompleteJobs"],
            "blocked": census["BlockedJobs"],
            "quarantined": census["QuarantinedJobs"],
            "excluded": census["ExcludedJobs"],
            "restricted": census["CensusJobs"] - page["data"]["total"],
        },
        "jobs": page["data"]["jobs"],
        "visible_jobs": page["data"]["total"],
        "cutoff": reader.binding.cutoff_utc,
        "station_loads": _station_loads(stations, station_by_job, reader.binding.cutoff_utc),
        "jobs_truncated": page["next_key"] is not None,
        "jobs_url": f"/api/v1/jobs?line={line}",
        "cs": None
        if not cs
        else {
            "station": cs["ControlStation"],
            "earliest": cs["EarliestUtc"],
            "gate": cs["GateDate"],
            "due": cs["DueUtc"],
        },
        "calendar": None
        if not census
        else {
            "min": census["CalendarMinDate"],
            "max": census["CalendarMaxDate"],
            "status": census["CalendarStatus"],
            "gaps": reader.calendar_gaps(line),
            "statuses": dict(Counter(d["DayStatus"] for d in days)),
        },
        "forecast_completion": _completion(projected),
        "executable_completion": _completion(current),
        "cost": _costs(chosen) if reader.economics else None,
        "economics": {
            "rate_authority": chosen.get("RateAuthority"),
            "rate_cents": chosen.get("DailyRateCentsDisplay"),
            "due_basis": terms["DueBasis"] if terms else None,
            "operator": terms["OperatorName"] if terms else None,
            "selector": terms["SelectorType"] if terms else None,
            "reason": terms["ReasonCodes"] if terms else None,
        },
        "shortages": _materials(reader, line, visible)["shortages"],
        "timeline": [
            {**_summary(a), "station": station_by_job.get(a["JobId"])}
            for a in (forecast or reader).assignments(line=line)
        ],
        "timeline_purpose": (forecast or reader).binding.purpose,
        "completion_history": reader.completion_history(line),
    }
    return _visible(data, reader)


def _requirement(reader, job):
    record = _first(reader.rows("SnapshotJobRequirement", "CensusState BundleId Basis", JobId=job))
    if record is None:
        return None
    groups = None
    if record["BundleId"]:
        options = reader.rows(
            "SnapshotRequirementOption",
            "GroupOrdinal OptionOrdinal CertId",
            BundleId=record["BundleId"],
        )
        codes = {
            r["CertId"]: r["CertCode"]
            for r in reader.rows(
                "SnapshotCertification", "CertId CertCode", CertId={o["CertId"] for o in options}
            )
        }
        grouped = defaultdict(list)
        for o in sorted(options, key=lambda r: (r["GroupOrdinal"], r["OptionOrdinal"])):
            grouped[o["GroupOrdinal"]].append(codes[o["CertId"]])
        groups = [{"ordinal": k, "options": v} for k, v in grouped.items()]
    return {"census_state": record["CensusState"], "basis": record["Basis"], "groups": groups}


def _job(reader, job):
    row = _first(
        reader.rows(
            "PlanJobDisposition",
            "JobId LineNumber Soi Team Disposition ReasonCode ReleaseUtc",
            JobId=job,
        )
    )
    if not row:
        raise _missing()
    source = _first(
        reader.rows(
            "SnapshotJob",
            "Description StatusClass Disposition ActualStartUtc ActualCompleteUtc PerformedElapsedMinutes RemainingElapsedMinutes "
            "ScheduledElapsedMinutes DurationBasis CrewDemand DurationStatisticId FinalQaRequired InProcessQaRequired "
            "IpHoldStatus OtherBuyoffsJson IsRework",
            JobId=job,
        )
    )
    if not source:
        raise _missing()
    stats = (
        _first(
            reader.rows(
                "SnapshotDurationStatistic",
                "AdmittedCount SelectedStatistic",
                StatisticId=source["DurationStatisticId"],
            )
        )
        if source["DurationStatisticId"]
        else None
    )
    phases = reader.rows(
        "SnapshotPhase",
        "PhaseId PhaseKind SequenceInJob Status ElapsedMinutes CrewDemand RoleCode BlockedReasonsJson",
        JobId=job,
    )
    item = _list_item(row, source)
    item.update(is_rework=source["IsRework"])
    return {
        "data": {
            "job": item,
            "phases": [
                {
                    "phase_id": r["PhaseId"],
                    "kind": r["PhaseKind"],
                    "seq": r["SequenceInJob"],
                    "status": r["Status"],
                    "elapsed": r["ElapsedMinutes"],
                    "crew_demand": r["CrewDemand"],
                    "role": r["RoleCode"],
                    "reasons": strict_loads(r["BlockedReasonsJson"])
                    if r["BlockedReasonsJson"]
                    else None,
                }
                for r in sorted(phases, key=lambda r: (r["SequenceInJob"], r["PhaseId"]))
            ],
            **reader.job_edges(job),
            **_materials(reader, row["LineNumber"], {job}, job),
            "inspection": {
                "final_required": source["FinalQaRequired"],
                "in_process_required": source["InProcessQaRequired"],
                "hold": source["IpHoldStatus"],
                "other_buyoffs": strict_loads(source["OtherBuyoffsJson"])
                if source["OtherBuyoffsJson"]
                else None,
            },
            "duration": {
                "basis": source["DurationBasis"],
                "statistic": stats["SelectedStatistic"] if stats else None,
                "n": stats["AdmittedCount"] if stats else None,
                "elapsed": source["ScheduledElapsedMinutes"],
                "crew_demand": source["CrewDemand"],
            },
            "actual": {
                "start": source["ActualStartUtc"],
                "complete": source["ActualCompleteUtc"],
                "performed_elapsed": source["PerformedElapsedMinutes"],
                "remaining_elapsed": source["RemainingElapsedMinutes"],
            },
            "requirement": _requirement(reader, job),
            "plan_outcome": {k: item[k] for k in ("disposition", "reason_code", "release_utc")},
            "assignments": [_summary(a) for a in reader.assignments(job_id=job)],
        }
    }


def plan_view(ctx, op, params, *, plan_id, after, limit, bindings):
    """Only verified bindings from the shared API guard enter these reads."""
    from focus.web.read_model_guard import read_models_for

    teams = None if ctx.identity.scope.all_teams else ctx.identity.scope.teams
    economics = bool(ctx.identity.grants & {"manager", "scenario_planner"})
    store = read_models_for(ctx).store
    with ExitStack() as stack:
        reads = {
            p: stack.enter_context(PlanReads(store, ctx.scope_key, b, teams, economics=economics))
            for p, b in bindings.items()
        }
        reader = next(r for r in reads.values() if r.plan_id == plan_id)
        forecast = _forecast_for(reader, reads.get(_FC))
        match op.name:
            case "get_team_lead" | "get_shiftbook":
                return _team_view(ctx, reader, forecast, params, lead=op.name == "get_team_lead")
            case "get_myday":
                return _myday(ctx, reader, params)
            case "get_gantt":
                return _gantt(ctx, reader, params)
            case "get_fleet":
                return _fleet(ctx, reader, forecast)
            case "get_aircraft":
                return _aircraft(reader, forecast, int(params["line"]))
            case "list_jobs":
                return _job_page(reader, params, after, limit)
            case "get_job":
                return _job(reader, params["job_id"])
            case "get_economics":
                return _economics(reads, forecast or reader)
            case "get_criticality":
                return _criticality(reader)
            case "get_objective":
                return _objective(reads)
            case _:
                raise ApiError("NOT_FOUND", "Unknown read operation.", 404)
