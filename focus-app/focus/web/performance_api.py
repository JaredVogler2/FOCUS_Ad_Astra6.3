"""Stage 22 data for the four performance reads (reference 11 §7.6).

The caller supplies its server-resolved team Scope separately from the request
parameters. HTTP grants, transport envelopes and routing belong to stage 26.
"""

import re
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from fractions import Fraction
from functools import wraps

from focus.calendar import parse_shift_id
from focus.performance import history, obligations, rollup, score
from focus.performance.diagnostics import pooled_diagnostics
from focus.web.envelope import ApiError
from focus.web.security import Scope


def _read(fn):
    @wraps(fn)
    def read(services, scope, *args, **params):
        if not isinstance(scope, Scope) or not (scope.all_teams or scope.teams):
            raise ApiError("OUT_OF_SCOPE", "A team scope is required.", 403)
        try:
            return fn(services, scope, *args, **params)
        except rollup.RollupError as error:
            if error.code == "OUT_OF_SCOPE":
                raise ApiError(error.code, "Group outside your scope.", 403) from None
            if error.code == "ATTRIBUTION_UNAVAILABLE":
                raise ApiError(
                    error.code, "Team ownership is unavailable for this period.", 409
                ) from None
            raise ApiError(error.code, "Check the performance filters.", 400) from None

    return read


def _display(value):
    if isinstance(value, Fraction):
        return {"exact": str(value), "display": score.round_half_up(value, 4)}
    if is_dataclass(value):
        return {field.name: _display(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {k: _display(v) for k, v in value.items()}
    return value


def _diagnostics(rows, scope):
    # A claim's origin may be outside the caller's team scope. Keep the totals
    # intact without naming other teams in a single team's diagnostics.
    result = {}
    for key, record in rows.items():
        if record is None:
            result[key] = None
            continue
        data = {}
        for field in fields(record):
            value = getattr(record, field.name)
            if (
                field.name in ("loss_by_causing_team", "excused_share_by_causing_team")
                and not scope.all_teams
            ):
                allowed = {}
                for team, amount in value.items():
                    label = team if team in scope.teams or team == "UNATTRIBUTED" else "OUT_OF_SCOPE"
                    allowed[label] = allowed.get(label, Fraction()) + amount
                value = allowed
            data[field.name] = _display(value)
        result[key] = data
    return result


def _details(services, row):
    data = None if row.details_expired else history.evidence(services, row.evaluation)
    if data is None:
        return {"units": None, "offplan": None, "oos": None, "details": "DETAILS_EXPIRED"}
    # Older evidence can predate the three detailed feeds. Preserve the
    # canonical result without presenting a missing list as an empty one.
    if (
        not isinstance(data.get("shift"), dict)
        or not isinstance(data["shift"].get("jobs"), list)
        or not all(isinstance(data.get(key), list) for key in ("unit_facts", "offplan", "oos"))
    ):
        return {"units": None, "offplan": None, "oos": None, "details": "DETAILS_UNAVAILABLE"}
    verified = {
        f["unit_id"]: f["effective_at"]
        for f in data["unit_facts"]
        if f["status"] in ("EARNED", "DONE_BEFORE_SHIFT")
    }
    units = [
        {
            "unit_id": j["unit_id"],
            "job": j["job_id"] or j["soi"],
            "origin": j["origin"],
            "tier": j.get("priority_tier"),
            "tier_reason": None,
            "soi": j.get("soi"),
            "phase_kind": j.get("phase_kind"),
            "line": j.get("line_number"),
            "silent_miss": j["outcome"] == "missed"
            and "NO_REASON_ON_RECORD" in (j["causes"] or "").split(","),
            "minutes": j["minutes"],
            "outcome": j["outcome"],
            "causes": j["causes"].split(",") if j["causes"] else [],
            "verified_at": verified.get(j["unit_id"]),
        }
        for j in data["shift"]["jobs"]
        if j["unit_id"] is not None
    ]
    return {"units": units, "offplan": data["offplan"], "oos": data["oos"]}


@_read
def get_performance(services, scope, *, shift_id, team=None):
    if team is not None or not scope.all_teams:
        team = rollup.require_team(services, scope, team)
    if not isinstance(shift_id, str) or not re.fullmatch(
        r"[A-Za-z0-9._-]{1,32}:[0-9]{4}-[0-9]{2}-[0-9]{2}:S[1-3]", shift_id
    ):
        raise ApiError("INVALID_PARAMETER", "Invalid shift.", 400)
    try:
        site, day, number = parse_shift_id(shift_id)
    except ValueError:
        raise ApiError("INVALID_PARAMETER", "Invalid shift.", 400) from None
    if site != services.settings.site:
        raise ApiError("NOT_FOUND", "Resource not found.", 404)
    filters = {"teams": (team,)} if team else {}
    now = services.clock.now()
    gaps = sum(
        row.deadline <= now
        for row in obligations.missing(services, day, day, number, as_of=now, **filters)
    )
    rows = history.rows(services, day, day, shift_id=shift_id, **filters)
    if not rows and not gaps:
        raise ApiError("NOT_FOUND", "Resource not found.", 404)
    goals = []
    policies = set()
    for row in rows:
        e = row.evaluation
        result = rollup.result_data(e)
        policies.add((e.policy_id, e.policy_status))
        goals.append(
            {
                "goal_id": e.goal_id,
                "team": e.team,
                **result,
                "attainment_a": result["components"]["attainment_a"],
                "adherence_h": result["components"]["adherence_h"],
                **_details(services, row),
            }
        )
    policy, status = next(iter(policies)) if len(policies) == 1 else (None, "MIXED_POLICY")
    if not policies:
        grading = services.policies.grading
        policy, status = grading.policy_id, score.policy_status(grading)
    pooled = (
        result
        if team and rows and not gaps
        else rollup.summarize(rows, services.policies.grading, missing=gaps)["official"]
    )
    return {
        "shift_id": shift_id,
        "team": team,
        "goals": goals,
        "pooled": pooled,
        "diagnostics": (
            {"swap": None, "executability": None}
            if gaps
            else _diagnostics(pooled_diagnostics(rows), scope)
        ),
        "policy": {"policy_id": policy, "status": status},
    }


@_read
def get_performance_history(services, scope, *, team=None):
    team = rollup.require_team(services, scope, team)
    series = []
    for revision in history.revisions(services, team):
        e = revision.evaluation
        series.append(
            {"shift_id": e.shift_id, "score": e.score, "status": e.status, "revision": e.revision}
        )
    return {"series": series}


def _params(params):
    if params.keys() - {"from", "to"}:
        raise ApiError("INVALID_PARAMETER", "Unknown performance filter.", 400)
    return params.get("from"), params.get("to")


@_read
def get_performance_rollup(
    services,
    scope,
    *,
    level="business_unit",
    node=None,
    period="day",
    date=None,
    shift=None,
    by="none",
    target=None,
    repeat_miss_page=None,
    **params,
):
    first, last = _params(params)
    result = rollup.rollup(
        level,
        node,
        period,
        first,
        last,
        scope,
        services=services,
        date=date,
        shift=shift,
        by=by,
        target=target,
    )
    result["diagnostics"] = _diagnostics(result["diagnostics"], scope)
    if repeat_miss_page is not None:
        page = rollup.repeat_miss_page(
            services, scope, level, result["node"], result["period"]["end"], shift, repeat_miss_page
        )
        # Job outcomes survive detail expiry and can predate pooled diagnostics.
        # Never invent pooled minute totals when only job-level evidence is available.
        result["diagnostics"]["executability"] = {
            **(result["diagnostics"]["executability"] or {}),
            **page,
        }
    return result


@_read
def get_performance_jobs(
    services,
    scope,
    *,
    level="business_unit",
    node=None,
    period="day",
    date=None,
    shift=None,
    group="job",
    outcome="all",
    limit=50,
    job_page=1,
    **params,
):
    first, last = _params(params)
    if isinstance(limit, str) and re.fullmatch("[0-9]{1,3}", limit):
        limit = int(limit)
    if isinstance(job_page, str) and re.fullmatch("[1-9][0-9]{0,6}", job_page):
        job_page = int(job_page)
    return rollup.performance_jobs(
        level,
        node,
        period,
        first,
        last,
        scope,
        services=services,
        date=date,
        shift=shift,
        group=group,
        outcome=outcome,
        limit=limit,
        job_page=job_page,
    )
