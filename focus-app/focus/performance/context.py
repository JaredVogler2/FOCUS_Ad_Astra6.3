"""Resolve the exact admitted inputs of a finalized plan for observation workers."""

from focus.data import publication_store
from focus.data.observation_store import Observations
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.publication import service


def _worker(services):
    if services.settings.role not in {"evaluator", "app"}:
        raise SqlError("ROLE_MISMATCH")
    return services.repositories.plans


def snapshot_for(services, snapshot_id):
    """No lookup by latest head. Verify the historical source under its original policy."""
    plans = _worker(services)
    cfg, policy = services.settings, services.policies.planning
    source = services.repositories.sources
    sealed = Snapshots(plans.store, max_payload_bytes=plans.limit).get_scoped(
        cfg.scope_key, snapshot_id
    )
    if sealed.scope != cfg.scope_key or sealed.policy_id != policy.policy_id:
        raise SqlError("SNAPSHOT_NOT_ADMITTED")
    evidence = source.read_evidence(sealed.source_run_id)
    snapshot = rebuild_from_run(
        sealed.source_run_id,
        source,
        policy,
        evidence.code_ref,
        settings=cfg,
        policy_set=services.policies,
    )
    if (
        snapshot.id != snapshot_id
        or snapshot.scope != cfg.scope_key
        or snapshot.namespace != cfg.mode.upper()
        or snapshot.payload.raw != sealed.payload.raw
    ):
        raise SqlError("SNAPSHOT_NOT_ADMITTED")
    return snapshot


def plan_inputs(services, plan_id):
    """A historical plan can remain authoritative after a newer publication."""
    plans, scope = _worker(services), services.settings.scope_key
    plan = publication_store.accepted_plan(plans, scope, plan_id)
    if plan.purpose != "EXECUTABLE" or not publication_store.finalization(
        plans, scope, plan.purpose, plan_id
    ):
        raise SqlError("PLAN_NOT_OF_RECORD")
    stage = publication_store.find_stage(plans, scope, stage_id=plan.stage_id)
    if (
        not stage
        or stage.candidate != plan.candidate_id
        or stage.sha != plan.content_sha
        or stage.purpose != plan.purpose
        or plan_id != digest_id("PLN", (stage.id, stage.sha, plan.key_id))
        or plan.readback_validation_id != service._id(stage.candidate, "READBACK", stage.sha, stage.id)
        or (services.settings.mode == "live" and plan.key_id.startswith("TEST-"))
    ):
        raise SqlError("ACCEPTED_PLAN_MISMATCH")
    doc, _ = service._signed_input(services, stage)
    candidate = doc["plan"]
    snapshot = snapshot_for(services, candidate.snapshot_id)
    if snapshot.source_run_id != stage.source:
        raise SqlError("ACCEPTED_PLAN_MISMATCH")
    return candidate, snapshot


def registry_with_history(services, as_of):
    from focus.performance.registry import load_registry

    store = _worker(services).store
    history = Observations(store).history(services.settings.scope_key, as_of)
    registry = load_registry(services, as_of)
    return registry.with_amendments(history.amendments), history
