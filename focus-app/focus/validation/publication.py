"""Independent checks of exact detached and staged publication bytes."""

from __future__ import annotations

from dataclasses import fields
from hashlib import sha256

from focus import plan_wire
from focus.codec import _convert, canonical_chunks, require_hashes, strict_loads
from focus.contracts.planning import CandidatePlan, FrozenGoal, ValidationReceipt, ValidationViolation
from focus.contracts.runs import EvidenceRef
from focus.data.incumbent_lookup import IncumbentPlan
from focus.data.typed_batches import batch_readers
from focus.ids import digest_id
from focus.validation.bindings import (
    GRAPH_FIELDS,
    ArtifactBindings,
    artifact_bytes,
    draft_matches,
    goals_match,
    lineage,
    projection_labels,
    references_match,
    wire_sha,
    worker_matches,
)
from focus.validation.decode import (
    CandidateDecodeError,
    PlanBatches,
    candidate_crews,
    decode_candidate_object,
)
from focus.validation.plan import (
    ARTIFACT_CHECKS,
    REQUIRED_CHECKS,
    VALIDATOR_VERSION,
    _hashes,
    _validate,
    artifact_failure,
)

__all__ = [
    "ArtifactBindings",
    "artifact_bytes",
    "publication_capability",
    "validate_artifact",
    "validate_final_artifact",
]

# Same raw-byte boundary as the plan repository. Reject before JSON expansion.
_MAX_BYTES = 512 * 1024 * 1024
_LINEAGE_CODES = {
    "artifact_type": "ARTIFACT_TYPE",
    "scope": "SCOPE_MISMATCH",
    "purpose": "PURPOSE_MISMATCH",
    "capability": "CAPABILITY_MISMATCH",
    "source_run_id": "SOURCE_RUN_MISMATCH",
    "source_sha": "SOURCE_HASH_MISMATCH",
    "manifest_sha": "MANIFEST_MISMATCH",
    "policy_id": "POLICY_MISMATCH",
    "policy_sha": "POLICY_MISMATCH",
    "timezone": "TIMEZONE_MISMATCH",
    "hard_edges": "GRAPH_LINEAGE_MISMATCH",
    "rework_links": "GRAPH_LINEAGE_MISMATCH",
    "cs_facts": "CS_LINEAGE_MISMATCH",
    "obligation_dates": "OBLIGATION_DATES_MISMATCH",
}
_REQUIRED_FIELDS = _LINEAGE_CODES.keys() | {"plan", "goal_hashes"}
_PUBLICATION_FIELDS = _REQUIRED_FIELDS | {
    "publication_version",
    "labels",
    "goal_drafts",
    "incumbent",
    "prior_plan_id",
    "worker_run_id",
    "grading_policy_id",
    "grading_policy_sha",
}


def _canonical(doc, raw):
    # Compare the exact bytes, without allocating a second full encoded artifact.
    pos = 0
    chunks = (
        plan_wire.publication_chunks(doc, _MAX_BYTES)
        if raw.startswith(plan_wire.PUBLICATION_START)
        else canonical_chunks(doc)
    )
    for chunk in chunks:
        if not raw.startswith(chunk, pos):
            return False
        pos += len(chunk)
    return pos == len(raw)


def _read_incumbent(value):
    """Resolve the assignment schema once per document, keeping all record checks."""
    return batch_readers({"incumbent": IncumbentPlan})["incumbent"](value)


def _decode(raw, expected):
    if type(raw) is not bytes or len(raw) > _MAX_BYTES:
        raise CandidateDecodeError("ARTIFACT_UNDECODABLE")
    framed = raw.startswith(plan_wire.PUBLICATION_START)
    doc = (
        plan_wire.read_framed(raw, publication=True, batch=PlanBatches(("plan",)))
        if framed
        else strict_loads(raw)
    )
    if type(doc) is not dict:
        raise CandidateDecodeError("ARTIFACT_TYPE")
    operational = expected is None or expected.worker_run_id is not None
    if operational:
        if (
            doc.keys() != _PUBLICATION_FIELDS
            or type(doc["publication_version"]) is not int
            or doc["publication_version"] not in (1, 2)
            or type(doc["goal_drafts"]) is not list
            or type(doc["labels"]) is not dict
        ):
            raise CandidateDecodeError("ARTIFACT_UNDECODABLE")
        for field in GRAPH_FIELDS:
            item = doc[field]
            if doc["publication_version"] == 1:
                if type(item) is not list:
                    raise CandidateDecodeError("ARTIFACT_UNDECODABLE")
            elif (
                type(item) is not dict
                or item.keys() != {"count", "sha256"}
                or type(item["count"]) is not int
                or not 0 <= item["count"] < 2**63
            ):
                raise CandidateDecodeError("ARTIFACT_UNDECODABLE")
            else:
                try:
                    require_hashes(item["sha256"])
                except ValueError:
                    raise CandidateDecodeError("ARTIFACT_UNDECODABLE") from None
    else:
        required = _REQUIRED_FIELDS | {"goals"}
        if (
            not required <= doc.keys()
            or doc.keys() - required - {"incumbent"}
            or type(doc["goals"]) is not list
        ):
            raise CandidateDecodeError("ARTIFACT_UNDECODABLE")
    if type(doc["goal_hashes"]) is not list:
        raise CandidateDecodeError("ARTIFACT_UNDECODABLE")
    candidate = doc.pop("plan")
    try:
        doc["plan"] = decode_candidate_object(candidate)
    except CandidateDecodeError as exc:
        # A changed crew with a stale CND digest is also a precise A48 failure.
        if expected is not None and exc.code == "PLAN_HASH_MISMATCH" and type(candidate) is dict:
            crew = candidate_crews(candidate)
            if wire_sha(crew) != expected.crew_sha:
                raise CandidateDecodeError("CREW_MISMATCH") from None
        raise
    del candidate
    if framed and (not operational or doc["publication_version"] != 2):
        raise CandidateDecodeError("NON_CANONICAL")
    if operational and framed != plan_wire.is_dense(doc["plan"].receipt):
        raise CandidateDecodeError("NON_CANONICAL")
    # The outer byte comparison must include the *typed* nested records. A
    # matching fingerprint alone cannot prove their schema. Keep checking the
    # candidate if an optional projection is malformed, reporting both faults.
    malformed = []
    for name, schema in (("goals", tuple[FrozenGoal, ...]), ("incumbent", IncumbentPlan)):
        if name in doc:
            try:
                doc[name] = (
                    _read_incumbent(doc[name])
                    if schema is IncumbentPlan
                    else _convert(doc[name], schema, True)
                )
            except (ValueError, TypeError, OverflowError, RecursionError):
                malformed.append(name)
    if not _canonical(doc, raw):
        raise CandidateDecodeError("NON_CANONICAL")
    return doc, malformed


def _findings(doc, malformed, received_sha, expected, snapshot, policy, incumbent=None):
    """Compare bindings to both the artifact and the independent same-run facts."""
    errors = []

    def violation(code, field):
        errors.append(ValidationViolation("E_ARTIFACT", code, "PLAN", expected.candidate_id, field))

    for field in malformed:
        violation("ARTIFACT_UNDECODABLE", field)
    if received_sha != expected.content_sha:
        violation("ARTIFACT_HASH_MISMATCH", "content_sha")
    if expected.purpose not in ("EXECUTABLE", "FORECAST"):
        violation("PURPOSE_NOT_PUBLISHABLE", "purpose")
    if "path" in doc["plan"].receipt:
        violation("PATH_NOT_PUBLISHABLE", "plan.receipt.path")
    # The trusted snapshot is the only graph authority. This runs independently
    # on the application cut and on the stager's typed readback, even for an
    # artifact with a new, internally consistent outer hash.
    facts = lineage(snapshot, policy, expected.purpose, version=doc.get("publication_version", 1))
    for field, code in _LINEAGE_CODES.items():
        source = facts[field]
        # Wire equality avoids treating true, 1 and a numeric string as aliases.
        if getattr(expected, field, source) != source or wire_sha(doc[field]) != wire_sha(source):
            violation(code, field)
            if _unknown_lineage_keys(field, source, doc[field]):
                violation("ARTIFACT_UNDECODABLE", field)
    if wire_sha(tuple(a.crew for a in doc["plan"].assignments)) != expected.crew_sha:
        violation("CREW_MISMATCH", "assignments.crew")
    if expected.worker_run_id is not None:
        hashes = tuple(wire_sha(goal) for goal in doc["goal_drafts"])
        _publication_checks(doc, expected, snapshot, policy, incumbent, violation)
    else:
        hashes = tuple(wire_sha(goal) for goal in doc["goals"])
        if (
            "goals" in malformed
            or hashes != expected.goal_hashes
            or not goals_match(snapshot, doc["plan"], facts["obligation_dates"], doc["goals"])
        ):
            violation("GOALS_MISMATCH", "goals")
    if tuple(doc["goal_hashes"]) != hashes or hashes != expected.goal_hashes:
        violation("GOAL_HASH_MISMATCH", "goal_hashes")
    if (
        "incumbent" in malformed
        or (wire_sha(doc["incumbent"]) if "incumbent" in doc else None) != expected.incumbent_sha
        or ("incumbent" in doc and not draft_matches(snapshot, policy, doc["plan"], doc["incumbent"]))
    ):
        violation("INCUMBENT_MISMATCH", "incumbent")
    return tuple(errors)


def _publication_checks(doc, expected, snapshot, policy, incumbent, violation):
    """Reconstruct stage 19 projection facts while the current role still has a snapshot."""
    from focus.publication.goals import goal_drafts, tier_facts
    from focus.valuation.priority import validate_tiers

    plan = doc["plan"]
    if doc["worker_run_id"] != expected.worker_run_id or not worker_matches(
        plan, snapshot, policy, expected
    ):
        violation("WORKER_RECEIPT_MISMATCH", "worker_run_id")
    if doc["prior_plan_id"] != snapshot.sections["incumbent"][expected.purpose]:
        violation("INCUMBENT_MISMATCH", "prior_plan_id")
    if not references_match(plan, snapshot, incumbent):
        violation("UNKNOWN_REFERENCE", "plan")
    grading = snapshot.grading_policy if expected.purpose == "EXECUTABLE" else None
    if doc["grading_policy_id"] != (grading.policy_id if grading else None) or doc[
        "grading_policy_sha"
    ] != (grading.semantic_sha if grading else None):
        violation("GRADING_POLICY_MISMATCH", "grading_policy_id")
    try:
        valid_labels = (
            wire_sha(doc["labels"]) == expected.labels_sha
            and wire_sha(projection_labels(plan, snapshot, incumbent)) == expected.labels_sha
        )
    except (ValueError, KeyError, AttributeError, TypeError):
        # The full checks still run on a decodable plan whose projections are impossible.
        valid_labels = False
    if not valid_labels:
        violation("LABELS_MISMATCH", "labels")
    try:
        drafts = doc["goal_drafts"]
        tiers = tier_facts(drafts)
        if not validate_tiers(plan, snapshot, tiers) or tuple(drafts) != goal_drafts(
            plan, snapshot, tiers
        ):
            violation("GOALS_MISMATCH", "goal_drafts")
    except (ValueError, TypeError, KeyError, AttributeError):
        violation("GOALS_MISMATCH", "goal_drafts")


def _unknown_lineage_keys(field, source, actual):
    """Diagnose unknown fields in changed declarations without decoding an edge twice."""
    if field == "capability":
        return isinstance(actual, dict) and not actual.keys() <= source.keys()
    if field not in ("hard_edges", "rework_links", "cs_facts") or not isinstance(actual, list):
        return False
    keys = {f.name for f in fields(source[0]) if f.init} if source else set()
    evidence = {f.name for f in fields(EvidenceRef) if f.init}
    for item in actual:
        if not isinstance(item, dict) or not item.keys() <= keys:
            return True
        for ref in item.get("evidence", ()):
            if not isinstance(ref, dict) or not ref.keys() <= evidence:
                return True
    return False


def _artifact(raw, kind, expected, snapshot, policy, incumbent, inp):
    if kind == "READBACK" and expected.stage_id is None:
        raise ValueError("MISSING_READBACK_STAGE")
    if kind != "READBACK" and expected.stage_id is not None:
        raise ValueError("UNEXPECTED_STAGE_ID")
    if type(raw) is not bytes:
        raise TypeError("PAYLOAD_BYTES_REQUIRED")
    digest = sha256(raw).hexdigest()
    try:
        doc, malformed = _decode(raw, expected)
        findings = _findings(doc, malformed, digest, expected, snapshot, policy, incumbent)
        plan = doc.pop("plan")
        del doc
    except Exception as exc:  # noqa: BLE001 - no decoder failure may become an approval
        code = exc.code if isinstance(exc, CandidateDecodeError) else "ARTIFACT_UNDECODABLE"
        return artifact_failure(
            candidate_id=expected.candidate_id,
            snapshot_sha=expected.source_sha,
            policy_sha=expected.policy_sha,
            kind=kind,
            artifact_sha=digest,
            stage_id=expected.stage_id,
            code=code,
        )
    return _validate(
        snapshot,
        policy,
        plan,
        purpose=expected.purpose,
        kind=kind,
        incumbent=incumbent,
        inp=inp,
        stage_id=expected.stage_id,
        artifact_sha=digest,
        artifact_candidate_id=expected.candidate_id,
        artifact_violations=findings,
    )


def validate_final_artifact(
    raw_bytes: bytes, *, expected: ArtifactBindings, snapshot, policy, incumbent=None, inp=None
) -> ValidationReceipt:
    """Q03-03. Bind the pre-stage FINAL receipt to the serialized plan, including tiers."""
    return _artifact(raw_bytes, "FINAL", expected, snapshot, policy, incumbent, inp)


def validate_artifact(
    raw_bytes: bytes,
    *,
    kind: str,
    expected: ArtifactBindings,
    snapshot,
    policy,
    incumbent=None,
    inp=None,
) -> ValidationReceipt:
    """R18.6. Always rerun every check against the decoded candidate."""
    if kind not in ("DETACHED", "READBACK"):
        raise ValueError("ARTIFACT_KIND_REQUIRED")
    return _artifact(raw_bytes, kind, expected, snapshot, policy, incumbent, inp)


def publication_capability(
    plan: CandidatePlan,
    receipt: ValidationReceipt | None,
    *,
    kind=None,
    expected: ArtifactBindings | None = None,
) -> list[str]:
    """Return all blockers. Supply kind and trusted byte bindings at each publication boundary."""
    reasons, full = _plan_capability(plan)
    return reasons + _receipt_blockers(plan, receipt, kind, expected, full)


def _plan_capability(plan):
    """Always recompute from this candidate, including the full record and unsigned wire."""
    reasons = []
    if plan.purpose not in ("EXECUTABLE", "FORECAST"):
        reasons.append("PURPOSE_NOT_PUBLISHABLE")
    if "path" in plan.receipt:
        reasons.append("PATH_NOT_PUBLISHABLE")
    if plan.purpose == "EXECUTABLE":
        if any(a.conditional_reasons for a in plan.assignments):
            reasons.append("CONDITIONAL_IN_EXECUTABLE")
        if any(c.person.namespace.startswith("virtual:") for a in plan.assignments for c in a.crew):
            reasons.append("SYNTHETIC_IN_EXECUTABLE")
    payload, full = _hashes(plan)
    if payload != plan.sha or plan.id != "CND-" + payload:
        reasons.append("PLAN_HASH_MISMATCH")
    return reasons, full


def _receipt_blockers(plan, receipt, kind, expected, full):
    if receipt is None:
        return ["MISSING_RECEIPT"]
    if not isinstance(receipt, ValidationReceipt):
        return ["INVALID_RECEIPT"]
    reasons = []
    if receipt.kind not in ("FINAL", "DETACHED", "READBACK") or (
        kind is not None and receipt.kind != kind
    ):
        reasons.append("RECEIPT_KIND_MISMATCH")
    if not receipt.valid or receipt.violations:
        reasons.append("INVALID_RECEIPT")
    if receipt.required_skips:
        reasons.append("REQUIRED_SKIPS")
    artifact = (
        receipt.kind in ("DETACHED", "READBACK")
        or expected is not None
        or "E_ARTIFACT" in receipt.coverage
    )
    mandatory = ARTIFACT_CHECKS if artifact else REQUIRED_CHECKS
    if any(
        check not in receipt.coverage
        or not receipt.coverage[check].required
        or receipt.coverage[check].status == "SKIPPED"
        or receipt.check_counts.get(check) != receipt.coverage[check].items
        or (receipt.coverage[check].status == "VACUOUS" and not receipt.coverage[check].reason)
        or (check in ("E_LINEAGE", "E_ARTIFACT") and receipt.coverage[check].status != "CHECKED")
        for check in mandatory
    ):
        reasons.append("INCOMPLETE_COVERAGE")
    if (
        receipt.candidate_id != plan.id
        or receipt.plan_sha != plan.sha
        or "SNP-" + receipt.snapshot_sha != plan.snapshot_id
        or receipt.policy_sha != plan.receipt.get("policy_sha")
        or (not artifact and receipt.content_sha != full)
    ):
        reasons.append("FOREIGN_RECEIPT")
    identity = (plan.id, receipt.kind, receipt.content_sha, VALIDATOR_VERSION)
    if receipt.kind == "READBACK":
        identity += (receipt.stage_id,)
    if (receipt.stage_id is not None) != (receipt.kind == "READBACK"):
        reasons.append("RECEIPT_STAGE_MISMATCH")
    if receipt.validator_version != VALIDATOR_VERSION or receipt.id != digest_id("VAL", identity):
        reasons.append("RECEIPT_ID_MISMATCH")
    if expected is not None:
        if expected.stage_id != receipt.stage_id:
            reasons.append("RECEIPT_STAGE_MISMATCH")
        if expected.content_sha != receipt.content_sha:
            reasons.append("ARTIFACT_HASH_MISMATCH")
        if (
            (
                expected.worker_run_id is not None
                and expected.worker_run_id != plan.receipt.get("worker_run_id")
            )
            or expected.candidate_id != plan.id
            or expected.purpose != plan.purpose
            or expected.source_sha != receipt.snapshot_sha
            or expected.policy_sha != receipt.policy_sha
            or expected.policy_id != plan.receipt.get("policy_id")
            or expected.source_run_id != plan.receipt.get("source_run_id")
            or expected.scope != plan.receipt.get("scope")
        ):
            reasons.append("ARTIFACT_BINDING_MISMATCH")
    return reasons
