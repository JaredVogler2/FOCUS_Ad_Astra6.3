"""Worker boundaries for independently checked, crash-recoverable publication."""

from __future__ import annotations

from base64 import b64decode, b64encode
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from hashlib import sha256

from focus.codec import strict_loads
from focus.contracts.planning import PublishedPlan
from focus.data import publication_store as records
from focus.data.history_store import History
from focus.data.incumbent_lookup import lookup_incumbent
from focus.data.publication_projections import restore_purged
from focus.data.sql import SqlError
from focus.data.staging_snapshot import load_staging_snapshot
from focus.ids import digest_id, require_id
from focus.publication import projections, serializer, signing
from focus.publication.goals import freeze_document
from focus.validation.plan import VALIDATOR_VERSION
from focus.validation.publication import (
    ArtifactBindings,
    _plan_capability,
    _receipt_blockers,
    publication_capability,
    validate_artifact,
    validate_final_artifact,
)
from focus.validation.stored import load_cut, persist_receipt, validate_stored


@dataclass(frozen=True, slots=True)
class Prepared:
    """Private worker transfer. Only the hashes and receipt IDs belong in status reports."""

    raw: bytes = field(repr=False)
    expected: ArtifactBindings


@dataclass(frozen=True, slots=True)
class PublishResult:
    candidate_id: str
    purpose: str
    stage_id: str
    content_sha: str
    validation_id: str
    detached_validation_id: str
    readback_validation_id: str
    plan_id: str | None = None
    manifest_sha: str | None = None
    counts: dict | None = None
    accepted_at: datetime | None = None
    finalized_at: datetime | None = None
    head_version: int | None = None
    current: bool = False
    goals: int | None = None
    units: int | None = None
    delivery: object | None = None


def _require(ok, code):
    if not ok:
        raise SqlError(code)


def _id(candidate, kind, sha, stage=None):
    values = (candidate, kind, sha, VALIDATOR_VERSION)
    if kind == "READBACK":
        values += (stage,)
    return digest_id("VAL", values)


def _receipt_failure(kind):
    return (
        "NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES"
        if kind == "READBACK"
        else f"NO_VALID_{kind}_VALIDATION_FOR_THESE_BYTES"
    )


def _require_receipts(plans, plan, binding, *, stage):
    """Verify adjacent proofs of one freshly decoded candidate in their original order.

    read_document owns the closed, immutable tree (frozen records, tuples, frozensets,
    copied mapping proxies and scalars). Only scoped identifiers reach the repository.
    Neither plan nor digest crosses a readback, checkpoint or retry boundary here.
    """
    kinds = ("FINAL", "DETACHED") if stage is None else ("FINAL", "DETACHED", "READBACK")
    candidate = None
    for kind in kinds:
        bound = replace(binding, stage_id=stage.id) if kind == "READBACK" else binding
        identity = _id(plan.id, kind, bound.content_sha, bound.stage_id)
        try:
            receipt = plans.validation(bound.scope, identity)
        except SqlError as exc:
            if exc.code == "VALIDATION_NOT_FOUND":
                raise SqlError(_receipt_failure(kind)) from None
            raise
        if candidate is None:
            candidate = _plan_capability(plan)
        reasons, full = candidate
        blockers = _receipt_blockers(plan, receipt, kind, bound, full)
        _require(not reasons and not blockers, _receipt_failure(kind))


def _prior(services, snap, purpose):
    prior = lookup_incumbent(
        services,
        snap.scope,
        purpose,
        policy_id=snap.policy_id,
        cutoff=snap.cutoff,
        policy_sha=snap.policy.semantic_sha,
        namespaces={p.namespace for p in snap.sections["workforce"].people.values() if not p.synthetic},
    )
    _require(prior.head_id == snap.sections["incumbent"][purpose], "PLAN_HEAD_MOVED")
    return prior.plan or (prior if prior.head_id else None)


def _check_worker(services, plan):
    repos = services.repositories
    scope = services.settings.scope_key
    failure = "CANDIDATE_WORKER_MISMATCH"
    worker_id = records.candidate_worker(repos.plans, scope, plan.id)
    _require(worker_id and worker_id == plan.receipt.get("worker_run_id"), failure)
    worker = repos.worker_runs.get(worker_id, scope_key=scope, requested_by=None)
    _require(
        worker
        and worker.status == "completed"
        and worker.kind == "schedule"
        and worker.role == "app"
        and worker.result_receipt
        and not worker.error_code,
        failure,
    )
    result = strict_loads(worker.result_receipt)
    request = strict_loads(worker.request_payload)
    _require(
        result.get("status") == "ok"
        and result.get("candidate_id") == plan.id
        and result.get("worker_run_id") == worker_id
        and request.get("purpose") == plan.purpose
        and request.get("source_run") == plan.receipt["source_run_id"],
        failure,
    )


def _forecast_after_failure(services, pipeline_id, snapshot_id, candidate_id, *, stage=None):
    """Allow only this failed pipeline's own independently scheduled forecast."""
    from focus.data.runtime_store import Pipelines

    scope = services.settings.scope_key
    if stage is not None and stage.key != pipeline_id + ":FORECAST":
        return False
    repo = Pipelines(services.repositories.plans.store)
    request = repo.request(scope, pipeline_id)
    if request is None or strict_loads(request.payload)["part"] != "plan":
        return False
    rows = {step.name: step for step in repo.steps(scope, pipeline_id)}

    def output(name):
        row = rows.get(name)
        if (
            row
            and row.status == "completed"
            and row.receipt
            and sha256(row.receipt).hexdigest() == row.output_sha
        ):
            return strict_loads(row.receipt)
        return {}

    signer = rows.get("sign_accept_executable")
    return (
        signer is not None
        and signer.status in ("blocked", "failed")
        and output("acquire_admit").get("snapshot_id") == snapshot_id
        and output("schedule_forecast").get("candidate_id") == candidate_id
        and (stage is None or output("stage_readback_forecast").get("stage_id") == stage.id)
    )


def _order(services, purpose, snapshot_id, candidate_id, pipeline_id, *, stage=None):
    if purpose == "FORECAST":
        if pipeline_id and _forecast_after_failure(
            services, pipeline_id, snapshot_id, candidate_id, stage=stage
        ):
            return
        plans = services.repositories.plans
        scope = services.settings.scope_key
        head = plans.head(scope, "EXECUTABLE")
        _require(head, "EXECUTABLE_FIRST")
        prior = records.accepted_plan(plans, scope, head.plan_id)
        stage = records.find_stage(plans, scope, stage_id=prior.stage_id)
        _require(
            stage and stage.purpose == "EXECUTABLE" and stage.sha == prior.content_sha,
            "EXECUTABLE_FIRST",
        )
        proof = plans.validation(scope, prior.readback_validation_id)
        _require(
            proof.kind == "READBACK"
            and proof.valid
            and proof.stage_id == stage.id
            and proof.content_sha == stage.sha
            and "SNP-" + proof.snapshot_sha == snapshot_id,
            "EXECUTABLE_FIRST",
        )


def prepare_publication(services, candidate_id, purpose, *, pipeline_id=None):
    """Application worker. Never stages, signs or moves any head."""
    _require(services.settings.role == "app", "APP_ROLE_REQUIRED")
    scope = services.settings.scope_key
    repos = services.repositories
    sid, policy_sha, actual = repos.plans.candidate_binding(scope, candidate_id)
    _require(purpose in ("EXECUTABLE", "FORECAST") and purpose == actual, "PURPOSE_NOT_PUBLISHABLE")
    _require(policy_sha == services.policies.planning.semantic_sha, "POLICY_MISMATCH")
    _order(services, purpose, sid, candidate_id, pipeline_id)
    cut = load_cut(services, sid, purpose)
    snap = cut.snapshot
    head = repos.sources.head(scope)
    _require(head and head.run_id == snap.source_run_id, "SOURCE_HEAD_MOVED")
    plan, checked, error = validate_stored(services, candidate_id, cut=cut, persist=False)
    _require(
        not error and not publication_capability(plan, checked, kind="FINAL"), "FINAL_VALIDATION_FAILED"
    )
    _check_worker(services, plan)
    incumbent = _prior(services, snap, purpose)
    raw, expected = serializer.prepare_plan(plan, snap, incumbent=incumbent)
    _require(len(raw) <= repos.plans.limit, "PAYLOAD_TOO_LARGE")
    inputs = {
        "expected": expected,
        "snapshot": snap,
        "policy": snap.policy,
        "incumbent": incumbent,
        "inp": cut.inputs,
    }
    for kind in ("FINAL", "DETACHED"):
        proof = (
            validate_final_artifact(raw, **inputs)
            if kind == "FINAL"
            else validate_artifact(raw, kind=kind, **inputs)
        )
        persist_receipt(repos, proof, plan, scope=scope, at=max(services.clock.now(), snap.cutoff))
        _require(
            not publication_capability(plan, proof, kind=kind, expected=expected),
            f"NO_VALID_{kind}_VALIDATION_FOR_THESE_BYTES",
        )
    return Prepared(raw, expected)


def _result(stage):
    return PublishResult(
        stage.candidate,
        stage.purpose,
        stage.id,
        stage.sha,
        *(_id(stage.candidate, k, stage.sha, stage.id) for k in ("FINAL", "DETACHED", "READBACK")),
    )


def _document(services, stage, raw):
    """Authenticate the handoff against the immutable stage and the worker's receipts."""
    _require(stage.namespace == services.settings.mode.upper(), "SOURCE_MODE_MISMATCH")
    _require(sha256(raw).hexdigest() == stage.sha, "STAGE_PAYLOAD_SHA_MISMATCH")
    doc = serializer.read_document(raw)
    binding = serializer.bindings_from_document(doc, stage.sha)
    _require(
        (stage.candidate, stage.purpose, stage.source, stage.policy_sha, services.settings.scope_key)
        == (
            binding.candidate_id,
            binding.purpose,
            binding.source_run_id,
            binding.policy_sha,
            binding.scope,
        ),
        "STAGE_IDEMPOTENCY_CONFLICT",
    )
    _require(doc["capability"]["namespace"] == stage.namespace, "SOURCE_MODE_MISMATCH")
    _require(binding.policy_sha == services.policies.planning.semantic_sha, "POLICY_MISMATCH")
    return doc, binding


def _stage(services, key, candidate, purpose, transfer, checkpoint):
    plans = services.repositories.plans
    scope = services.settings.scope_key
    stage = records.find_stage(plans, scope, key=key)
    if stage:
        _require((stage.candidate, stage.purpose) == (candidate, purpose), "STAGE_IDEMPOTENCY_CONFLICT")
    if transfer is None:
        _require(stage, "PREPARED_PLAN_REQUIRED")
        raw = plans.read_stage(scope, stage.id)
        doc, expected = _document(services, stage, raw)
    else:
        raw, expected = transfer.raw, transfer.expected
        _require(
            (candidate, purpose, scope, None)
            == (expected.candidate_id, expected.purpose, expected.scope, expected.stage_id),
            "ARTIFACT_BINDING_MISMATCH",
        )
        _require(
            type(raw) is bytes and sha256(raw).hexdigest() == expected.content_sha,
            "STAGE_PAYLOAD_SHA_MISMATCH",
        )
        doc = serializer.read_document(raw)
        _require(
            expected == serializer.bindings_from_document(doc, expected.content_sha),
            "ARTIFACT_BINDING_MISMATCH",
        )
    plan = doc["plan"]
    # Release the first decoded labels, goals and incumbent before hydrating
    # the snapshot and independently decoding the bytes read back from staging.
    del doc
    _require_receipts(plans, plan, expected, stage=None)
    if stage:
        _require(stage.sha == expected.content_sha, "STAGE_IDEMPOTENCY_CONFLICT")
        if transfer is not None:
            _require(plans.read_stage(scope, stage.id) == raw, "READBACK_BYTES_DIFFER")
        bound = replace(expected, stage_id=stage.id)
        try:
            receipt = plans.validation(scope, _id(candidate, "READBACK", stage.sha, stage.id))
        except SqlError as exc:
            if exc.code != "VALIDATION_NOT_FOUND":
                raise
        else:
            # Already read back, even if another plan has since superseded it.
            # Recovery confirms exactly this immutable stage. It cannot move a head.
            _require(
                not publication_capability(plan, receipt, kind="READBACK", expected=bound),
                "NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES",
            )
            return _result(stage)
    snap = load_staging_snapshot(services, plan.snapshot_id)
    incumbent = _prior(services, snap, purpose)
    if not stage:
        ident = plans.stage(
            scope,
            candidate,
            purpose,
            expected.policy_sha,
            key,
            raw,
            max(services.clock.now(), snap.cutoff),
        )
        checkpoint("stage")
        stage = records.find_stage(plans, scope, key=key)
        _require(
            stage and stage.id == ident and stage.sha == expected.content_sha,
            "STAGE_IDEMPOTENCY_CONFLICT",
        )
        back = plans.read_stage(scope, stage.id)
        _require(back == raw, "READBACK_BYTES_DIFFER")
    else:
        back = raw
    bound = replace(expected, stage_id=stage.id)
    proof = validate_artifact(
        back, kind="READBACK", expected=bound, snapshot=snap, policy=snap.policy, incumbent=incumbent
    )
    persist_receipt(
        services.repositories,
        proof,
        plan,
        stage.id,
        scope=scope,
        at=max(services.clock.now(), stage.created_at),
    )
    _require(
        not publication_capability(plan, proof, kind="READBACK", expected=bound),
        "NO_CLEAN_READBACK_VALIDATION_FOR_THESE_BYTES",
    )
    checkpoint("readback")
    return _result(stage)


def _signed_input(services, stage):
    plans = services.repositories.plans
    scope = services.settings.scope_key
    raw = records.signer_bytes(plans, scope, stage)
    doc, binding = _document(services, stage, raw)
    _require_receipts(plans, doc["plan"], binding, stage=stage)
    envelope = signing.plan_envelope(
        scope, stage.purpose, binding.source_sha, stage.policy_sha, stage.sha
    )
    return doc, envelope


def _project(services, plan, model, key, *, restore=False):
    envelope = signing.display_envelope(plan.id, plan.projection_manifest_sha)
    signature = signing.sign(envelope, key)
    _require(signing.verify(envelope, signature, key), "SIGNATURE_VERIFY_FAILED")
    plans = services.repositories.plans
    args = (plan.scope, plan.id, model, key.key_id, signature)
    if not restore or not restore_purged(plans, *args):
        plans.write_read_model(*args, max(services.clock.now(), plan.accepted_at))
    # Insertion of the six tables and their signed counts is a single transaction.
    outcome = projections.verify(services, plan.id)
    _require(
        outcome == (plan.projection_manifest_sha, plan.projection_manifest_sha, True),
        "READ_MODEL_MISMATCH",
    )
    return outcome


def _authenticated(plan, stage, envelope, key):
    _require(
        plan.stage_id == stage.id
        and plan.candidate_id == stage.candidate
        and plan.purpose == stage.purpose
        and plan.content_sha == stage.sha
        and plan.readback_validation_id == _result(stage).readback_validation_id
        and plan.key_id == key.key_id
        and signing.verify(envelope, b64decode(plan.signature, validate=True), key),
        "SIGNATURE_VERIFY_FAILED",
    )


def rebuild_display(services, plan_id):
    """Signer only. Rebuild exactly the authenticated rows without changing heads or goals."""
    cfg = services.settings
    _require(cfg.role == "signer", "SIGNER_ROLE_REQUIRED")
    plans = services.repositories.plans
    plan = records.accepted_plan(plans, cfg.scope_key, plan_id)
    stage = records.find_stage(plans, cfg.scope_key, stage_id=plan.stage_id)
    _require(stage, "STAGE_NOT_FOUND")
    doc, envelope = _signed_input(services, stage)
    key = signing.KeyProvider(cfg, services.policies.planning).get()
    _authenticated(plan, stage, envelope, key)
    model = projections.rows_from_document(doc)
    _require(
        projections.manifest(plan_id, model)[1] == plan.projection_manifest_sha, "READ_MODEL_MISMATCH"
    )
    return _project(services, plan, model, key, restore=True)


def _deliver(services, plan, model):
    from focus.engine.delivery import DeliveryCommitments

    commitments = DeliveryCommitments(
        History(services.repositories.plans.store),
        plan.scope,
        services.policies.planning,
        clock=services.clock,
    )
    if commitments.purpose != plan.purpose:
        return None
    dates = {
        r["LineNumber"]: (
            r["FinishUtc"].astimezone(commitments.zone).date() if r["FinishUtc"] is not None else None
        )
        for r in model["PlanAircraftOutcome"]
    }
    return commitments.record_accepted_plan(plan.id, dates)


class Publisher:
    """One configured principal per instance. The CLI cannot elevate app or web identities."""

    def __init__(
        self,
        services,
        *,
        prepared=None,
        accepted_by=None,
        checkpoint=None,
        key_provider=None,
        pipeline_id=None,
    ):
        self.services = services
        self.prepared = prepared
        self.accepted_by = accepted_by
        self.checkpoint = checkpoint or (lambda _step: None)
        self.key_provider = key_provider
        self.pipeline_id = pipeline_id

    def publish(self, candidate_id, purpose, idempotency_key, *, until):
        require_id(candidate_id, "CND")
        _require(purpose in ("EXECUTABLE", "FORECAST"), "PURPOSE_NOT_PUBLISHABLE")
        _require(
            type(idempotency_key) is str
            and 0 < len(idempotency_key) <= 128
            and idempotency_key.isascii()
            and idempotency_key.isprintable()
            and idempotency_key == idempotency_key.strip(),
            "INVALID_STAGE_KEY",
        )
        cfg = self.services.settings
        if until == "readback":
            _require(cfg.role == "stager", "STAGER_ROLE_REQUIRED")
            return _stage(
                self.services, idempotency_key, candidate_id, purpose, self.prepared, self.checkpoint
            )
        _require(until == "accepted" and cfg.role == "signer", "SIGNER_ROLE_REQUIRED")
        stage = records.find_stage(self.services.repositories.plans, cfg.scope_key, key=idempotency_key)
        _require(stage, "STAGE_NOT_FOUND")
        _require(
            (candidate_id, purpose) == (stage.candidate, stage.purpose), "STAGE_IDEMPOTENCY_CONFLICT"
        )
        return self._accept(stage)

    def recover(self, idempotency_key):
        cfg = self.services.settings
        _require(cfg.role in ("stager", "signer"), "ROLE_MISMATCH")
        stage = records.find_stage(self.services.repositories.plans, cfg.scope_key, key=idempotency_key)
        _require(stage, "STAGE_NOT_FOUND")
        return self.publish(
            stage.candidate,
            stage.purpose,
            idempotency_key,
            until="accepted" if cfg.role == "signer" else "readback",
        )

    def _authority(self):
        cfg = self.services.settings
        mode = self.services.policies.planning.str("publication.auto_accept")
        if not self.accepted_by:
            _require(mode == "PROTECTED_AUTOMATIC" and cfg.auto_accept, "ACCEPTOR_REQUIRED")
            return "protected-automatic"
        _require(
            isinstance(self.accepted_by, str)
            and self.accepted_by.strip()
            and len(self.accepted_by.encode("utf-16-le")) <= 256
            and self.accepted_by.isprintable(),
            "INVALID_ACCEPTOR",
        )
        return self.accepted_by

    def _accept(self, stage):
        services = self.services
        cfg = services.settings
        scope = cfg.scope_key
        plans = services.repositories.plans
        policy = services.policies.planning
        doc, envelope = _signed_input(services, stage)
        existing = records.accepted_for_stage(plans, scope, stage.id)
        finished = records.finalization(plans, scope, stage.purpose, existing.id) if existing else None
        previous = plans.head(scope, stage.purpose)
        if not finished:
            _require(
                (previous.plan_id if previous else None) == doc["prior_plan_id"], "PLAN_HEAD_MOVED"
            )
            _order(
                services,
                stage.purpose,
                doc["plan"].snapshot_id,
                stage.candidate,
                self.pipeline_id,
                stage=stage,
            )
        subject = existing.accepted_by if existing else self._authority()
        key = (self.key_provider or signing.KeyProvider(cfg, policy)).get()
        if key.key_id.startswith("TEST-") and stage.purpose == "EXECUTABLE":
            _require(stage.namespace == "FIXTURE", "TEST_KEY_CANNOT_ACCEPT_LIVE_EXECUTABLE_PLAN")
        if existing:
            _authenticated(existing, stage, envelope, key)
            plan_id = existing.id
            signature = existing.signature
            at = existing.accepted_at
        else:
            plan_id = digest_id("PLN", (stage.id, stage.sha, key.key_id))
            signed = signing.sign(envelope, key)
            _require(signing.verify(envelope, signed, key), "SIGNATURE_VERIFY_FAILED")
            signature = b64encode(signed).decode("ascii")
            self.checkpoint("sign")
            at = max(services.clock.now(), stage.created_at)
        result = _result(stage)
        target = doc["plan"].receipt["planning"]["target_shift"]
        day = target["date"]
        shift = (day if type(day) is date else date.fromisoformat(day), target["number"])
        model = projections.rows_from_document(doc)
        counts, manifest_sha = projections.manifest(plan_id, model)
        goals = (
            freeze_document(doc, plan_id, at, services.policies.grading)
            if stage.purpose == "EXECUTABLE"
            else ()
        )
        del doc
        plan = PublishedPlan(
            plan_id,
            stage.id,
            stage.candidate,
            result.readback_validation_id,
            scope,
            stage.purpose,
            stage.sha,
            key.key_id,
            signature,
            manifest_sha,
            subject,
            at,
        )
        _require(not existing or plan == existing, "PLAN_ID_REUSED_WITH_DIFFERENT_CONTENT")
        plans.accept(plan, goals, target_shift=shift)
        _require(records.accepted_plan(plans, scope, plan.id) == plan, "ACCEPTANCE_RECEIPT_MISMATCH")
        self.checkpoint("accept")
        _project(services, plan, model, key)
        self.checkpoint("read_model")
        self.checkpoint("manifest")
        if not finished:
            version = plans.finalize(
                scope,
                plan.id,
                previous.version if previous else 0,
                max(services.clock.now(), plan.accepted_at),
            )
            self.checkpoint("finalize")
            finished = records.finalization(plans, scope, stage.purpose, plan.id)
            _require(finished and finished[0] == version, "FINALIZE_READBACK_FAILED")
        head = plans.head(scope, stage.purpose)
        current = bool(head and head.plan_id == plan.id and head.version == finished[0])
        # Replaying an older publication after supersession must never create new observations.
        delivery = _deliver(services, plan, model) if current else None
        self.checkpoint("client_timeout")
        return replace(
            result,
            plan_id=plan.id,
            manifest_sha=manifest_sha,
            counts=counts,
            accepted_at=at,
            finalized_at=finished[1],
            head_version=finished[0],
            current=current,
            goals=len(goals),
            units=sum(len(g.units) for g in goals),
            delivery=delivery,
        )
