"""Assemble authorized dashboard reads. Never read a scheduling artifact here."""

from __future__ import annotations

from collections import Counter, OrderedDict, defaultdict
from contextlib import contextmanager, nullcontext
from hashlib import sha256
from threading import Event, Lock

from focus.calendar import ShiftPolicy, local_date_of, shift_containing
from focus.codec import canonical_bytes, strict_loads
from focus.performance import disruption, history, obligations, rollup, score
from focus.timebase import to_minute
from focus.web import performance_api, recognition_api
from focus.web.envelope import ApiError, envelope, reason
from focus.web.operations import cache_entries, page_limits
from focus.web.pagination import cache_key, decode_cursor, encode_cursor
from focus.web.security import check_scope


class ProjectionCache:
    """App-local LRU. Bound both rowsets and retained bytes, never share mutable results."""

    def __init__(self, capacity: int, *, byte_budget=16 * 1024 * 1024):
        self.capacity = capacity
        self.byte_budget = byte_budget
        self.retained = self.hits = self.misses = 0
        self._rows = OrderedDict()
        self._lock = Lock()
        self.waiters = 0
        self._pending = {}

    @contextmanager
    def coalesce(self, key):
        """Wait only on identical in-flight reads. Never hold the cache lock over I/O.

        After a timeout or failed leader the waiter can compute its own response.
        The caller rechecks revision after waiting. Neither errors nor uncacheable
        responses are shared. Bound pending keys separately from cached responses.
        """
        with self._lock:
            event = self._pending.get(key)
            lead = event is None and key not in self._rows and len(self._pending) < self.capacity
            if lead:
                event = self._pending[key] = Event()
            elif event is not None:
                self.waiters += 1
        if not lead:
            if event is not None:
                event.wait(timeout=5)
            yield event is not None
            return
        try:
            yield False
        finally:
            with self._lock:
                self._pending.pop(key).set()

    def get(self, key):
        with self._lock:
            data = self._rows.get(key)
            if data is None:
                self.misses += 1
                return None
            self._rows.move_to_end(key)
            self.hits += 1
        return strict_loads(data)

    def put(self, key, result):
        raw = canonical_bytes(result)
        if not self.capacity or len(raw) + len(key) > self.byte_budget:
            return
        with self._lock:
            old = self._rows.pop(key, None)
            if old is not None:
                self.retained -= len(old) + len(key)
            self._rows[key] = raw
            self.retained += len(raw) + len(key)
            while self.retained > self.byte_budget or len(self._rows) > self.capacity:
                k, v = self._rows.popitem(last=False)
                self.retained -= len(k) + len(v)


def revision_stamp(ctx):
    from focus.web.read_model_guard import read_models_for

    return read_models_for(ctx).revision_stamp(ctx.scope_key)


def _cache(ctx):
    from flask import current_app, has_app_context

    if not has_app_context() or current_app.extensions.get("focus") is not ctx.services:
        return None
    return current_app.extensions.setdefault(
        "focus_projections", ProjectionCache(cache_entries(ctx.services.policies.planning))
    )


_PLAN = {
    "get_team_lead",
    "get_shiftbook",
    "get_myday",
    "get_gantt",
    "get_fleet",
    "get_aircraft",
    "list_jobs",
    "get_job",
    "get_objective",
    "get_criticality",
    "get_economics",
}
_BOTH = {
    "get_shortages",
    "get_fleet",
    "get_aircraft",
    "get_economics",
    "get_objective",
    "get_team_lead",
}
_OTHER_PLAN = {
    "get_plan",
    "get_workforce",
    "get_capacity",
    "get_budget",
    "get_quality",
    "get_turnover",
    "get_standards",
    "get_shortages",
    "get_commitments",
    "get_development",
    "get_twin",
}
_PERFORMANCE = {
    "get_performance",
    "get_performance_history",
    "get_performance_jobs",
    "get_performance_rollup",
    "get_arena",
    "get_recognition",
    "get_progression",
    "list_disruption_claims",
}
_NEED_SCOPE = _PERFORMANCE | {
    "get_team_lead",
    "get_shiftbook",
    "get_myday",
    "get_gantt",
    "get_turnover",
    "get_twin",
    "get_budget",
    "get_workforce",
    "get_capacity",
    "get_development",
    "get_job",
    "list_jobs",
    "get_quality",
    "get_standards",
    "list_ie_reviews",
    "get_support_inbox",
}
# Never cache dispatch, mutable operational lists, claim decisions or time-relative queries.
_CACHEABLE = {
    "get_fleet",
    "get_aircraft",
    "get_criticality",
    "list_jobs",
    "get_job",
    "get_workforce",
    "get_budget",
    "get_capacity",
    "get_performance_rollup",
    "get_performance_jobs",
    "get_performance_history",
}


def _active(ctx):
    policy = ShiftPolicy.from_policy(ctx.services.policies.planning)
    now = to_minute(ctx.services.clock.now())
    return shift_containing(now, policy, ctx.settings.site), local_date_of(now, policy)


def _team(ctx, params):
    teams = ctx.identity.scope.teams
    if "team" in params:
        return params["team"]
    if len(teams) == 1 and not ctx.identity.scope.all_teams:
        return next(iter(teams))
    raise ApiError("TEAM_REQUIRED", "Choose one team.", 400)


def _bindings(ctx, op, params):
    from focus.web.read_model_guard import bind_plan

    purpose = params.get("purpose", "FORECAST" if op.name == "get_criticality" else "EXECUTABLE")
    plan_id = params.get("plan_id")
    bound = bind_plan(ctx, purpose, plan_id=plan_id)
    if plan_id and not bound.plan_id:
        raise ApiError("NOT_FOUND", "Resource not found.", 404)
    bindings = {purpose: bound}
    if op.name in _BOTH | {"get_twin", "get_commitments"} and bound.status == "ready":
        other = bind_plan(ctx, "FORECAST")
        if other.plan_id:
            bindings["FORECAST"] = other
    for item in bindings.values():
        if item.status != "ready":
            code = item.reason or "NO_ACCEPTED_PLAN"
            message, action = {
                "READ_MODEL_PURGED": (
                    "The historical display was retired.",
                    f"Ask the signer to run python -m focus.cli project --plan {item.plan_id} --rebuild.",
                ),
                "NO_ACCEPTED_PLAN": (
                    "No accepted plan for this purpose.",
                    "Check the pre-shift pipeline or wait for publication.",
                ),
            }.get(code, ("The accepted display could not be verified.", "Check publication readback."))
            return None, envelope(
                ctx,
                {},
                plan_id=item.plan_id,
                status=item.status,
                reasons=[reason(code, message, action)],
            )
    return bindings, {
        "purpose": getattr(bound, "purpose", None) or purpose,
        "source_run_id": bound.source_run_id,
        "policy_id": bound.policy_id,
        "plan_id": bound.plan_id,
        "manifest": {"plan_projection_manifest_sha": bound.manifest_sha, "verified": True},
    }


def _arena(ctx, params):
    services = ctx.services
    active, day = _active(ctx)
    day = active.start_date if active else day
    left, right = rollup.period_bounds(
        params.get("period", "week"), day.isoformat(), policy=services.policies.grading
    )
    scope = ctx.identity.scope
    pools = defaultdict(
        lambda: score.RollupAccumulator(services.policies.grading, scope_key=ctx.scope_key)
    )
    filters = {} if scope.all_teams else {"teams": tuple(sorted(scope.teams))}
    now = services.clock.now()
    gaps = Counter(
        r.team
        for r in obligations.missing(services, left, right, as_of=now, **filters)
        if r.deadline <= now
    )
    for r in history.iter_rows(services, left, right, **filters):
        pools[r.team].add(r)
    standings = []
    for team in sorted(pools.keys() | gaps.keys()):
        result = rollup.pool_summary(pools[team], gaps[team])
        summary = result["official"]
        standings.append(
            {
                "team": team,
                "score": summary["score"],
                "status": summary["status"],
                "team_shifts": result["team_shifts"],
            }
        )
    standings.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), r["team"]))
    week = day.isocalendar()
    events = recognition_api.arena_recognition(services, scope, week=f"{week.year}-W{week.week:02d}")
    return {"standings": standings, **events}


def _score_reason(code):
    if code.startswith("SHIFTS_NOT_SCORED: "):
        message = f"{code.split(': ', 1)[1]} team shifts lack a score."
    else:
        message = {
            "MISSING_EVALUATION": "An assigned team shift has no evaluation yet.",
            "NO_MEMBERS": "No evaluated shifts match these filters.",
            "MIXED_POLICY": "The shifts used different grading policies.",
            "COMPONENT_UNKNOWN": "One or more required scoring inputs are missing.",
            "OOS_CLASSIFICATION_UNKNOWN": "Some work could not be checked against its predecessors.",
            "OFFPLAN_OOS_CLASSIFICATION_UNKNOWN": "Sequence evidence is missing for additional work.",
            "COVERAGE_ACTUAL_INTERVALS_BEHIND": "Recorded labor does not yet cover this shift.",
        }.get(code, "The full result is unavailable.")
    return reason(code, message, "Review the contributing shifts.")


def _frozen_units(ctx, goal_id):
    from focus.web.command_api import _repo, _unit

    if not goal_id:
        return []
    reader = _repo(ctx)
    now = ctx.services.clock.now()
    goal = reader.goal(goal_id, now)
    if not goal:
        return []
    units = [_unit(u, "ORIGINAL") for u in goal.units]
    units.extend(_unit(a.unit, "AMENDMENT") for a in reader.amendments(goal_id, now))
    return units


def _scores(ctx, op, params):
    service, scope = ctx.services, ctx.identity.scope
    if op.name in ("list_disruption_claims", "get_performance") and "shift_id" not in params:
        active, _ = _active(ctx)
        if not active:
            return {
                "data": {},
                "status": "unknown",
                "reasons": [reason("NO_CURRENT_SHIFT", "No shift is active.", "Choose a shift.")],
            }
        params = dict(params, shift_id=active.id)
    if op.name == "list_disruption_claims":
        from focus.data.command_reads import CommandReads

        teams = None if scope.all_teams else scope.teams
        now = service.clock.now()
        data = CommandReads(service.repositories.plans.store, ctx.scope_key, teams).claim_summaries(
            params["shift_id"], params.get("team"), now, requester=ctx.subject
        )
        if params.get("team") and params.get("include_units") == "true":
            from focus.web.command_api import goal_of_record

            goal = goal_of_record(ctx, params["team"], params["shift_id"])
            for group in data:
                group["of_record"] = bool(goal and group["goal_id"] == goal["goal_id"])
                if group["of_record"]:
                    group["units"] = goal["units"]
        return {
            "data": {
                "goals": data,
                "known_at": now,
                "automatic_relief": disruption.automatic_relief_enabled(service.policies.grading),
            }
        }
    if op.name == "get_arena":
        data = _arena(ctx, params)
    elif op.name in ("get_recognition", "get_progression"):
        data = getattr(recognition_api, op.name)(service, scope, **params)
    else:
        if op.name == "get_performance_history" or (
            op.name == "get_performance" and not scope.all_teams
        ):
            params = dict(params, team=_team(ctx, params))
        data = getattr(performance_api, op.name)(service, scope, **params)
    if op.name == "get_performance":
        policy = service.policies.grading
        if data["policy"]["policy_id"] == policy.policy_id:
            data["policy"].update(
                score.display_weights(policy), charge_basis=score.charge_basis(policy)
            )
        for group in data["goals"]:
            if group["units"]:
                units = {u["unit_id"]: u for u in _frozen_units(ctx, group["goal_id"])}
                for unit in group["units"]:
                    if frozen := units.get(unit["unit_id"]):
                        unit.update(tier=frozen["tier"], tier_reason=frozen["tier_reason"])
    if op.name == "get_performance_rollup" and data["official"]["score"] is not None:
        policy = service.policies.grading
        data["policy"] = {**score.display_weights(policy), "charge_basis": score.charge_basis(policy)}
    summary = data.get("official") or data.get("pooled")
    reasons = []
    if summary and summary["status"] == "unknown":
        reasons.extend(_score_reason(code) for code in summary["reasons"])
    if op.name == "get_performance_jobs" and data["totals"].get("missing_evaluations"):
        reasons.append(_score_reason("MISSING_EVALUATION"))
    if any(g.get("details") == "DETAILS_EXPIRED" for g in data.get("goals", ())):
        reasons.append(reason("DETAILS_EXPIRED", "Detailed evidence expired.", "Use the job history."))
    return {
        "data": data,
        "status": "unknown" if reasons and reasons[0]["code"] != "DETAILS_EXPIRED" else "ready",
        "reasons": reasons,
    }


def _serialize(ctx, op, params, bindings, after, limit):
    if op.name in _PLAN:
        from focus.web.plan_views import plan_view

        return plan_view(
            ctx,
            op,
            params,
            bindings=bindings,
            after=after,
            limit=limit,
            plan_id=next(iter(bindings.values())).plan_id,
        )
    if op.name in _PERFORMANCE:
        return _scores(ctx, op, params)
    from focus.web.support_views import support_view

    return support_view(ctx, op.name, params, bindings, after, limit)


def _job_window(ctx, params):
    """Pair adjacent 50-group dashboard pages in one SQL ranking and cache entry.

    Each pair is also a valid explicit 100-group request. Paging, limits and
    access are validated before this point. Adapt only fixed-size SQL history
    views with revision caching, never a dispatch read or a time-relative query.
    """
    if params.get("group") != "job_aircraft" or params.get("limit", 50) != 50:
        return params, None
    from focus.web.read_model_guard import SqlReadModels, read_models_for

    if not isinstance(read_models_for(ctx), SqlReadModels):
        return params, None
    pair, side = divmod(params.get("job_page", 1) - 1, 2)
    return dict(params, limit=100, job_page=pair + 1), slice(side * 50, (side + 1) * 50)


def _visible_page(response, window):
    if window is None:
        return response
    data = response["data"]
    return dict(response, data=dict(data, jobs=data["jobs"][window]))


def read_view(ctx, op, params):
    check_scope(ctx.identity, params)
    scope = ctx.identity.scope
    if params.get("level") == "team" and "node" in params:
        check_scope(ctx.identity, {"team": params["node"]})
    if op.name in _NEED_SCOPE and not (scope.all_teams or scope.teams):
        code = "NO_TEAM_SCOPE" if scope.person else "AGGREGATES_ONLY"
        return envelope(
            ctx,
            {},
            status="blocked",
            reasons=[
                reason(code, "Team access is unavailable.", "Ask a manager to check your team scope.")
            ],
        )
    fields = {}
    bindings = {}
    paired = op.name in {"get_performance_rollup", "get_performance_jobs"}
    paged = "cursor" in op.query_schema["properties"]
    # Bracket binding, retrieval and pagination with the same revision. Otherwise a
    # publication during the join can label yesterday's rows with today's cursor.
    # A retained twin is bound to its own immutable publication after its key is resolved.
    historical_twin = op.name == "get_twin" and "twin_key" in params
    current_analysis = op.name in {"get_twin", "get_explanation"} and not historical_twin
    coverage = paired or op.name in ("get_performance", "get_arena")
    stamped = paged or coverage or op.name in _CACHEABLE or op.name in _BOTH or current_analysis

    def read_stamp():
        stamp = revision_stamp(ctx)
        return (stamp, obligations.revision(ctx.services)) if coverage else stamp

    stamp = read_stamp() if stamped else None
    if op.name in _PLAN | _OTHER_PLAN and not historical_twin:
        bindings, fields = _bindings(ctx, op, params)
        if not bindings:
            return fields
    elif op.name in _PERFORMANCE:
        fields["policy_id"] = ctx.services.policies.grading.policy_id
    params = dict(params)
    token = params.pop("cursor", None)
    default, maximum = page_limits(ctx.services.policies.planning)
    limit = params.pop("limit", default) if paged else default
    if not 1 <= limit <= maximum:
        raise ApiError("INVALID_PARAMETER", "Choose a valid page size.", 400)
    cache = _cache(ctx) if op.name in _CACHEABLE else None
    if op.name in ("get_performance_rollup", "get_performance_jobs") and not {
        "date",
        "from",
        "to",
    }.intersection(params):
        cache = None
    window = None
    if cache is not None and op.name == "get_performance_jobs":
        params, window = _job_window(ctx, params)
    after = decode_cursor(ctx, op, params, token, revision=stamp) if token else None
    if cache is not None:
        proof = [(k, b.plan_id, b.manifest_sha) for k, b in bindings.items()]
        key = cache_key(ctx, op, (params, after, limit, proof, fields.get("policy_id")), stamp)
    flight = cache.coalesce(key) if paired and cache is not None else nullcontext(False)
    with flight as waited:
        if waited and stamp != read_stamp():
            raise ApiError("CURSOR_STALE", "The data changed. Refresh from the first page.", 409)
        if cache is not None:
            hit = cache.get(key)
            if hit is not None:
                return _visible_page(hit, window)
        result = _serialize(ctx, op, params, bindings, after, limit)
        if stamped and stamp != read_stamp():
            raise ApiError("CURSOR_STALE", "The data changed. Refresh from the first page.", 409)
        if paired:
            result["data"]["revision_stamp"] = sha256(
                canonical_bytes((stamp, fields["policy_id"]))
            ).hexdigest()[:24]
        marker = result.pop("next_key", None)
        if marker is not None:
            if not paged:
                raise ValueError("MISSING_PAGE_SCHEMA")
            fields["next_cursor"] = encode_cursor(ctx, op, params, stamp, marker)
        if op.name == "get_plan":
            fields["purpose"] = result["data"]["purpose"]
        fields["as_of_utc"] = ctx.services.clock.now()
        fields.update(result)
        response = envelope(ctx, **fields)
        if cache is not None:
            cache.put(key, response)
        return _visible_page(response, window)
