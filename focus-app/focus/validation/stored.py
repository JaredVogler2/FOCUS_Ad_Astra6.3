"""Validate exactly the scoped candidate read from storage against its sealed source cut."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from focus.commands import InvalidArguments, _guard, _Parser
from focus.config import load_settings
from focus.data.fixture_access import fixture_store
from focus.data.incumbent_lookup import lookup_incumbent
from focus.data.payloads import PayloadError
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_builder import AdmissionError, rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from focus.ids import digest_id, require_id
from focus.runtime import build_services
from focus.validation.input import ValidationInput
from focus.validation.plan import (
    ARTIFACT_CHECKS,
    GATE_CHECKS,
    REQUIRED_CHECKS,
    VALIDATOR_VERSION,
    receipt_summary,
    validate,
)


@dataclass(frozen=True, slots=True)
class StoredCut:
    """A verified source cut for an explicit batch. The accepted head is always read again."""

    snapshot: object
    inputs: ValidationInput
    store: object


def load_cut(services, snapshot_id, purpose):
    cfg, repos = services.settings, services.repositories
    if cfg.role != "app":
        raise SqlError("APP_ROLE_REQUIRED")
    policy = services.policies.planning
    # Scope precedes source/payload reads even when a caller guesses an existing SNP.
    plans = repos.plans
    stored = Snapshots(plans.store, max_payload_bytes=plans.limit).get_scoped(
        cfg.scope_key, snapshot_id
    )
    if stored.scope != cfg.scope_key or stored.policy_id != policy.policy_id:
        raise SqlError("SNAPSHOT_NOT_ADMITTED")
    evidence = repos.sources.read_evidence(stored.source_run_id)
    snapshot = rebuild_from_run(
        stored.source_run_id,
        repos.sources,
        policy,
        evidence.code_ref,
        settings=cfg,
        policy_set=services.policies,
    )
    if (
        snapshot.id != snapshot_id
        or snapshot.payload.raw != stored.payload.raw
        or snapshot.scope != cfg.scope_key
    ):
        raise SqlError("SNAPSHOT_NOT_ADMITTED")
    return StoredCut(snapshot, ValidationInput.build(snapshot, policy, purpose), plans.store)


def persist_receipt(
    repositories,
    receipt,
    plan,
    stage_id=None,
    *,
    scope=None,
    at=None,
    assignment_id=None,
    current_source_run_id=None,
):
    """Write all findings, including failures. Re-read the exact receipt before returning."""
    if receipt.stage_id != stage_id or (receipt.kind == "READBACK") != (stage_id is not None):
        raise SqlError("VALIDATION_STAGE_MISMATCH")
    scope = scope or plan.receipt.get("scope")
    if not scope or receipt.candidate_id != plan.id or receipt.plan_sha != plan.sha:
        raise SqlError("VALIDATION_LINEAGE_MISMATCH")
    mandatory = GATE_CHECKS if receipt.kind == "PATH" else REQUIRED_CHECKS
    if receipt.kind in {"READBACK", "DETACHED"}:
        mandatory = ARTIFACT_CHECKS
    identity = (plan.id, receipt.kind, receipt.content_sha, VALIDATOR_VERSION)
    if stage_id:
        identity += (stage_id,)
    if receipt.kind == "DISPATCH":
        from focus.validation.dispatch import DISPATCH_CHECKS

        if not assignment_id or not current_source_run_id:
            raise SqlError("CURRENT_ACTION_REQUIRED")
        require_id(assignment_id, "ASG")
        require_id(current_source_run_id, "RUN")
        identity += (assignment_id, current_source_run_id)
        mandatory = DISPATCH_CHECKS
    elif assignment_id is not None or current_source_run_id is not None:
        raise SqlError("UNEXPECTED_DISPATCH_INPUT")
    if (
        receipt.validator_version != VALIDATOR_VERSION
        or receipt.id != digest_id("VAL", identity)
        or any(k not in receipt.coverage or not receipt.coverage[k].required for k in mandatory)
    ):
        raise SqlError("VALIDATION_LINEAGE_MISMATCH")
    plans = repositories.plans
    plans.record_validation(scope, receipt, at or datetime.now(UTC))
    if plans.validation(scope, receipt.id) != receipt:
        raise SqlError("VALIDATION_READBACK_FAILED")


def validate_stored(services, candidate_id, *, kind="FINAL", persist=True, cut=None):
    """Never hydrate a previous verdict. Trust the stored projection for the expected purpose."""
    from focus.validation.decode import decode_candidate

    if services.settings.role != "app":
        raise SqlError("APP_ROLE_REQUIRED")
    if kind != "FINAL":
        raise ValueError("STORED_FINAL_REQUIRED")
    scope = services.settings.scope_key
    plans = services.repositories.plans
    snapshot_id, policy_sha, purpose = plans.candidate_binding(scope, candidate_id)
    if policy_sha != services.policies.planning.semantic_sha:
        raise SqlError("POLICY_MISMATCH")
    raw = plans.read_candidate(scope, candidate_id)
    plan = decode_candidate(raw, candidate_id=candidate_id)
    if cut is None:
        cut = load_cut(services, snapshot_id, purpose)
    snap, inp = cut.snapshot, cut.inputs
    if (
        cut.store is not plans.store
        or snap.scope != scope
        or snap.id != snapshot_id
        or inp.purpose != purpose
    ):
        raise SqlError("VALIDATION_INPUT_MISMATCH")
    incumbent = None
    if inp.rules.commitment_enabled and purpose in {"FORECAST", "EXECUTABLE"}:
        lookup = lookup_incumbent(
            services,
            scope,
            purpose,
            policy_id=snap.policy_id,
            policy_sha=policy_sha,
            cutoff=snap.cutoff,
            namespaces={
                p.namespace for p in snap.sections["workforce"].people.values() if not p.synthetic
            },
        )
        incumbent = lookup.plan or (lookup if lookup.head_id else None)
    receipt = validate(
        snap, services.policies.planning, plan, purpose=purpose, kind=kind, inp=inp, incumbent=incumbent
    )
    if persist:
        persist_receipt(
            services.repositories, receipt, plan, scope=scope, at=max(services.clock.now(), snap.cutoff)
        )
    return plan, receipt, None if receipt.valid else "FINAL_VALIDATION_FAILED"


def cli_validate(services, args, *, cut=None):
    from focus.validation.decode import CandidateDecodeError

    try:
        _, receipt, reason = validate_stored(services, args.candidate, kind=args.kind, cut=cut)
    except CandidateDecodeError as exc:
        return {"status": "error", "code": exc.code, "reason": exc.reason}
    except (AdmissionError, PayloadError, SqlError) as exc:
        return {"status": "error", "code": exc.code}
    result = {"status": "ok" if receipt.valid else "error", **receipt_summary(receipt)}
    if reason:
        result["code"] = reason
    return result


@_guard
def command(argv):
    parser = _Parser("validate")
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--all-required", action="store_true", help="All FINAL checks always run.")
    parser.add_argument("--kind", choices=("FINAL",), default="FINAL")
    args = parser.parse_args(argv)
    try:
        require_id(args.candidate, "CND")
    except ValueError:
        raise InvalidArguments() from None
    cfg = load_settings()
    if cfg.role != "app":
        return {"status": "unavailable", "code": "APP_ROLE_REQUIRED"}
    store = fixture_store(cfg)
    if store is None:
        return {"status": "unavailable", "code": "DISPOSABLE_REPLICA_REQUIRED"}
    return cli_validate(build_services(cfg, repositories=RuntimeRepositories(store)), args)
