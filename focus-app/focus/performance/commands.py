"""Durable evaluator commands. Only the server assigns identity, scope and authority.

A reported blocker is an operational request for help. It cannot change a
dependency, verify a completion, add a ninth cause or authorize relief.
"""

from __future__ import annotations

import re
from datetime import datetime

from focus.codec import canonical_bytes, strict_loads
from focus.contracts.events import DisruptionClaim, ExcusalDecision, GoalAmendmentFact, LifecycleEvent
from focus.data.command_lookup import work_refs
from focus.data.observation_store import Observations
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id
from focus.performance.context import plan_inputs, registry_with_history
from focus.performance.disruption import (
    NOMINALLY_EXCUSABLE,
    admit_claim,
    admit_decision,
    automatic_relief_enabled,
)
from focus.runtime import IdempotencyConflict, Services, WorkerRun
from focus.timebase import as_utc
from focus.web.api import command_authority
from focus.web.operations import WORKER_KINDS
from focus.web.security import DEMO_PERSONAS, Identity, _header_identity, reviewer_authorized
from focus.workers import WorkerError, checkpoint

_FEED = "reported_observations"
_KEY = re.compile(r"[A-Za-z0-9._:-]{8,128}")
_GRANTS = {
    "disruption_claim": {"team_lead", "manager"},
    "excusal_decision": {"excusal_decider"},
    "amendment": {"team_lead", "manager"},
    "reported_observation": {"mechanic", "team_lead"},
}
_IDENTIFIED_PREDECESSORS = ("PREDECESSOR", "MISSING_PREDECESSOR", "WRONG_PREDECESSOR")
_PARTS_DESKS = ("fulfillment", "LSCC", "supply_chain")
REPORT_ROUTES = {
    **dict.fromkeys((*_IDENTIFIED_PREDECESSORS, "UNKNOWN_PREDECESSOR"), ("ME", "IE")),
    "SEARCHING_FOR_PARTS": _PARTS_DESKS,
    "LOST_PART": _PARTS_DESKS,
    "WRONG_ETRAC_JOB": (*_PARTS_DESKS, "ME", "IE"),
    "MECHANIC_DAMAGE": ("QA", "ME", "IE"),
    "MISSING_TOOL": ("LSCC",),
    "MISSING_KIT": ("LSCC", "supply_chain"),
    "MISSING_PART": ("LSCC", "supply_chain"),
    "LATE_PART": ("LSCC", "supply_chain"),
    "QA": ("QA",),
    "LIAISON": ("liaison_engineering",),
}
_CLAIM_ROUTES = {
    "LATE_PART": REPORT_ROUTES["LATE_PART"],
    "CROSS_TEAM_PREDECESSOR": REPORT_ROUTES["PREDECESSOR"],
    "SAME_TEAM_PREDECESSOR": REPORT_ROUTES["PREDECESSOR"],
    "REWORK_INJECTION": ("liaison_engineering", "QA"),
    "CAPACITY_SHORTAGE": ("manager",),
    "SKILL_SHORTAGE": ("manager",),
    "DURATION_OVERRUN": ("IE",),
    "PLAN_CHURN": ("manager",),
}


def _require(condition, code="INVALID_BODY", status=422):
    if not condition:
        raise WorkerError(code, status)


def _fields(obj, required, optional=()):
    _require(type(obj) is dict and set(required) <= obj.keys() <= set(required).union(optional))


def _text(value, size, *, blank=False):
    _require(
        type(value) is str
        and "\0" not in value
        and (blank or value.strip())
        and len(value.encode("utf-16le")) <= size * 2
    )
    return value


def _list(values, maximum, minimum=0):
    _require(
        type(values) is list
        and minimum <= len(values) <= maximum
        and all(type(v) is str for v in values)
        and len(set(values)) == len(values)
    )
    return tuple(values)


def _body(kind, body):
    _require(
        type(body) is dict
        and type(body.get("idempotency_key")) is str
        and _KEY.fullmatch(body["idempotency_key"])
    )
    key = "idempotency_key"
    if kind == "disruption_claim":
        _fields(
            body,
            {key, "goal_id", "unit_ids", "cause", "evidence_ids", "notes"},
            {"origin_team", "executing_team", "supersedes", "predecessor_job_id"},
        )
        _list(body["unit_ids"], 200, 1)
        _list(body["evidence_ids"], 50)
        for k in ("origin_team", "executing_team"):
            if k in body:
                _text(body[k], 64)
        _text(body["notes"], 2000, blank=True)
        if "predecessor_job_id" in body:
            _require(
                body["cause"] in ("CROSS_TEAM_PREDECESSOR", "SAME_TEAM_PREDECESSOR")
                and type(body["predecessor_job_id"]) is str
                and body["predecessor_job_id"]
            )
    if kind == "excusal_decision":
        _fields(
            body,
            {key, "claim_ids", "decision", "unit_ids", "notes", "expected_version"},
            {"review_track", "supersedes"},
        )
        _list(body["claim_ids"], 200, 1)
        _list(body["unit_ids"], 200)
        _text(body["notes"], 2000)
        _require(body["decision"] in ("APPROVED", "REJECTED", "PENDING"), "BAD_DECISION")
        _require(body.get("review_track", "STANDARD") in ("STANDARD", "PLAN_CHURN"), "BAD_DECISION")
        _require(bool(body["unit_ids"]) == (body["decision"] == "APPROVED"), "APPROVAL_UNITS_INVALID")
    if kind == "amendment":
        _fields(body, {key, "plan_id", "expected_version", "change", "reason"})
        change = body["change"]
        _fields(change, {"kind", "team", "shift_id", "phase_id"})
        _require(change["kind"] == "ADD_EMERGENCY_WORK")
        _text(change["team"], 64)
        _text(change["shift_id"], 128)
        _text(body["reason"], 2000)
    if kind in ("amendment", "excusal_decision"):
        _require(type(body["expected_version"]) is int and 0 <= body["expected_version"] < 2**31)
    if kind == "reported_observation":
        identifiers = {"predecessor_job_id", "predecessor_soi"}
        blocker_fields = identifiers | {"reason", "item_ref"}
        _fields(
            body,
            {key, "job_id", "kind", "effective_at", "notes"},
            blocker_fields | {"phase_id"},
        )
        _text(body["notes"], 400)
        if body["kind"] == "COMPLETED":
            _require(not blocker_fields.intersection(body))
            return
        reason = body.get("reason")
        _require(
            body["kind"] == "BLOCKED" and type(reason) is str and reason in REPORT_ROUTES,
            "BAD_REPORT_KIND",
        )
        if reason in _IDENTIFIED_PREDECESSORS:
            _require(len(identifiers.intersection(body)) == 1, "PREDECESSOR_REQUIRED")
            if "predecessor_soi" in body:
                _text(body["predecessor_soi"], 40)
            else:
                try:
                    require_id(body["predecessor_job_id"], "JOB")
                except ValueError:
                    raise WorkerError("PREDECESSOR_REQUIRED", 422) from None
            _require("item_ref" not in body)
            return
        _require(not identifiers.intersection(body))
        if reason in ("UNKNOWN_PREDECESSOR", "MECHANIC_DAMAGE"):
            _require("item_ref" not in body)
        elif reason not in ("QA", "LIAISON"):
            _require(body.get("item_ref"), "ITEM_REQUIRED")
        if "item_ref" in body:
            _text(body["item_ref"], 160)
        if reason == "WRONG_ETRAC_JOB":
            _require(body["item_ref"] in body["notes"], "ETRAC_REFERENCE_REQUIRED")


def authorize_command(services, kind, server, subject, *, grants=None):
    """Re-derive the original command's authority against current server grants."""
    cfg = services.settings
    _require(
        subject and type(server) is dict and subject == server.get("requested_by"), "FORBIDDEN", 403
    )
    if cfg.identity_provider == "fixture":
        persona = DEMO_PERSONAS.get(subject.removeprefix("demo:"))
        _require(cfg.mode == "fixture" and persona, "FORBIDDEN", 403)
    else:
        groups = server.get("groups")
        _require(
            cfg.identity_provider in ("posit_connect", "trusted_header")
            and type(groups) is list
            and all(type(g) is str and g for g in groups),
            "FORBIDDEN",
            403,
        )
        user = subject.partition(":")[2]
        _require(user and user.strip(), "FORBIDDEN", 403)
        persona = _header_identity(cfg, user, tuple(groups))
    if kind == "excusal_decision" and "excusal_decider" in persona.grants:
        # Check again on drain, including decisions queued under the previous policy.
        _require(not automatic_relief_enabled(services.policies.grading), "MANUAL_REVIEW_DISABLED", 403)
        _require(
            reviewer_authorized(persona, cfg, services.policies.grading), "AUTHORITY_NOT_REVIEWER", 403
        )
    required = _GRANTS[kind] if grants is None else grants
    _require(
        command_authority(persona, kind) == server and required.intersection(persona.grants),
        "FORBIDDEN",
        403,
    )
    return persona


def _in_scope(server, team):
    scope = server["scope"]
    return scope["all_teams"] or team in scope["teams"]


def _queue(services: Services, identity: Identity, op: str, body: dict):
    cfg = services.settings
    _require(cfg.role in ("web", "app"), "ROLE_MISMATCH", 403)
    kind, role = WORKER_KINDS[op]
    server = command_authority(identity, kind)
    authorize_command(services, kind, server, identity.subject)
    _body(kind, body)
    if kind == "reported_observation":
        _require("predecessor_soi" not in body, "PREDECESSOR_REQUIRED")
    if kind == "amendment":
        _require(_in_scope(server, body["change"]["team"]), "OUT_OF_SCOPE", 403)
    key = body["idempotency_key"]
    request = canonical_bytes({"op": op, "body": body, "_server": server})
    run = WorkerRun(
        digest_id("WRK", (kind, cfg.scope_key, key)),
        kind,
        cfg.scope_key,
        key,
        role,
        identity.subject,
        request,
        None,
        services.clock.now(),
    )
    try:
        return services.repositories.worker_runs.insert(run)
    except IdempotencyConflict:
        raise WorkerError("IDEMPOTENCY_CONFLICT", 409) from None


def submit_claim(services, identity, body):
    return _queue(services, identity, "create_disruption_claim", body)


def decide_excusal(services, identity, body):
    return _queue(services, identity, "create_excusal_decision", body)


def propose_amendment(services, identity, body):
    """Request an addition. The evaluator rechecks current feasibility before approval."""
    return _queue(services, identity, "create_amendment", body)


amend_goal = propose_amendment


def report_observation(services, identity, body):
    """Direct commands require the exact ID. Only the HTTP handler resolves job numbers."""
    return _queue(services, identity, "create_reported_observation", body)


def _evidence(ids, history):
    tables = {
        "DEF": ("DEFECT", history.defects),
        "EVT": ("EVENT", history.events),
        "AIV": ("INTERVAL", history.intervals),
    }
    result = []
    known = {}
    for value in ids:
        if re.fullmatch(r"(?:DEFECT:)?[0-9a-f]{64}", value):
            result.append(value)
            continue
        prefix = value.partition("-")[0]
        _require(prefix in tables, "INVALID_EVIDENCE")
        label, rows = tables[prefix]
        if prefix not in known:
            known[prefix] = {r.id for r in rows}
        _require(value in known[prefix], "EVIDENCE_NOT_FOUND", 404)
        result.append(label + ":" + value)
    return tuple(result)


def _goal(registry, server, goal_id):
    goal = registry.goals.get(goal_id)
    _require(goal and _in_scope(server, goal.team), "GOAL_NOT_FOUND", 404)
    _require(registry.is_of_record(goal), "PLAN_NOT_OF_RECORD", 409)
    return goal


def _version(rows, goal, expected):
    _require(sum(r.goal_id == goal.id for r in rows) == expected, "STALE_VERSION", 409)


def _units(registry, goal, events, now):
    from focus.performance.lifecycle import credit_completions, unit_facts

    return unit_facts(registry, goal, credit_completions(registry, events, as_of=now))


def _claim(services, server, body, registry, history, now, common):
    goal = _goal(registry, server, body["goal_id"])
    claim = DisruptionClaim(
        **common,
        goal_id=goal.id,
        units=tuple(body["unit_ids"]),
        cause=body["cause"],
        status="SUBMITTED",
        attribution="MANUAL",
        origin_team=body.get("origin_team"),
        executing_team=body.get("executing_team"),
        notes=body["notes"],
        reported_by=server["requested_by"],
        reported_at=now,
        evidence=_evidence(body["evidence_ids"], history),
        supersedes=body.get("supersedes"),
    )
    job_id = body.get("predecessor_job_id")
    teams, lines, snapshot = {}, {}, None
    if claim.cause == "REWORK_INJECTION" and claim.origin_team:
        _, snapshot = plan_inputs(services, goal.plan_id)
    if job_id:
        refs = work_refs(services, goal.plan_id, (job_id,))
        if job_id in refs.jobs:
            predecessor, teams[job_id] = refs.jobs[job_id]
            lines[job_id] = predecessor.line
    admitted = admit_claim(
        claim,
        goal,
        services.policies.grading,
        claims=history.claims,
        unit_facts=_units(registry, goal, history.events, now),
        defects=history.defects,
        amendments=history.amendments,
        predecessor_job_id=job_id,
        predecessor_lines=lines if job_id else None,
        predecessor_teams=teams if job_id else None,
        snapshot=snapshot,
    )
    return admitted, goal


def _decision(services, server, body, registry, history, now, common):
    ids = tuple(body["claim_ids"])
    by_id = {c.id: c.goal_id for c in history.claims if c.id in ids}
    _require(len(by_id) == len(ids), "CLAIM_NOT_FOUND", 404)
    _require(len(set(by_id.values())) == 1, "CLAIMS_ACROSS_GOALS")
    goal = _goal(registry, server, by_id[ids[0]])
    _version(history.decisions, goal, body["expected_version"])
    decision = ExcusalDecision(
        **common,
        goal_id=goal.id,
        claim_ids=ids,
        approved_units=tuple(body["unit_ids"]),
        decision=body["decision"],
        review_track=body.get("review_track", "STANDARD"),
        authority=server["requested_by"],
        authority_role="excusal_decider",
        decided_at=now,
        supersedes=body.get("supersedes"),
        reason=body["notes"],
    )
    admitted = admit_decision(
        decision,
        goal,
        services.policies.grading,
        claims=history.claims,
        decisions=history.decisions,
        unit_facts=_units(registry, goal, history.events, now),
        amendments=history.amendments,
        reviewer_granted="excusal_decider" in server["grants"],
    )
    return admitted, goal


def _addition(services, server, body, registry, history, now, common):
    from focus.performance.amendments import amend_goal as admit_addition
    from focus.performance.amendments import current_addition

    change = body["change"]
    goal = registry.goal_of_record(change["team"], change["shift_id"])
    _require(goal, "GOAL_NOT_FOUND", 404)
    _require(goal.plan_id == body["plan_id"], "PLAN_NOT_OF_RECORD", 409)
    _require(now >= goal.window.start, "SHIFT_NOT_STARTED", 409)
    _require(now < goal.window.end, "SHIFT_ENDED", 409)
    expected = body["expected_version"]
    _version(history.amendments, goal, expected)
    assessment = current_addition(
        services,
        goal,
        require_id(change["phase_id"], "PHS"),
        existing=history.amendments,
        history=history,
        now=now,
    )
    if not assessment.feasible:
        raise WorkerError(assessment.reasons[0], 409)
    fact = GoalAmendmentFact(
        **common,
        team=goal.team,
        shift_id=goal.shift_id,
        goal_id=goal.id,
        work=assessment.work,
        standard_person_minutes=assessment.standard_person_minutes,
        effort_basis=assessment.effort_basis,
        feasibility_sha=assessment.feasibility_sha,
        feasibility_basis=assessment.feasibility_basis,
        authority=server["requested_by"],
        decision_at=assessment.assessed_at,
        reason=body["reason"],
    )
    return admit_addition(
        goal,
        fact,
        plan_id=body["plan_id"],
        existing=history.amendments,
        expected_version=expected,
        assessment=assessment,
    ), goal


def _report(services, server, body, common, recorded, resolved_pred):
    effective = as_utc(parse_datetime(body["effective_at"]))
    _require("T" in body["effective_at"] and effective <= recorded, "EFFECTIVE_AFTER_RECORDED")
    head = services.repositories.plans.head(services.settings.scope_key, "EXECUTABLE")
    _require(head, "JOB_NOT_FOUND", 404)
    target = body["job_id"]
    pred = body.get("predecessor_job_id", resolved_pred)
    mechanic = "team_lead" not in server["grants"]
    native = server["scope"]["person"] if mechanic else None
    refs = work_refs(
        services,
        head.plan_id,
        (target, pred) if pred else (target,),
        body.get("phase_id"),
        native,
        reported_at=recorded,
    )
    _require(target in refs.jobs, "JOB_NOT_FOUND", 404)
    job, team = refs.jobs[target]
    _require(_in_scope(server, team) and ("phase_id" not in body or refs.phase), "JOB_NOT_FOUND", 404)
    _require(not mechanic or refs.person, "FORBIDDEN", 403)
    kind, detail = "REPORTED_COMPLETION", body["notes"]
    if body["kind"] == "BLOCKED":
        kind = "REPORTED_BLOCKER"
        if pred:
            _require(
                pred in refs.jobs
                and pred != target
                and refs.jobs[pred][0].line == job.line
                and (
                    "predecessor_soi" not in body
                    or refs.jobs[pred][0].native_id == body["predecessor_soi"]
                ),
                "PREDECESSOR_NOT_ON_AIRCRAFT",
            )
        detail = canonical_bytes(
            {
                "team": team,
                "reason": body["reason"],
                "item_ref": body.get("item_ref"),
                "predecessor_job_id": pred,
                "predecessor_soi": refs.jobs[pred][0].native_id if pred else None,
                "notes": body["notes"],
                "plan_id": head.plan_id,
                "source_run_id": refs.source_run_id,
            }
        ).decode()
    return LifecycleEvent(
        **common,
        feed=_FEED,
        origin="REPORTED",
        kind=kind,
        work=refs.phase,
        job=job,
        person=refs.person,
        effective_at=effective,
        recorded_at=recorded,
        source_sequence=None,
        source_revision="1",
        verified=False,
        supersedes=None,
        evidence=(),
        detail=detail,
    ), None


def _receipt(fact):
    if isinstance(fact, LifecycleEvent):
        routes = (
            REPORT_ROUTES[strict_loads(fact.detail)["reason"]]
            if fact.kind == "REPORTED_BLOCKER"
            else ()
        )
        return {
            "status": "ok",
            "event_id": fact.id,
            "verified": False,
            "kind": fact.kind,
            "routes": routes,
        }
    if isinstance(fact, DisruptionClaim):
        return {
            "status": "ok",
            "goal_id": fact.goal_id,
            "claim_id": fact.id,
            "routes": _CLAIM_ROUTES[fact.cause],
        }
    if isinstance(fact, ExcusalDecision):
        return {
            "status": "ok",
            "goal_id": fact.goal_id,
            "decision_id": fact.id,
            "is_exception": fact.is_exception,
        }
    return {"status": "ok", "goal_id": fact.goal_id, "amendment_id": fact.id, "unit_id": fact.unit.id}


def _apply(services, run):
    cfg, scope, kind = services.settings, run.scope_key, run.kind
    _require(
        cfg.role == run.role == "evaluator"
        and cfg.scope_key == scope
        and kind in _GRANTS
        and run.run_id == digest_id("WRK", (kind, scope, run.idempotency_key)),
        "ROLE_MISMATCH",
        403,
    )
    request = strict_loads(run.request_payload)
    _fields(request, {"op", "body", "_server"})
    body, server = request["body"], request["_server"]
    _require(WORKER_KINDS.get(request["op"]) == (kind, run.role) and run.budget_seconds is None)
    # The HTTP handler pins a typed ID before enqueue. Do not reinterpret a job
    # number against a later revision if the plan changes while the worker waits.
    resolved_pred = None
    if kind == "reported_observation" and "predecessor_soi" in body:
        _require(type(server) is dict and "resolved_predecessor_job_id" in server)
        resolved_pred = require_id(server.pop("resolved_predecessor_job_id"), "JOB")
    authorize_command(services, kind, server, run.requested_by)
    _body(kind, body)
    _require(body["idempotency_key"] == run.idempotency_key)
    if kind == "amendment":
        _require(_in_scope(server, body["change"]["team"]), "OUT_OF_SCOPE", 403)
    now = services.clock.now()
    _require(now >= run.created_at, "CLOCK_ORDER")
    repo = Observations(services.repositories.plans.store)
    # A crash can leave the immutable fact committed with its worker still
    # running. A matching server envelope can recover the same receipt even
    # after the version, current plan or shift has advanced.
    key = run.run_id + ":" + run.request_sha
    if kind == "reported_observation":
        fact_id = digest_id("EVT", (scope, f"{_FEED}:{key}#1"))
        prior = repo.lifecycle_events(scope, now) if run.attempts > 1 else ()
    else:
        registry, history = registry_with_history(services, now)
        prefix, prior = {
            "disruption_claim": ("CLM", history.claims),
            "excusal_decision": ("DEC", history.decisions),
            "amendment": ("AMD", history.amendments),
        }[kind]
        fact_id = digest_id(prefix, (scope, key) if prefix == "AMD" else (scope, key, ""))
    for previous in prior:
        if previous.id == fact_id:
            _require(previous.source_key == key, "IDEMPOTENCY_CONFLICT", 409)
            return _receipt(previous)
    common = {"id": fact_id, "source_key": key, "observed_at": now, "ingested_at": now}
    if kind == "reported_observation":
        fact, goal = _report(services, server, body, common, run.created_at, resolved_pred)
    else:
        handler = {"disruption_claim": _claim, "excusal_decision": _decision, "amendment": _addition}[
            kind
        ]
        fact, goal = handler(services, server, body, registry, history, now, common)
    checkpoint(services, run)
    result = repo.append(scope, (fact,), goal=goal, expected_version=body.get("expected_version"))
    _require(not result.conflicts, "IDEMPOTENCY_CONFLICT", 409)
    return _receipt(fact)


def execute(services: Services, run: WorkerRun):
    """Consume only a claimed evaluator command. Never expose exception text."""
    try:
        return _apply(services, run)
    except SqlError as exc:
        if exc.code == "VERSION_CONFLICT":
            raise WorkerError("STALE_VERSION", 409) from None
        raise
    except (KeyError, TypeError, ValueError) as exc:
        code = str(exc) if isinstance(exc, ValueError) else ""
        if code == "OUT_OF_SCOPE":
            raise WorkerError("PHASE_NOT_FOUND", 404) from None
        if not re.fullmatch(r"[A-Z][A-Z_0-9]{0,63}", code):
            code = "INVALID_BODY"
        raise WorkerError(
            code, 403 if code in ("SELF_REVIEW", "AUTHORITY_NOT_REVIEWER") else 422
        ) from None


def review_queue(services: Services, scope: str, as_of: datetime | None = None, *, limit: int = 100):
    """A bounded, non-economic CLI page for authorized evaluation operators.

    The claim queue contains outstanding reviews only. Reported blockers
    are evidence for the indicated support teams, never inferred exceptions.
    """
    if services.settings.role != "evaluator" or scope != services.settings.scope_key:
        raise SqlError("ROLE_MISMATCH")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise SqlError("INVALID_LIMIT")
    repo = Observations(services.repositories.plans.store)
    if automatic_relief_enabled(services.policies.grading):
        pending, claim_count = (), 0
    else:
        pending, claim_count = repo.review_page(scope, as_of, limit=limit)
    reports, report_count = repo.reports_page(scope, as_of or services.clock.now(), limit=limit)
    claims = [
        {
            "claim_id": c.id,
            "goal_id": c.goal_id,
            "team": c.goal_team,
            "cause": c.cause,
            "attribution": c.attribution,
            "units": len(c.units),
            "reported_at": c.reported_at.isoformat(),
            "evidence_count": len(c.evidence),
            "review_track": "PLAN_CHURN" if c.cause == "PLAN_CHURN" else "STANDARD",
            "nominally_excusable": c.cause in NOMINALLY_EXCUSABLE,
            "routes": list(_CLAIM_ROUTES[c.cause]),
        }
        for c in pending
    ]
    blockers = []
    for event in reversed(reports):
        if event.feed != _FEED or event.origin != "REPORTED" or event.verified or not event.job:
            continue
        detail = strict_loads(event.detail)
        blockers.append(
            {
                "event_id": event.id,
                "reported_at": event.recorded_at.isoformat(),
                "line": event.job.line,
                "job_id": event.job.id,
                "phase_id": event.work.id if event.work else None,
                **{
                    k: detail[k]
                    for k in (
                        "team",
                        "plan_id",
                        "source_run_id",
                        "reason",
                        "item_ref",
                        "predecessor_job_id",
                    )
                },
                "routes": list(REPORT_ROUTES[detail["reason"]]),
            }
        )
    return {
        "status": "ok",
        "scope": scope,
        "claims": claims,
        "blockers": blockers,
        "counts": {"claims": claim_count, "blockers": report_count},
        "truncated": max(claim_count, report_count) > limit,
    }
