"""Independent validation gate for whole-fleet candidates. No search state is trusted."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, fields
from hashlib import sha256

from focus.codec import canonical_bytes
from focus.contracts.planning import CheckCoverage, ValidationReceipt, ValidationViolation
from focus.ids import digest_id
from focus.validation.input import ValidationInput

VALIDATOR_VERSION = "focus-validator-2.0"
# Stage 15 core. Publication, incumbent, and acceptance checks enter at stage 18.
REQUIRED_CHECKS = ("V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9", "E_INVENTORY", "E_LINEAGE")
GATE_CHECKS = REQUIRED_CHECKS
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
}


class _Run:
    def __init__(self, plan):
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


def _chunks(value):
    """Canonical JSON with bounded temporary storage even for a fleet-sized tuple."""
    block = 128
    if type(value) is not tuple or len(value) <= block:
        yield canonical_bytes(value)
        return
    yield b"["
    for start in range(0, len(value), block):
        if start:
            yield b","
        # Preserve the canonical encoding of each complete list item.
        yield memoryview(canonical_bytes(value[start : start + block]))[1:-1]
    yield b"]"


def _hashes(plan, *, payload_stream=None):
    """Hash the full record and optionally emit its exact unsigned payload in one pass."""
    payload, record = sha256(b"{"), sha256(b"{")
    if payload_stream is not None:
        payload_stream.write(b"{")
    first, included = True, False
    for name in sorted(f.name for f in fields(plan) if f.init):
        shared = name not in plan.__hash_exclude__
        if not first:
            record.update(b",")
        if shared and included:
            payload.update(b",")
            if payload_stream is not None:
                payload_stream.write(b",")
        first = False
        included |= shared
        key = canonical_bytes(name) + b":"
        record.update(key)
        if shared:
            payload.update(key)
            if payload_stream is not None:
                payload_stream.write(key)
        for chunk in _chunks(getattr(plan, name)):
            record.update(chunk)
            if shared:
                payload.update(chunk)
                if payload_stream is not None:
                    payload_stream.write(chunk)
    payload.update(b"}")
    if payload_stream is not None:
        payload_stream.write(b"}")
    record.update(b"}")
    return payload.hexdigest(), record.hexdigest()


def _lineage(snapshot, policy, purpose, plan, run, plan_hash):
    run.counts["E_LINEAGE"] += 1
    checks = (
        (
            "SNAPSHOT_MISMATCH",
            plan.snapshot_id == snapshot.id and plan.receipt.get("snapshot_id") == snapshot.id,
        ),
        ("PURPOSE_MISMATCH", purpose == plan.purpose == plan.receipt.get("purpose")),
        ("SOURCE_RUN_MISMATCH", plan.receipt.get("source_run_id") == snapshot.source_run_id),
        ("SCOPE_MISMATCH", plan.receipt.get("scope") == snapshot.scope),
        (
            "POLICY_MISMATCH",
            snapshot.policy_id == policy.policy_id == plan.receipt.get("policy_id")
            and policy.semantic_sha == plan.receipt.get("policy_sha"),
        ),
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


def _checks(inp, plan, run):
    from focus.validation.assignments import check_assignments
    from focus.validation.dependencies import check_graph, check_inventory
    from focus.validation.duty import check_duty

    for checks, function in (
        (("V1", "V3", "V4", "V5"), check_assignments),
        (("V2", "V9"), check_graph),
        (("V6", "V7", "V8"), check_duty),
        (("E_INVENTORY",), check_inventory),
    ):
        try:
            function(inp, plan, run)
        except Exception as exc:  # noqa: BLE001 - unexpected failures require an invalid receipt
            run.skipped.update(dict.fromkeys(checks, type(exc).__name__))


def validate(
    snapshot,
    policy,
    plan,
    *,
    purpose=None,
    kind="FINAL",
    required=REQUIRED_CHECKS,
    incumbent=None,
    inp=None,
) -> ValidationReceipt:
    """Checks are additive. A caller cannot suppress a required gate with an empty list."""
    purpose = plan.purpose if purpose is None else purpose
    mandatory = tuple(dict.fromkeys((*REQUIRED_CHECKS, *required)))
    run = _Run(plan)
    plan_hash, digest = _hashes(plan)
    try:
        if inp is None:
            inp = ValidationInput.build(snapshot, policy, purpose)
        if (
            inp.snapshot is not snapshot
            or inp.policy.policy_id != policy.policy_id
            or inp.purpose != purpose
            or inp.snapshot_sha != snapshot.content_sha
        ):
            raise ValueError("VALIDATION_INPUT_MISMATCH")
        _lineage(snapshot, policy, purpose, plan, run, plan_hash)
        _checks(inp, plan, run)
    except Exception as exc:  # noqa: BLE001 - unexpected failures require an invalid receipt
        if str(exc) in ("SNAPSHOT_HASH_MISMATCH", "VALIDATION_INPUT_MISMATCH"):
            run.report("E_LINEAGE", str(exc), "PLAN", plan.id)
            run.counts["E_LINEAGE"] = 1
        else:
            run.skipped["E_LINEAGE"] = type(exc).__name__
        for check in mandatory:
            if check != "E_LINEAGE":
                run.skipped[check] = "input or lineage validation failed"
    coverage = {}
    for check in mandatory:
        reason = run.skipped.get(check)
        if check not in REQUIRED_CHECKS:
            reason = "required check not implemented"
        count = run.counts[check]
        status = "SKIPPED" if reason else ("CHECKED" if count else "VACUOUS")
        if check == "V6" and not reason:
            tools = "tool overlap VACUOUS (no tool source)"
            reason = tools if count else f"{_EMPTY[check]}, {tools}"
        coverage[check] = CheckCoverage(count, status, True, reason or ("" if count else _EMPTY[check]))
    skipped = sum(c.status == "SKIPPED" for c in coverage.values())
    errors = tuple(sorted(run.violations, key=lambda v: (v.check, v.code, v.entity_id, v.detail)))
    return ValidationReceipt(
        digest_id("VAL", (plan.id, kind, digest, VALIDATOR_VERSION)),
        plan.id,
        None,
        kind,
        snapshot.content_sha,
        policy.semantic_sha,
        plan.sha,
        digest,
        VALIDATOR_VERSION,
        {k: v.items for k, v in coverage.items()},
        coverage,
        errors,
        skipped,
        not errors and not skipped,
    )


def receipt_summary(receipt, limit=50) -> dict:
    return {
        "id": receipt.id,
        "candidate_id": receipt.candidate_id,
        "kind": receipt.kind,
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
