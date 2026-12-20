"""Independent validation gate for whole-fleet candidates. No search state is trusted."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import asdict, fields
from hashlib import sha256
from time import perf_counter_ns

from focus import plan_wire
from focus.codec import canonical_bytes, canonical_chunks
from focus.contracts.planning import CheckCoverage, ValidationReceipt, ValidationViolation
from focus.ids import digest_id
from focus.validation.input import ValidationInput

VALIDATOR_VERSION = "focus-validator-2.0"
REQUIRED_CHECKS = (
    "V1",
    "V2",
    "V3",
    "V4",
    "V5",
    "V6",
    "V7",
    "V8",
    "V9",
    "E_INVENTORY",
    "E_LINEAGE",
    "E_CS",
    "E_COMMITMENT",
    "E_ECONOMICS",
    "E_CAPABILITY",
)
GATE_CHECKS = tuple(c for c in REQUIRED_CHECKS if c != "E_COMMITMENT")
ARTIFACT_CHECKS = (*REQUIRED_CHECKS, "E_ARTIFACT")
_EMPTY = {
    "V1": "no crewed assignments",
    "V2": "no hard precedence edges",
    "V3": "no assignments requiring calendar validation",
    "V4": "no assignment intervals",
    "V5": "no assigned crews",
    "V6": "no person duty intervals",
    "V7": "no duty windows",
    "V8": "no pools",
    "V9": "no part releases or shortages",
    "E_INVENTORY": "empty job census",
    "E_CS": "no assigned jobs with a station",
    "E_COMMITMENT": "no accepted assignments to defend at this cut",
    "E_ECONOMICS": "empty aircraft census",
    "E_CAPABILITY": "no assignments to check for this purpose",
}


class _Run:
    def __init__(self, plan, kind="FINAL"):
        self.kind = kind
        self.plan = plan
        self.counts = Counter()
        self.skipped = {}
        self.violations = []
        self.groups = defaultdict(list)
        self.times = {}
        self.people = {}
        self.phase_ids = {}
        self.pool_ids = {}
        self.conditional = {}
        self.part_floors = {}

    def require_labels(self, node, labels):
        """Share the immutable label set across descendants until a new fact is encountered."""
        if not labels:
            return
        previous = self.conditional.get(node)
        if previous is None:
            self.conditional[node] = frozenset(labels)
        elif not previous.issuperset(labels):
            self.conditional[node] = previous.union(labels)

    def report(self, check, code, kind, ident, detail=""):
        self.violations.append(ValidationViolation(check, code, kind, ident, detail or code))

    def ident(self, key):
        if key not in self.phase_ids:
            self.phase_ids[key] = key.transport_id
        return self.phase_ids[key]

    def person(self, key):
        if key not in self.people:
            self.people[key] = key.transport_id
        return self.people[key]

    def pool(self, key):
        if key not in self.pool_ids:
            self.pool_ids[key] = key.transport_id
        return self.pool_ids[key]


def _unsigned(plan, record):
    """Feed the logical full record and emit just its unsigned fields."""
    record.update(b"{")
    yield b"{"
    first, included = True, False
    for name in sorted(f.name for f in fields(plan) if f.init):
        shared = name not in plan.__hash_exclude__
        if not first:
            record.update(b",")
        if shared and included:
            yield b","
        first = False
        included |= shared
        key = canonical_bytes(name) + b":"
        record.update(key)
        if shared:
            yield key
        for chunk in canonical_chunks(getattr(plan, name)):
            record.update(chunk)
            if shared:
                yield chunk
    record.update(b"}")
    yield b"}"


def _hashes(plan, *, payload_stream=None, limit=512 << 20, _capture=None):
    """Independently reconstruct both hashes, limiting writes before buffering."""
    record, payload = sha256(), sha256()
    chunks = plan_wire.unsigned_chunks(plan.receipt, _unsigned(plan, record))
    if payload_stream is not None:
        chunks = plan_wire.bounded(chunks, limit)
    # A local observer may stop retaining chunks. It never controls either digest.
    sink = payload_stream if payload_stream is not None else _capture
    for chunk in chunks:
        payload.update(chunk)
        if sink is not None:
            sink.write(chunk)
    return payload.hexdigest(), record.hexdigest()


def _lineage(snapshot, policy, purpose, plan, run, plan_hash):
    run.counts["E_LINEAGE"] += 1
    planning = plan.receipt.get("planning", {})
    checks = (
        (
            "MODE_MISMATCH",
            plan.mode == plan.receipt.get("mode")
            and isinstance(planning, Mapping)
            and planning.get("mode", plan.mode) == plan.mode
            and planning.get("ran", plan.mode) == plan.mode,
        ),
        (
            "SNAPSHOT_MISMATCH",
            plan.snapshot_id == snapshot.id and plan.receipt.get("snapshot_id") == snapshot.id,
        ),
        ("PURPOSE_MISMATCH", purpose == plan.purpose == plan.receipt.get("purpose")),
        (
            "SCENARIO_NAMESPACE_MISMATCH",
            # Decoder PATH probes may exercise forecast-like capacity on an
            # admitted cut. A final comparison always requires a separate copy.
            (snapshot.namespace != "SCENARIO" or purpose == "SCENARIO")
            and (purpose != "SCENARIO" or snapshot.namespace == "SCENARIO" or run.kind == "PATH")
            and ("scenario_priority" not in snapshot.sections or snapshot.namespace == "SCENARIO"),
        ),
        ("SOURCE_RUN_MISMATCH", plan.receipt.get("source_run_id") == snapshot.source_run_id),
        ("SCOPE_MISMATCH", plan.receipt.get("scope") == snapshot.scope),
        (
            "POLICY_MISMATCH",
            snapshot.policy_id == policy.policy_id == plan.receipt.get("policy_id")
            and policy.semantic_sha == plan.receipt.get("policy_sha"),
        ),
        ("PATH_NOT_PUBLISHABLE", run.kind == "PATH" or "path" not in plan.receipt),
        ("PLAN_HASH_MISMATCH", plan.sha == plan_hash and plan.id == "CND-" + plan.sha),
        (
            "UNTRUTHFUL_PROOF",
            not plan.global_optimality_proven
            and not plan.receipt.get("global_optimality_proven")
            and plan.receipt.get("proof", "HEURISTIC_NO_PROOF") == "HEURISTIC_NO_PROOF",
        ),
    )
    for code, passed in checks:
        if not passed:
            run.report("E_LINEAGE", code, "PLAN", plan.id)


def _checks(inp, plan, run, mandatory, incumbent, diagnostics):
    from focus.validation.assignments import check_assignments
    from focus.validation.capability import check_capability, check_cs
    from focus.validation.dependencies import check_graph, check_inventory
    from focus.validation.duty import check_duty
    from focus.validation.economics import check_economics

    def commitment(inp, plan, run):
        from focus.validation.commitments import check_commitments

        check_commitments(inp, plan, run, incumbent)

    for checks, function in (
        (("V1", "V3", "V4", "V5"), check_assignments),
        (("V2", "V9"), check_graph),
        (("V6", "V7", "V8"), check_duty),
        (("E_INVENTORY",), check_inventory),
        (("E_CS",), check_cs),
        (("E_COMMITMENT",), commitment),
        (("E_ECONOMICS",), check_economics),
        (("E_CAPABILITY",), check_capability),
    ):
        if checks[0] not in mandatory:
            continue
        started = perf_counter_ns()
        try:
            function(inp, plan, run)
        except Exception as exc:  # noqa: BLE001 - no exception may become an approval
            run.skipped.update(dict.fromkeys(checks, type(exc).__name__))
        if diagnostics is not None:
            diagnostics["+".join(checks)] = perf_counter_ns() - started


def _receipt(run, mandatory, *, candidate_id, kind, digest, snapshot_sha, policy_sha, stage_id=None):
    coverage = {}
    for check in mandatory:
        reason = run.skipped.get(check)
        if check not in ARTIFACT_CHECKS:
            reason = "required check not implemented"
        count = run.counts[check]
        if not count and not reason and check not in _EMPTY:
            reason = "no evidence of execution"
        status = "SKIPPED" if reason else ("CHECKED" if count else "VACUOUS")
        if check == "V6" and not reason:
            tools = "tool overlap VACUOUS (no tool source)"
            reason = tools if count else f"{_EMPTY[check]}, {tools}"
        coverage[check] = CheckCoverage(count, status, True, reason or ("" if count else _EMPTY[check]))
    skipped = sum(c.status == "SKIPPED" for c in coverage.values())
    errors = tuple(sorted(run.violations, key=lambda v: (v.check, v.code, v.entity_id, v.detail)))
    identity = (candidate_id, kind, digest, VALIDATOR_VERSION)
    if kind == "READBACK":
        if stage_id is None:
            raise ValueError("MISSING_READBACK_STAGE")
        identity += (stage_id,)
    elif stage_id is not None:
        raise ValueError("UNEXPECTED_STAGE_ID")
    return ValidationReceipt(
        digest_id("VAL", identity),
        candidate_id,
        stage_id,
        kind,
        snapshot_sha,
        policy_sha,
        candidate_id[4:],
        digest,
        VALIDATOR_VERSION,
        {k: v.items for k, v in coverage.items()},
        coverage,
        errors,
        skipped,
        not errors and not skipped,
    )


def artifact_failure(*, candidate_id, snapshot_sha, policy_sha, kind, artifact_sha, stage_id, code):
    """Bind even a malformed stream to its trusted candidate and the bytes examined."""
    run = _Run(None)
    run.counts["E_ARTIFACT"] = 1
    run.report("E_ARTIFACT", code, "PLAN", candidate_id)
    run.skipped.update(dict.fromkeys(REQUIRED_CHECKS, "unable to decode a canonical plan"))
    return _receipt(
        run,
        ARTIFACT_CHECKS,
        candidate_id=candidate_id,
        kind=kind,
        digest=artifact_sha,
        snapshot_sha=snapshot_sha,
        policy_sha=policy_sha,
        stage_id=stage_id,
    )


def validate(
    snapshot,
    policy,
    plan,
    *,
    purpose=None,
    kind="FINAL",
    required=(),
    incumbent=None,
    inp=None,
    diagnostics=None,
    assignment_id=None,
    current_snapshot=None,
    at=None,
    _capture=None,
) -> ValidationReceipt:
    """Check immutable planning decisions. Serialized artifacts require exact bytes and bindings."""
    if _capture is not None and kind != "FINAL":
        raise ValueError("UNEXPECTED_CANDIDATE_CAPTURE")
    if kind == "DISPATCH":
        from focus.validation.dispatch import validate_dispatch

        if not assignment_id or current_snapshot is None or at is None:
            raise ValueError("CURRENT_ACTION_REQUIRED")
        return validate_dispatch(
            snapshot,
            policy,
            plan,
            assignment_id=assignment_id,
            current_snapshot=current_snapshot,
            at=at,
            inp=inp,
            required=required,
            diagnostics=diagnostics,
        )
    if assignment_id is not None or current_snapshot is not None or at is not None:
        raise ValueError("UNEXPECTED_DISPATCH_INPUT")
    if kind not in {"PATH", "FINAL"}:
        raise ValueError("EXACT_ARTIFACT_OR_CURRENT_ACTION_REQUIRED")
    return _validate(
        snapshot,
        policy,
        plan,
        purpose=purpose,
        kind=kind,
        required=required,
        incumbent=incumbent,
        inp=inp,
        diagnostics=diagnostics,
        _capture=_capture,
    )


def _validate(
    snapshot,
    policy,
    plan,
    *,
    purpose=None,
    kind="FINAL",
    required=(),
    incumbent=None,
    inp=None,
    stage_id=None,
    artifact_sha=None,
    artifact_violations=(),
    artifact_candidate_id=None,
    diagnostics=None,
    _capture=None,
) -> ValidationReceipt:
    """Checks are additive. Timings in nanoseconds are kept out of deterministic receipts."""
    purpose = plan.purpose if purpose is None else purpose
    checks = GATE_CHECKS if kind == "PATH" else REQUIRED_CHECKS
    run = _Run(plan, kind)
    if artifact_sha is not None:
        if kind not in {"FINAL", "DETACHED", "READBACK"} or not artifact_candidate_id:
            raise ValueError("MISSING_ARTIFACT_BINDING")
        checks = ARTIFACT_CHECKS
        run.violations.extend(artifact_violations)
        run.counts["E_ARTIFACT"] = 1
        if artifact_candidate_id != plan.id:
            run.report("E_ARTIFACT", "CANDIDATE_MISMATCH", "PLAN", artifact_candidate_id)
    elif kind not in {"PATH", "FINAL"}:
        raise ValueError("MISSING_ARTIFACT_BINDING")
    mandatory = tuple(dict.fromkeys((*checks, *required)))
    start = perf_counter_ns()
    if _capture is None:
        plan_hash, digest = _hashes(plan)
    else:
        if kind != "FINAL" or artifact_sha is not None or stage_id is not None:
            raise ValueError("UNEXPECTED_CANDIDATE_CAPTURE")
        plan_hash, digest = _hashes(plan, _capture=_capture)
        _capture.hashed(plan_hash, digest)
    if diagnostics is not None:
        diagnostics["hash_plan"] = perf_counter_ns() - start
    try:
        start = perf_counter_ns()
        if inp is None:
            inp = ValidationInput.build(snapshot, policy, purpose)
        if (
            inp.snapshot is not snapshot
            or inp.policy.policy_id != policy.policy_id
            or inp.policy.semantic_sha != policy.semantic_sha
            or inp.purpose != purpose
            or inp.snapshot_sha != snapshot.content_sha
        ):
            raise ValueError("VALIDATION_INPUT_MISMATCH")
        if diagnostics is not None:
            diagnostics["input"] = perf_counter_ns() - start
        start = perf_counter_ns()
        _lineage(snapshot, policy, purpose, plan, run, plan_hash)
        if diagnostics is not None:
            diagnostics["E_LINEAGE"] = perf_counter_ns() - start
        _checks(inp, plan, run, mandatory, incumbent, diagnostics)
    except Exception as exc:  # noqa: BLE001 - only controlled identifiers may enter the record
        if str(exc) in ("SNAPSHOT_HASH_MISMATCH", "VALIDATION_INPUT_MISMATCH"):
            run.report("E_LINEAGE", str(exc), "PLAN", plan.id)
            run.counts["E_LINEAGE"] = 1
        else:
            run.skipped["E_LINEAGE"] = type(exc).__name__
        for check in mandatory:
            if check != "E_LINEAGE":
                run.skipped[check] = "input or lineage validation failed"
    return _receipt(
        run,
        mandatory,
        candidate_id=artifact_candidate_id or plan.id,
        kind=kind,
        digest=artifact_sha or digest,
        snapshot_sha=snapshot.content_sha,
        policy_sha=policy.semantic_sha,
        stage_id=stage_id,
    )


def receipt_summary(receipt, limit=50) -> dict:
    return {
        "id": receipt.id,
        "candidate_id": receipt.candidate_id,
        "kind": receipt.kind,
        "stage_id": receipt.stage_id,
        "valid": receipt.valid,
        "validator_version": receipt.validator_version,
        "snapshot_sha": receipt.snapshot_sha,
        "policy_sha": receipt.policy_sha,
        "plan_sha": receipt.plan_sha,
        "content_sha": receipt.content_sha,
        "check_counts": dict(receipt.check_counts),
        "coverage": {k: asdict(v) for k, v in receipt.coverage.items()},
        "required_skips": receipt.required_skips,
        "violation_count": len(receipt.violations),
        "violations": [asdict(v) for v in receipt.violations[:limit]],
    }


def persist_receipt(repositories, receipt, plan, stage_id=None, **options):
    from focus.validation.stored import persist_receipt as persist

    return persist(repositories, receipt, plan, stage_id, **options)


def validate_stored(services, candidate_id, *, kind="FINAL", persist=True, **options):
    from focus.validation.stored import validate_stored as recheck

    return recheck(services, candidate_id, kind=kind, persist=persist, **options)


def cli_validate(services, args, **options):
    from focus.validation.stored import cli_validate as check

    return check(services, args, **options)
