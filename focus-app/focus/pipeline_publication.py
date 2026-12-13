"""Carry immutable evidence across the app, staging and signing boundaries."""

from focus.data import publication_store as records
from focus.data.sql import SqlError
from focus.publication import projections, service
from focus.publication.commands import _handoff


def _accepted(services, request, purpose):
    plans = services.repositories.plans
    stage = records.find_stage(plans, request.scope, key=request.pipeline_id + ":" + purpose)
    return records.accepted_for_stage(plans, request.scope, stage.id) if stage else None


def _recovery(services, request, purpose):
    plan = _accepted(services, request, purpose)
    if plan is None:
        return "SIGN"
    if records.finalization(services.repositories.plans, request.scope, purpose, plan.id):
        return "COMPLETION"
    try:
        _, _, verified = projections.verify(services, plan.id)
    except SqlError as exc:
        if exc.code != "PROJECTION_MANIFEST_MISSING_OR_MISMATCHED":
            raise
        return "READ_MODEL"
    return "FINALIZE" if verified else "READ_MODEL"


def _validate(services, request, candidate, purpose):
    try:
        ready = service.prepare_publication(
            services, candidate, purpose, pipeline_id=request.pipeline_id
        )
    except SqlError as exc:
        if exc.code in {
            "FINAL_VALIDATION_FAILED",
            "NO_VALID_FINAL_VALIDATION_FOR_THESE_BYTES",
            "NO_VALID_DETACHED_VALIDATION_FOR_THESE_BYTES",
        }:
            raise SqlError(purpose + "_INVALID") from None
        raise
    _handoff(services.settings, candidate, prepared=ready)
    digest = ready.expected.content_sha
    return {
        "candidate_id": candidate,
        "content_sha": digest,
        "valid": True,
        "validation_id": service._id(candidate, "FINAL", digest),
        "detached_validation_id": service._id(candidate, "DETACHED", digest),
        "violations": 0,
        "required_skips": 0,
    }


def _stage(services, request, key, purpose, validated, checkpoint):
    plans = services.repositories.plans
    candidate = validated["candidate_id"]
    existing = records.find_stage(plans, request.scope, key=key)
    prepared = None
    if existing:
        if (existing.candidate, existing.purpose, existing.sha) != (
            candidate,
            purpose,
            validated["content_sha"],
        ):
            raise SqlError("STAGE_IDEMPOTENCY_CONFLICT")
    else:
        prepared = _handoff(services.settings, candidate, limit=plans.limit)
        if prepared.expected.content_sha != validated["content_sha"]:
            raise SqlError("STAGE_REJECTED")
    result = service.Publisher(services, prepared=prepared, checkpoint=checkpoint).publish(
        candidate, purpose, key, until="readback"
    )
    if (
        result.content_sha != validated["content_sha"]
        or result.validation_id != validated["validation_id"]
        or result.detached_validation_id != validated["detached_validation_id"]
    ):
        raise SqlError("STAGE_REJECTED")
    return {
        "stage_id": result.stage_id,
        "candidate_id": candidate,
        "content_sha": result.content_sha,
        "readback_validation_id": result.readback_validation_id,
        "status": "READBACK",
    }


def _sign(services, request, key, purpose, staged, retry, checkpoint, accepted_by, completion_only):
    stage = records.find_stage(services.repositories.plans, request.scope, key=key)
    if not stage or (stage.id, stage.candidate, stage.sha, stage.purpose) != (
        staged["stage_id"],
        staged["candidate_id"],
        staged["content_sha"],
        purpose,
    ):
        raise SqlError("STAGE_REJECTED")
    if staged["readback_validation_id"] != service._id(
        stage.candidate, "READBACK", stage.sha, stage.id
    ):
        raise SqlError("STAGE_REJECTED")
    recovery = _recovery(services, request, purpose) if retry or completion_only else None
    if completion_only and recovery != "COMPLETION":
        raise SqlError("EXHAUSTED")
    if services.settings.mode == "fixture" and not accepted_by:
        accepted_by = "fixture-signer"
    result = service.Publisher(
        services, accepted_by=accepted_by, checkpoint=checkpoint, pipeline_id=request.pipeline_id
    ).recover(key)
    if not result.current or result.finalized_at is None:
        raise SqlError("HEAD_MOVED")
    body = {
        "plan_id": result.plan_id,
        "accepted_at_utc": result.accepted_at,
        "finalized_at_utc": result.finalized_at,
        "recovered_from": recovery,
        "manifest_sha": result.manifest_sha,
        "content_sha": result.content_sha,
        "head_version": result.head_version,
        "current": result.current,
        "row_counts": result.counts,
        "goals": result.goals,
        "units": result.units,
        "late": result.finalized_at > request.shift_start,
    }
    if purpose == "FORECAST":
        if not result.delivery or result.delivery.status == "REJECTED":
            raise SqlError("DELIVERY_RECEIPT_MISSING")
        body.update(
            delivery_observations=result.delivery.aircraft_observed,
            delivery_receipt=result.delivery.status,
        )
    return body


def _project(services, request, signed):
    from focus.workers import enqueue

    plan = signed["plan_id"]
    try:
        expected, actual, ok = projections.verify(services, plan)
    except SqlError as exc:
        if exc.code == "PROJECTION_MANIFEST_MISSING_OR_MISMATCHED":
            raise SqlError("READ_MODEL_MISMATCH") from None
        raise
    if not ok or expected != actual or signed["manifest_sha"] != actual:
        raise SqlError("READ_MODEL_MISMATCH")
    run, _ = enqueue(
        "twin_build", request.scope, "twin:" + plan, {"plan_id": plan}, "pipeline", services=services
    )
    return {
        "plan_id": plan,
        "verified": True,
        "manifest_sha": expected,
        "rehashed_sha": actual,
        "twin_worker_run_id": run.run_id,
    }


def publish_step(services, request, lease, inputs, *, checkpoint=None, accepted_by=None):
    action, suffix = lease.step.rsplit("_", 1)
    purpose = suffix.upper()
    key = request.pipeline_id + ":" + purpose
    if action == "validate":
        return _validate(services, request, inputs["schedule_" + suffix]["candidate_id"], purpose)
    if action == "stage_readback":
        return _stage(services, request, key, purpose, inputs["validate_" + suffix], checkpoint)
    if action == "sign_accept":
        return _sign(
            services,
            request,
            key,
            purpose,
            inputs["stage_readback_" + suffix],
            lease.attempts > 1,
            checkpoint,
            accepted_by,
            lease.completion_only,
        )
    if action == "project":
        return _project(services, request, inputs["sign_accept_" + suffix])
    raise SqlError("INVALID_STEP")
