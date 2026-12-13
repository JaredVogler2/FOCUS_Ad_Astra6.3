"""Support teams work against the same immutable plan and scoped projections as leads."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from heapq import nsmallest

from focus.codec import strict_loads
from focus.data.command_reads import CommandReads
from focus.data.dashboard_reads import DashboardReads, SupportReads
from focus.performance import history, rollup
from focus.web import recognition_api
from focus.web.command_api import goal_of_record
from focus.web.envelope import ApiError, reason
from focus.web.quality_view import _quality
from focus.web.security import BROAD_GRANTS
from focus.web.serializers import _team


def _missing():
    raise ApiError("NOT_FOUND", "Resource not found.", 404)


def _unknown(code, message, action):
    return {"status": "unknown", "data": {}, "reasons": [reason(code, message, action)]}


def _paged(label, page, **other):
    rows, marker = page
    return {"data": {label: rows, **other}, "next_key": marker, "status": "ready" if rows else "empty"}


def _line(params):
    return int(params["line"]) if "line" in params else None


def _supply_order(row, outcomes):
    # Use only published criticality, never compute a new price or predict savings.
    state = outcomes.get(row["LineNumber"], {})
    weight = state.get("CriticalityDisplay")
    return (
        row["ShortageStatus"] == "RECEIVED",
        weight is None,
        -(int(Decimal(str(weight)) * 1_000_000) if weight is not None else 0),
        state.get("DueUtc") or "~",
        row["RecordId"],
    )


def _flow(read, records, impacted, limit):
    # A shortage gates the used-on/ancestor chain. A hard successor need not
    # name the part at all. Restrict each traversal to visible jobs on one line.
    by_line = defaultdict(list)
    for p in records:
        link = p["ReleaseMilestoneId"]
        if link in impacted and p["ShortageStatus"] != "RECEIVED":
            by_line[p["LineNumber"]].append(link)
    result = {}
    for line, links in by_line.items():
        open_jobs = {
            r["JobId"]: r
            for r in read.stream(
                "PlanJobDisposition",
                "JobId Soi Team Disposition ReasonCode",
                LineNumber=line,
                Disposition=("BLOCKED", "DEFERRED", "SCHEDULED", "CONDITIONAL", "QUARANTINED"),
            )
        }
        if not open_jobs:
            continue
        network = defaultdict(set)
        for edge in read.stream(
            "SnapshotEdge",
            "FromJobId ToJobId",
            LineNumber=line,
            IsHard=True,
            EdgeType=("FS", "SS", "FF", "SF"),
            **(
                {"FromJobId": set(open_jobs), "ToJobId": set(open_jobs)}
                if read.teams is not None
                else {}
            ),
        ):
            a, b = edge["FromJobId"], edge["ToJobId"]
            if a != b and a in open_jobs and b in open_jobs:
                network[a].add(b)
        for link in links:
            seeds = impacted[link] & open_jobs.keys()
            seen, stack = set(seeds), list(seeds)
            while stack:
                for job in network.get(stack.pop(), ()):
                    if job not in seen:
                        seen.add(job)
                        stack.append(job)
            blocked = {job for job in seen if open_jobs[job]["Disposition"] in ("BLOCKED", "DEFERRED")}
            keys = nsmallest(limit, seen, key=lambda job: (job not in blocked, job not in seeds, job))
            result[link] = {
                "descendants": nsmallest(limit, seen - seeds),
                "blocked_jobs": nsmallest(limit, blocked),
                "affected_count": len(seen),
                "descendant_count": len(seen - seeds),
                "blocked_count": len(blocked),
                "blocked_descendants": len(blocked - seeds),
                "details_truncated": len(seen) > limit,
                "affected": [
                    {
                        "job": job,
                        "soi": open_jobs[job]["Soi"],
                        "team": open_jobs[job]["Team"],
                        "disposition": open_jobs[job]["Disposition"],
                        "reason": open_jobs[job]["ReasonCode"],
                        "direct_gate": job in seeds,
                    }
                    for job in keys
                ],
            }
    return result


def _parts(read, params, after, limit, outcome_reader, ctx):
    from zoneinfo import ZoneInfo

    from focus.calendar import site_timezone

    today = (
        ctx.services.clock.now()
        .astimezone(ZoneInfo(site_timezone(ctx.services.policies.planning)))
        .date()
    )
    line = _line(params)
    cols = (
        "RecordId LineNumber ItemNumber UsedOnJobId RootJobId ShortageStatus EcdDate EtaUtc "
        "ReleaseMilestoneId SourceReasonCode ScopeJobCount ReceivedAtUtc ReopenedAtUtc"
    )
    outcomes = outcome_reader.outcomes(line)

    def order(p):
        return _supply_order(p, outcomes)

    candidates = read.stream("SnapshotPartShortage", cols, LineNumber=line)
    page = nsmallest(
        limit + 1, (r for r in candidates if not after or order(r) > tuple(after)), key=order
    )
    marker = list(order(page[limit - 1])) if len(page) > limit else None
    page = page[:limit]
    by_status = read.shortage_counts(line)
    links = {p["ReleaseMilestoneId"] for p in page if p["ReleaseMilestoneId"]}
    milestones = {
        m["MilestoneId"]: m
        for m in read.rows(
            "SnapshotReleaseMilestone",
            "MilestoneId LineNumber ReleaseStatus ForecastFloorUtc ScopeJobIdsJson",
            MilestoneId=links,
        )
    }
    impacted = {key: set(strict_loads(m["ScopeJobIdsJson"])) for key, m in milestones.items()}
    visible = {
        (r["LineNumber"], r["JobId"]): r["Soi"]
        for r in read.stream(
            "PlanJobDisposition",
            "JobId LineNumber Soi",
            JobId={p[k] for p in page for k in ("UsedOnJobId", "RootJobId") if p[k]},
        )
    }
    flow = _flow(read, page, impacted, min(50, limit))
    rows = []
    for p in page:
        number = p["LineNumber"]
        link = p["ReleaseMilestoneId"]
        m = milestones.get(link, {})
        status = p["ShortageStatus"]
        if status == "UNRESOLVED_USED_ON":
            receipt = (
                "REOPENED"
                if p["ReopenedAtUtc"]
                else (
                    "RECEIVED"
                    if p["ReceivedAtUtc"]
                    else ("ETA_CONDITIONAL" if p["EcdDate"] or p["EtaUtc"] else "UNKNOWN")
                )
            )
        else:
            receipt = {"LINKED": "ETA_CONDITIONAL", "UNKNOWN_ECD": "UNKNOWN"}.get(status, status)
        outcome = outcomes.get(number, {})
        unknown = not m or m["LineNumber"] != number or (read.teams is not None and link not in flow)
        impact = flow.get(link)
        if not impact:
            impact = {
                "descendants": None if unknown else [],
                "blocked_jobs": None if unknown else [],
                "affected": None if unknown else [],
                "affected_count": None if unknown else 0,
                "descendant_count": None if unknown else 0,
                "blocked_count": None if unknown else 0,
                "blocked_descendants": None if unknown else 0,
                "details_truncated": None if unknown else False,
            }
        rows.append(
            {
                "record_id": str(p["RecordId"]),
                "line": number,
                "item": p["ItemNumber"],
                "used_on": p["UsedOnJobId"] if (number, p["UsedOnJobId"]) in visible else None,
                "root_job": p["RootJobId"] if (number, p["RootJobId"]) in visible else None,
                "used_on_soi": visible.get((number, p["UsedOnJobId"])),
                "root_soi": visible.get((number, p["RootJobId"])),
                "ecd": p["EcdDate"],
                "ecd_passed": date.fromisoformat(p["EcdDate"]) < today and receipt != "RECEIVED"
                if p["EcdDate"]
                else None,
                "eta_utc": p["EtaUtc"],
                "receipt_status": receipt,
                "shortage_status": status,
                "forecast_floor_utc": m.get("ForecastFloorUtc"),
                "release_status": m.get("ReleaseStatus"),
                "source_reason": p["SourceReasonCode"],
                **impact,
                "criticality": outcome.get("CriticalityState"),
                "weight": outcome.get("CriticalityDisplay"),
                "due_utc": outcome.get("DueUtc"),
                "cost_state": outcome.get("CostState"),
                "aircraft_controllable_cents": outcome.get("ControllableCostCentsDisplay")
                if read.economics
                else None,
            }
        )
    result = _paged(
        "shortages",
        (rows, marker),
        by_status=by_status,
        total=sum(by_status.values()),
        scope_limited=read.teams is not None,
        outcome_plan_id=outcome_reader.plan_id,
    )
    if not read.economics:
        result["reasons"] = [
            reason(
                "ECONOMICS_RESTRICTED",
                "Aircraft cost is restricted.",
                "Request an authorized economics review.",
            )
        ]
    return result


def _standards(read, params, after, limit):
    rows, marker = read.page(
        "SnapshotJob",
        "JobId LineNumber Soi DurationBasis ScheduledElapsedMinutes "
        "DurationStatisticId CrewDemand FirstReasonCode Team Revision SourceEvidenceRef Disposition",
        "JobId",
        after,
        limit,
        LineNumber=_line(params),
        Soi=params.get("soi"),
    )
    demands = {
        r["JobId"]: r
        for r in read.rows(
            "SnapshotJobRequirement",
            "JobId CensusState BundleId PositiveRowsDropped",
            JobId={r["JobId"] for r in rows},
        )
    }
    stats = {
        r["StatisticId"]: r
        for r in read.stream(
            "SnapshotDurationStatistic",
            "StatisticId SelectedStatistic AdmittedCount SampleStartUtc SampleEndUtc Sufficient Stale",
            StatisticId={r["DurationStatisticId"] for r in rows if r["DurationStatisticId"]},
        )
    }
    options = read.rows(
        "SnapshotRequirementOption",
        "BundleId GroupOrdinal OptionOrdinal CertId",
        BundleId={d["BundleId"] for d in demands.values() if d["BundleId"]},
    )
    codes = {
        r["CertId"]: r["CertCode"]
        for r in read.stream(
            "SnapshotCertification", "CertId CertCode", CertId={o["CertId"] for o in options}
        )
    }
    bundles = defaultdict(lambda: defaultdict(list))
    for opt in sorted(options, key=lambda r: (r["GroupOrdinal"], r["OptionOrdinal"])):
        bundles[opt["BundleId"]][opt["GroupOrdinal"]].append(codes[opt["CertId"]])
    durations, requirements, queue = [], [], []
    for r in rows:
        job = r["JobId"]
        req = demands.get(job, {})
        stat = stats.get(r["DurationStatisticId"], {})
        durations.append(
            {
                "job": job,
                "line": r["LineNumber"],
                "soi": r["Soi"],
                "team": r["Team"],
                "basis": r["DurationBasis"],
                "elapsed": r["ScheduledElapsedMinutes"],
                "statistic_id": r["DurationStatisticId"],
                "statistic": stat.get("SelectedStatistic"),
                "n": stat.get("AdmittedCount"),
                "sample_start_utc": stat.get("SampleStartUtc"),
                "sample_end_utc": stat.get("SampleEndUtc"),
                "revision": r["Revision"],
                "crew_demand": r["CrewDemand"],
            }
        )
        requirements.append(
            {
                "job": job,
                "census_state": req.get("CensusState"),
                "bundle_id": req.get("BundleId"),
                "groups": [
                    {"ordinal": k, "options": values} for k, values in bundles[req["BundleId"]].items()
                ]
                if req.get("BundleId")
                else None,
            }
        )
        causes = []
        if r["ScheduledElapsedMinutes"] is None:
            causes.append("DURATION_UNKNOWN")
        if stat.get("Sufficient") is False:
            causes.append("INSUFFICIENT_SAMPLE")
        if stat.get("Stale"):
            causes.append("STALE_DURATION")
        if not req or "UNKNOWN" in req["CensusState"] or req["PositiveRowsDropped"]:
            causes.append("REQUIREMENT_UNRESOLVED")
        if r["FirstReasonCode"]:
            causes.append(r["FirstReasonCode"])
        if causes and r["Disposition"] != "VERIFIED_COMPLETE":
            queue.append(
                {
                    "job": job,
                    "line": r["LineNumber"],
                    "soi": r["Soi"],
                    "reasons": causes,
                    "provenance": r["SourceEvidenceRef"],
                }
            )
    inference = Counter()
    for a in read.stream(
        "SnapshotTeamAuthority",
        "EffectiveTeam InferenceBasis InferenceIsTie ReviewReason EffectiveBasis",
    ):
        key = (
            a["EffectiveTeam"],
            a["InferenceBasis"],
            a["InferenceIsTie"],
            a["ReviewReason"],
            a["EffectiveBasis"],
        )
        inference[key] += 1
    groups = []
    for (team, basis, tie, review, source), count in sorted(inference.items(), key=lambda p: str(p[0])):
        groups.append(
            {
                "team": team,
                "basis": basis,
                "tie": tie,
                "review": review,
                "count": count,
                "effective_basis": source,
            }
        )
        if tie or review:
            # A roster inference is not a job. Keep this separate from
            # job-bound standard proposals and omit personal identifiers.
            queue.append(
                {
                    "kind": "TEAM_AUTHORITY",
                    "team": team,
                    "count": count,
                    "basis": basis,
                    "reasons": [review or "TIE"],
                    "provenance": "SnapshotTeamAuthority · " + read.snapshot_id,
                }
            )
    return {
        "data": {
            "durations": durations,
            "requirements": requirements,
            "review_queue": queue,
            "inference": groups,
            "lines": sorted({r["LineNumber"] for r in rows}),
        },
        "next_key": marker,
    }


def _turnover(ctx, read, params):
    from focus.web.plan_views import _shift, _summary

    team = _team(ctx, params)
    day, number, sid = _shift(ctx, read, params)
    if not sid:
        return _unknown("NO_CURRENT_SHIFT", "There is no active shift.", "Select a shift.")
    next_day = date.fromisoformat(day) + timedelta(days=int(number == 3))
    next_shift = f"{ctx.settings.site}:{next_day}:S{number % 3 + 1}"
    goal = goal_of_record(ctx, team, sid)
    evaluation = history.canonical(ctx.services, team, sid)
    groups = CommandReads(read.store, read.scope, read.teams).claim_summaries(
        sid, team, ctx.services.clock.now()
    )
    pending = []
    for group in groups:
        decided = {k for d in group["decisions"] for k in d["claim_ids"]}
        replaced = {c["supersedes"] for c in group["claims"]}
        pending.extend(c for c in group["claims"] if c["claim_id"] not in decided | replaced)
    actions = read.assignments(team=team, shift_id=next_shift)
    units = goal["units"] if goal else None
    unresolved = None
    if evaluation:
        details = history.evidence(ctx.services, evaluation)
        if details and details.get("shift"):
            unresolved = [
                j["unit_id"] for j in details["shift"]["jobs"] if j["outcome"] in ("missed", "open")
            ]
    open_ids = set(unresolved or ())
    pool_ids = {p["PoolId"] for p in read.rows("SnapshotPool", "PoolId", Team=team, ShiftId=next_shift)}
    people = {r["PersonId"] for r in read.rows("SnapshotPoolMember", "PersonId", PoolId=pool_ids)}
    carry = read.rows(
        "PlanDuty", "DutySeq StartUtc EndUtc", PersonId=people, ShiftId=next_shift, Kind="CARRY_IN"
    )
    return {
        "data": {
            "team": team,
            "shift_id": sid,
            "next_shift_id": next_shift,
            "goal_id": goal["goal_id"] if goal else None,
            "evaluation": rollup.result_data(evaluation) if evaluation else None,
            "open_units": unresolved,
            "open_work": [u for u in units if u["unit_id"] in open_ids]
            if units is not None and unresolved is not None
            else None,
            "pending_claims": pending,
            "next_shift_actions": [_summary(a) for a in actions],
            "open_quality_holds": [
                u
                for u in units
                if u["phase_kind"] in ("FINAL_QA", "IP_QA", "OTHER_BUYOFF") and u["unit_id"] in open_ids
            ]
            if units is not None and unresolved is not None
            else None,
            "carry_in_next_shift": carry,
        }
    }


def _commitments(repo, read):
    visible = (
        None if read.teams is None else {r["JobId"] for r in read.stream("PlanJobDisposition", "JobId")}
    )
    fields = "JobId LineNumber DayOffset Outcome Attempt1Result Attempt2Result Reason Ordinal"
    tasks = [
        {
            "plan_id": read.plan_id,
            "line": t["LineNumber"],
            "job": t["JobId"],
            "day_offset": t["DayOffset"],
            "outcome": t["Outcome"],
            "attempt1": t["Attempt1Result"],
            "attempt2": t["Attempt2Result"],
            "reason": t["Reason"],
        }
        for t in sorted(
            read.rows("CommitmentResult", fields, JobId=visible), key=lambda t: t["Ordinal"]
        )
    ]
    return {
        "data": {
            "delivery": repo.delivery(),
            "tasks": tasks,
            "task_outcomes": dict(Counter(t["outcome"] for t in tasks)),
        }
    }


def support_view(ctx, name, params, bindings, after, limit):
    from focus.web.read_model_guard import read_models_for

    reader = read_models_for(ctx)
    if reader.store is None:
        return _unknown(
            "NO_SOURCE_RUN", "There is no published source.", "Check the pre-shift pipeline."
        )
    teams = None if ctx.identity.scope.all_teams else ctx.identity.scope.teams
    repo = DashboardReads(reader.store, ctx.scope_key, teams)
    binding = next(iter(bindings.values()), None)
    if name == "get_plan":
        data = repo.plan_header(binding)
        target = binding.target_shift
        data["planned_for_shift"] = f"{ctx.settings.site}:{target[0]}:S{target[1]}" if target else None
        return {"data": data}
    if name == "list_pipeline_runs":
        return _paged("runs", repo.pipeline_runs(ctx.settings.site, after, limit))
    if name == "list_source_runs":
        return _paged("runs", repo.source_runs(after, limit))
    if name == "list_readiness_gaps":
        params = dict(params)
        run_id = params.pop("source_run_id", None)
        if not run_id:
            head = reader.heads(ctx.scope_key).source
            if not head:
                return _unknown(
                    "NO_SOURCE_RUN", "No source data is available.", "Check the pre-shift pipeline."
                )
            run_id = head.run_id
        response = repo.gaps(
            run_id, params, after, limit, details=bool(ctx.identity.grants & BROAD_GRANTS)
        )
        return response if response else _missing()
    if name == "get_history":
        return repo.history_summary(after, limit)
    if name == "get_twin":
        twin = repo.twin(binding, params)
        if not twin:
            return _unknown(
                "TWIN_NOT_BUILT", "No twin is available for this plan.", "Check the twin worker."
            )
        if not twin["reconciliation"]["ok"]:
            return {
                "status": "blocked",
                "data": twin,
                "reasons": [
                    reason(
                        "TWIN_NOT_RECONCILED",
                        "Twin counts disagree.",
                        "Review the reconciliation checks.",
                    )
                ],
            }
        return {"data": twin}
    if name in ("get_scenario", "list_scenarios"):
        from focus.web.input_contract import SCENARIO_FIELDS

        rows = repo.scenarios(
            ctx.subject, params.get("scenario_id"), allow_all="manager" in ctx.identity.grants
        )
        if name == "get_scenario":
            if not rows:
                _missing()
            return {
                "data": {
                    **rows[0],
                    "capability": "SCENARIO_ONLY",
                    "changes": None,
                    "comparison": None,
                    "baseline_valid": None,
                    "scenario_valid": None,
                    "notes": None,
                }
            }
        return {
            "data": {"scenarios": rows, "inputs": SCENARIO_FIELDS},
            "status": "ready" if rows else "empty",
        }
    if name == "get_explanation":
        item = repo.explanation(params["explanation_id"])
        if not item:
            _missing()
        from focus.web.read_model_guard import bind_plan

        owner = bind_plan(ctx, plan_id=item["plan_id"])
        if owner.status != "ready":
            return {
                "status": owner.status,
                "data": {},
                "reasons": [
                    reason(owner.reason, "Plan unavailable.", "Verify the explanation's accepted plan.")
                ],
            }
        return {
            "data": {
                "items": None,
                "provider": item["provider"],
                "audit": {k: item[k] for k in ("request_sha", "prompt_sha", "response_sha")},
                "outcome": "FALLBACK"
                if item["fallback_used"]
                else "VALIDATED"
                if item["validated"]
                else None,
            },
            "plan_id": owner.plan_id,
            "manifest": {"plan_projection_manifest_sha": owner.manifest_sha, "verified": True},
        }
    if name == "list_ie_reviews":
        from focus.web.read_model_guard import bind_plan

        review_plan = bind_plan(ctx) if teams is not None else None
        rows = repo.reviews(review_plan if review_plan and review_plan.status == "ready" else None)
        return {"data": {"reviews": rows}, "status": "ready" if rows else "empty"}
    if not binding:
        raise ValueError("UNREGISTERED_VIEW")
    money = bool(ctx.identity.grants & {"manager", "scenario_planner"})
    with SupportReads(reader.store, ctx.scope_key, binding, teams, economics=money) as read:
        if name == "get_standards":
            return _standards(read, params, after, limit)
        if name == "get_shortages":
            forecast = bindings.get("FORECAST")
            if forecast and forecast.snapshot_id == binding.snapshot_id:
                with SupportReads(
                    reader.store, ctx.scope_key, forecast, teams, economics=money
                ) as outlook:
                    return _parts(read, params, after, limit, outlook, ctx)
            return _parts(read, params, after, limit, read, ctx)
        if name == "get_quality":
            return _quality(ctx, read)
        if name == "get_turnover":
            return _turnover(ctx, read, params)
        if name == "get_commitments":
            return _commitments(repo, read)
        if name in ("get_budget", "get_capacity", "get_workforce"):
            from focus.web.capacity_views import capacity_view

            return capacity_view(ctx, read, name, params, after, limit)
        if name == "get_development":
            from focus.web.capacity_views import skill_gaps

            return {
                "data": {
                    "proposals": repo.reviews(binding),
                    "skill_gaps": skill_gaps(ctx, read),
                    "progression": recognition_api.get_progression(ctx.services, ctx.identity.scope),
                }
            }
        raise ValueError("UNREGISTERED_VIEW")
