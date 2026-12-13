"""App-worker IE proposal handling (R11a-01, R11a-03). No standard or score updates."""

from focus.codec import strict_loads
from focus.data.ie_store import Proposal
from focus.ids import digest_id
from focus.performance.commands import authorize_command
from focus.web.command_api import check_ie_target, validate_ie_fields
from focus.web.operations import REGISTRY, validate_body
from focus.web.security import RequestContext
from focus.workers import WorkerError, checkpoint


def execute(services, run):
    cfg = services.settings
    if (
        not (cfg.role == run.role == "app" and cfg.scope_key == run.scope_key)
        or run.kind != "ie_review"
        or run.run_id != digest_id("WRK", (run.kind, run.scope_key, run.idempotency_key))
    ):
        raise WorkerError("ROLE_MISMATCH", 403)
    request = strict_loads(run.request_payload)
    op = REGISTRY["create_ie_review"]
    if (
        type(request) is not dict
        or request.keys() != {"op", "body", "_server"}
        or request["op"] != op.name
        or run.budget_seconds is not None
    ):
        raise WorkerError("INVALID_BODY", 422)
    person = authorize_command(
        services, run.kind, request["_server"], run.requested_by, grants=op.grants
    )
    body = validate_body(op, request["body"])
    validate_ie_fields(body)
    if body["idempotency_key"] != run.idempotency_key:
        raise WorkerError("INVALID_BODY", 422)
    if run.created_at > services.clock.now():
        raise WorkerError("CLOCK_ORDER", 409)
    proposal = Proposal(
        run.scope_key,
        body["job_id"],
        body["standard_revision"],
        body["proposal_kind"],
        run.requested_by,
        run.created_at,
        body["reason"],
        body["proposed_correction"],
    )
    store = services.repositories.plans.store
    # A retry after a crash must recover the immutable receipt even if the
    # active plan changed and the job has since left the building.
    if run.attempts == 1 or not proposal.persist(store, insert=False):
        check_ie_target(RequestContext(person, cfg, services, run.run_id), body)
        checkpoint(services, run)
        proposal.persist(store, insert=True)
    return {"status": "ok", "review_id": proposal.id, "affects_issued_goals": False}
