"""Validate one authorized command, then hand off to the existing durable queue.

This layer does not decide feasibility, score work, or publish anything. Workers
must recheck mutable facts when draining the queue. Retries by the original
requester use the stored request, even after the shift or goal has advanced.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from focus.calendar import ShiftPolicy, build_shift, parse_shift_id
from focus.codec import canonical_bytes, strict_loads
from focus.data.command_reads import CommandReads
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.performance.commands import _body as check_evaluator_body
from focus.performance.disruption import automatic_relief_enabled, check_claim_support
from focus.performance.lifecycle import GoalRegistry, PlanHistory, ShiftKey
from focus.publication.serializer import obligation_dates
from focus.runtime import RepositoryUnavailable
from focus.timebase import Interval, as_utc, from_minute
from focus.web.api import command_authority, enqueue, validate_command_budget
from focus.web.envelope import ApiError
from focus.web.operations import WORKER_KINDS
from focus.web.security import check_scope, require_grants, reviewer_authorized
from focus.workers import WorkerError


def _check(ok, reason, status=422):
    if not ok:
        message = {
            "STALE_VERSION": "This goal has changed. Refresh before submitting.",
            "PLAN_NOT_CURRENT": "Open the current executable plan.",
            "PLAN_NOT_OF_RECORD": "Use the plan frozen for this shift.",
            "SHIFT_NOT_STARTED": "Emergency additions open at shift start.",
            "SHIFT_ENDED": "The shift has already ended.",
            "PREDECESSOR_REQUIRED": "Choose a predecessor job on this aircraft.",
            "PREDECESSOR_NOT_ON_AIRCRAFT": "Use a different job on this aircraft. For duplicate numbers, use the full job ID.",
            "ITEM_REQUIRED": "Enter the missing or late item's reference.",
            "NOTES_REQUIRED": "Explain why the planned work was missed.",
            "EVIDENCE_REQUIRED": "Attach evidence for this claim.",
            "SELF_REVIEW": "An independent reviewer must decide this claim.",
            "MANUAL_REVIEW_DISABLED": "Only verified evidence can excuse work automatically.",
            "UNSUPPORTED_CHANGE": "Check the types and values of the scenario changes.",
            "MIXED_TEAM_SHIFT": "Choose actions for one team and one shift.",
        }.get(reason, "Resource not found." if status == 404 else "The request could not be accepted.")
        raise ApiError(reason, message, status)


def _repo(ctx):
    from focus.web.read_model_guard import read_models_for

    scope = ctx.identity.scope
    return CommandReads(
        read_models_for(ctx).store, ctx.scope_key, None if scope.all_teams else scope.teams
    )


def _bind(ctx, *, current=None, historical=None):
    from focus.web.read_model_guard import bind_plan

    binding = bind_plan(ctx, "EXECUTABLE", plan_id=historical)
    if current is not None:
        _check(current == binding.plan_id, "PLAN_NOT_CURRENT", 409)
    _check(
        binding.plan_id and binding.status == "ready", binding.reason or "READ_MODEL_NOT_VERIFIED", 409
    )
    return binding


def _unit(unit, origin):
    return {
        "unit_id": unit.id,
        "job_id": unit.job.id,
        "phase_id": unit.phase.id,
        "line": unit.job.line,
        "soi": unit.job.native_id,
        "minutes": unit.standard_person_minutes,
        "origin": origin,
        "phase_kind": unit.phase.kind,
        "tier": unit.tier,
        "tier_reason": unit.tier_reason,
    }


def _record(ctx, repo, team, shift_id):
    """Use the evaluator's D-26 selection, including zero-unit shifts and stand-ins."""
    check_scope(ctx.identity, {"team": team})
    planning = ctx.services.policies.planning
    template = ShiftPolicy.from_policy(planning)
    try:
        site, day, number = parse_shift_id(shift_id)
        _check(site == ctx.settings.site, "GOAL_NOT_FOUND", 404)
        shift = build_shift(day, number, template, site)
        zone = ZoneInfo(template.timezone)
        start = datetime.combine(day, datetime.min.time(), zone)
        horizon = len(obligation_dates(SimpleNamespace(policy=planning, cutoff=start)))
        earliest = start - timedelta(days=horizon - 1)
        latest = start + timedelta(days=1)
    except (ValueError, OverflowError):
        raise ApiError("INVALID_PARAMETER", "Choose a valid shift.", 400) from None
    key = ShiftKey(shift_id, Interval(from_minute(shift.start), from_minute(shift.end)))
    plans = []
    now = ctx.services.clock.now()
    for pid, finalized, version, cutoff, policy in repo.finalized(now, earliest, latest):
        _check(policy == planning.policy_id, "POLICY_MISMATCH", 409)
        days = obligation_dates(SimpleNamespace(policy=planning, cutoff=cutoff))
        plans.append(PlanHistory(pid, finalized, (), days, head_version=version))
    registry = GoalRegistry(plans, ctx.services.policies.grading, shifts=(key,))
    return registry.goal_of_record(team, key)


def goal_of_record(ctx, team, shift_id):
    """Frozen baseline and current amendment count for Team Lead and Shift Book."""
    repo = _repo(ctx)
    empty = _record(ctx, repo, team, shift_id)
    if empty is None:
        return None
    now = ctx.services.clock.now()
    goal = repo.goal(empty.id, now)
    if goal is None:
        binding = _bind(ctx, historical=empty.plan_id)
        if not repo.has_pool(binding, team, shift_id):
            return None
        goal = empty
    amendments = repo.amendments(goal.id, now)
    units = [_unit(u, "ORIGINAL") for u in goal.units]
    units.extend(_unit(a.unit, "AMENDMENT") for a in amendments)
    return {
        "goal_id": goal.id,
        "plan_id": goal.plan_id,
        "team": team,
        "shift_id": shift_id,
        "window_start": goal.window.start,
        "window_end": goal.window.end,
        "b0": {"num": goal.b0.numerator, "den": goal.b0.denominator},
        "units": units,
        "versions": {"amendments": len(amendments), "decisions": repo.decision_version(goal.id, now)},
    }


def _latest(ctx, repo, binding):
    """Resolve only the currently promoted cut. Reject a backdated or future source."""
    head = ctx.services.repositories.sources.head(ctx.scope_key)
    now = ctx.services.clock.now()
    if not head or head.run_id == binding.source_run_id:
        return binding
    earlier = repo.source(binding.source_run_id)
    newer = repo.source(head.run_id)
    if not earlier or not newer or newer["status"] != "COMPLETE":
        return binding
    if not (
        earlier["cutoff"] <= newer["cutoff"] == head.cutoff_utc <= now
        and head.updated_at <= now
        and newer.get("capture_end")
        and newer["capture_end"] <= now
    ):
        return binding
    if (
        newer["policy_id"] != ctx.services.policies.planning.policy_id
        or newer["mode"] != ctx.settings.mode.upper()
        or not newer.get("snapshot_id")
    ):
        return binding
    return SimpleNamespace(plan_id=binding.plan_id, snapshot_id=newer["snapshot_id"])


def _amendment(ctx, repo, body):
    change = body["change"]
    team, shift = change["team"], change["shift_id"]
    record = _record(ctx, repo, team, shift)
    _check(record, "GOAL_NOT_FOUND", 404)
    _check(record.plan_id == body["plan_id"], "PLAN_NOT_OF_RECORD", 409)
    binding = _bind(ctx, historical=record.plan_id)
    now = ctx.services.clock.now()
    _check(repo.goal(record.id, now) or repo.has_pool(binding, team, shift), "GOAL_NOT_FOUND", 404)
    _check(now >= record.window.start, "SHIFT_NOT_STARTED", 409)
    _check(now < record.window.end, "SHIFT_ENDED", 409)
    _check(body["expected_version"] == len(repo.amendments(record.id, now)), "STALE_VERSION", 409)
    _check(
        repo.has_phase(_latest(ctx, repo, binding), change["phase_id"], team), "PHASE_NOT_FOUND", 404
    )


def _claim(ctx, repo, body):
    now = ctx.services.clock.now()
    goal = repo.goal(body["goal_id"], now)
    _check(goal, "GOAL_NOT_FOUND", 404)
    record = _record(ctx, repo, goal.team, goal.shift_id)
    _check(record and record.id == goal.id, "PLAN_NOT_OF_RECORD", 409)
    units = {u.id: u for u in goal.units}
    units.update((a.unit.id, a.unit) for a in repo.amendments(goal.id, now))
    _check(set(body["unit_ids"]) <= units.keys(), "UNIT_NOT_FOUND", 404)
    pred = body.get("predecessor_job_id")
    evidence = body["evidence_ids"]
    if pred:
        binding = _bind(ctx, historical=goal.plan_id)
        targets = [units[u].job for u in body["unit_ids"]]
        _check(
            all(job.id != pred and job.line == targets[0].line for job in targets)
            and repo.predecessor_on_line(binding, pred, targets[0].line),
            "PREDECESSOR_NOT_ON_AIRCRAFT",
        )
        evidence = [*evidence, "PREDECESSOR:" + pred]
    if body["cause"] == "CROSS_TEAM_PREDECESSOR":
        _check(body.get("origin_team") and body["origin_team"] != goal.team, "ORIGIN_TEAM_UNEVIDENCED")
    if body["cause"] == "SAME_TEAM_PREDECESSOR":
        _check(body.get("origin_team", goal.team) == goal.team, "ORIGIN_TEAM_UNEVIDENCED")
    try:
        check_claim_support(body["cause"], body["notes"], evidence, ctx.services.policies.grading)
    except ValueError as exc:
        raise ApiError(str(exc), "Provide sufficient notes or evidence.", 422) from None


def _decision(ctx, repo, body):
    now = ctx.services.clock.now()
    claims = repo.claims(body["claim_ids"], now)
    goals = {c.goal_id for c in claims.values()}
    _check(set(claims) == set(body["claim_ids"]) and len(goals) == 1, "CLAIM_NOT_FOUND", 404)
    _check(all(c.reported_by != ctx.subject for c in claims.values()), "SELF_REVIEW", 403)
    goal_id = next(iter(goals))
    _check(body["expected_version"] == repo.decision_version(goal_id, now), "STALE_VERSION", 409)
    _check(
        set(body["unit_ids"]) <= {uid for c in claims.values() for uid in c.units},
        "UNIT_NOT_IN_REVIEWED_CLAIMS",
    )
    churn = body.get("review_track") == "PLAN_CHURN"
    _check(
        all((c.cause == "PLAN_CHURN") == churn for c in claims.values()), "PLAN_CHURN_SEPARATE_REVIEW"
    )


def _assignment_targets(ctx, repo, body):
    binding = _bind(ctx, current=body["plan_id"])
    explaining = "candidate_ids" in body
    ids = body["candidate_ids"] if explaining else body["assignment_ids"]
    assigned = repo.assignments(binding, ids)
    _check(
        set(assigned) == set(ids), "CANDIDATE_NOT_FOUND" if explaining else "ASSIGNMENT_NOT_FOUND", 404
    )
    if explaining:
        shifts = set(assigned.values())
        _check(len(shifts) == 1, "MIXED_TEAM_SHIFT")
        team, shift = next(iter(shifts))
        return {
            "team": team,
            "shift_id": shift,
            "privacy_scope": "TEAM" if not ctx.identity.scope.all_teams else "ALL_TEAMS",
            "economics_visible": bool(ctx.identity.grants & {"manager", "scenario_planner"}),
        }


def _job(ctx, repo, body):
    binding = _bind(ctx)
    reporting = "effective_at" in body
    person = None
    if reporting and "team_lead" not in ctx.identity.grants:
        person = ctx.identity.scope.person
        _check(person, "PERSON_REQUIRED", 403)
    job_id = body["job_id"]
    phase_id = body.get("phase_id")
    line = repo.job_line(binding, job_id, phase_id, person)
    # As in evaluator.work_refs, a change in team on an existing job cannot widen scope.
    if line is None and not person and not repo.has_job(binding, job_id):
        binding = _latest(ctx, repo, binding)
        line = repo.job_line(binding, job_id, phase_id)
    _check(line is not None, "JOB_NOT_FOUND", 404)
    if reporting and "predecessor_soi" in body:
        resolved = repo.predecessor_by_soi(binding, line, body["predecessor_soi"])
        _check(resolved and resolved != job_id, "PREDECESSOR_NOT_ON_AIRCRAFT")
        return {"resolved_predecessor_job_id": resolved}
    if pred := body.get("predecessor_job_id"):
        _check(
            pred != job_id and repo.predecessor_on_line(binding, pred, line),
            "PREDECESSOR_NOT_ON_AIRCRAFT",
        )


def _source(ctx, repo, body):
    policy = ctx.services.policies.planning.policy_id
    _check(body.get("policy_id", policy) == policy, "POLICY_MISMATCH", 409)
    source = repo.source(body["source_run_id"])
    _check(source and source["mode"] == ctx.settings.mode.upper(), "SOURCE_RUN_NOT_FOUND", 404)
    _check(source["status"] == "COMPLETE", "SOURCE_RUN_NOT_COMPLETE", 409)
    _check(source["policy_id"] == policy, "POLICY_MISMATCH", 409)


_HANDLERS = {
    "schedule": _source,
    "scenario": _source,
    "reported_observation": _job,
    "ie_review": _job,
    "amendment": _amendment,
    "disruption_claim": _claim,
    "excusal_decision": _decision,
    "explanation": _assignment_targets,
    "dispatch_check": _assignment_targets,
}


def _validate(ctx, op, body, kind, role):
    require_grants(ctx.identity, op.grants)
    check_scope(ctx.identity, body)
    validate_command_budget(ctx, body)
    if role == "evaluator":
        try:
            check_evaluator_body(kind, body)
        except WorkerError as exc:
            raise ApiError(exc.code, "Check the report details.", exc.http_status) from None
    if kind == "excusal_decision":
        _check(
            not automatic_relief_enabled(ctx.services.policies.grading),
            "MANUAL_REVIEW_DISABLED",
            403,
        )
        _check(
            reviewer_authorized(ctx.identity, ctx.settings, ctx.services.policies.grading),
            "AUTHORITY_NOT_REVIEWER",
            403,
        )
    elif kind == "scenario":
        kinds = [item["type"] for item in body["changes"]]
        _check(
            all(kinds.count(k) <= 1 for k in ("duration_statistic", "travel_minutes")),
            "UNSUPPORTED_CHANGE",
        )
    elif kind == "reported_observation":
        try:
            effective = as_utc(parse_datetime(body["effective_at"]))
        except (ValueError, OverflowError):
            raise ApiError("INVALID_BODY", "Use an exact observation time.", 422) from None
        _check(effective <= ctx.services.clock.now(), "EFFECTIVE_AFTER_RECORDED")
    elif kind == "ie_review":
        validate_ie_fields(body)


def validate_ie_fields(body):
    for field in ("standard_revision", "reason", "proposed_correction"):
        _check(body[field].strip() and "\0" not in body[field], "INVALID_BODY")
    # The revision is nvarchar(64). The proposal and rationale live in a binary payload.
    _check(len(body["standard_revision"].encode("utf-16le")) <= 128, "INVALID_BODY")


def check_ie_target(ctx, body):
    """Recheck job existence and scope when a worker drains a review request."""
    _job(ctx, _repo(ctx), body)


def _replay(ctx, op, body, kind):
    """A retry must match the caller, grants, scope and complete original request."""
    run_id = digest_id("WRK", (kind, ctx.scope_key, body["idempotency_key"]))
    existing = ctx.services.repositories.worker_runs.get(
        run_id, scope_key=ctx.scope_key, requested_by=ctx.subject
    )
    if existing is None:
        return None
    server = command_authority(ctx.identity, kind)
    extra = {}
    if kind == "explanation" or (kind == "reported_observation" and "predecessor_soi" in body):
        try:
            saved = strict_loads(existing.request_payload)["_server"]
            keys = (
                ("team", "shift_id", "privacy_scope", "economics_visible")
                if kind == "explanation"
                else ("resolved_predecessor_job_id",)
            )
            extra = {key: saved[key] for key in keys}
        except (ValueError, KeyError, TypeError):
            raise ApiError("IDEMPOTENCY_CONFLICT", "Choose a new request key.", 409) from None
        server.update(extra)
    expected = canonical_bytes({"op": op.name, "body": body, "_server": server})
    _check(expected == existing.request_payload, "IDEMPOTENCY_CONFLICT", 409)
    return extra


def submit_command(ctx, op, params, body):
    """Called after route CSRF, grants and closed schema checks."""
    kind, role = WORKER_KINDS[op.name]
    _validate(ctx, op, body, kind, role)
    try:
        facts = _replay(ctx, op, body, kind)
        if facts is None:
            facts = _HANDLERS[kind](ctx, _repo(ctx), body)
        return enqueue(ctx, op, params, body, server_facts=facts)
    except (SqlError, RepositoryUnavailable):
        raise ApiError("REPOSITORY_UNAVAILABLE", "Check the command store.", 503) from None
