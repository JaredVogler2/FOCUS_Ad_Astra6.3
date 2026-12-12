from dataclasses import FrozenInstanceError
from datetime import UTC, datetime

import pytest

from focus.codec import CodecError, canonical_bytes, decode_canonical
from focus.contracts.runs import EvidenceRef
from focus.reasons import REASONS, RuleDecision


def test_domain_failures_have_stable_documented_codes():
    expected = {
        "NAIVE_DATETIME",
        "INTERVAL_EMPTY_OR_REVERSED",
        "NONFINITE_NUMBER",
        "FLOAT_NOT_ALLOWED",
        "DUPLICATE_JSON_KEY",
        "UNKNOWN_FIELD",
        "SCHEMA_VERSION_UNSUPPORTED",
        "IDENTITY_COLLISION",
        "REVISION_CONFLICT",
        "UNKNOWN_ID_PREFIX",
        "NATIVE_KEY_ALTERED",
    }
    for code in expected:
        assert REASONS[code].status is None
    assert "ID_COLLISION" not in REASONS
    assert all(r.namespace and r.description for r in REASONS.values())
    with pytest.raises(TypeError):
        REASONS["UNREVIEWED"] = REASONS["WORKDAY"]
    with pytest.raises(FrozenInstanceError):
        REASONS["REQUIREMENTS_UNKNOWN"].status = "allowed"


@pytest.mark.parametrize(
    "code,status",
    [
        ("CERT_BUNDLE_HELD", "allowed"),
        ("REQUIREMENTS_UNKNOWN", "unknown"),
        ("NONWORKING_DAY", "denied"),
        ("DISPATCH_OK", "allowed"),
    ],
)
def test_decision_preserves_status_and_code(code, status):
    outcome = RuleDecision(code, status, "", ())
    assert outcome.status == status
    assert outcome.code == code
    assert outcome.evidence == ()
    assert canonical_bytes(outcome) == canonical_bytes(
        {"code": code, "status": status, "reason": "", "evidence": []}
    )
    with pytest.raises(FrozenInstanceError):
        outcome.status = "allowed"


@pytest.mark.parametrize(
    "code,error",
    [
        ("NEW_RULE", "UNKNOWN_REASON_CODE"),
        ("NONWORKING_DAY", "REASON_STATUS_MISMATCH"),
        ("REQUIREMENTS_UNKNOWN", "REASON_STATUS_MISMATCH"),
        ("IDENTITY_COLLISION", "REASON_STATUS_MISMATCH"),
    ],
)
def test_unknown_denied_and_failure_codes_cannot_grant_permission(code, error):
    with pytest.raises(CodecError) as caught:
        RuleDecision(code, "allowed", "", ())
    assert caught.value.code == error


def test_rule_decision_rejects_malformed_status_and_evidence():
    with pytest.raises(ValueError):
        RuleDecision("WORKDAY", "ALLOWED", "", ())
    with pytest.raises(ValueError):
        RuleDecision("WORKDAY", "allowed", "", ("no reference",))


def test_rule_decision_evidence_round_trip():
    sha = "4" * 64
    ref = EvidenceRef(
        "DS-" + sha, 0, None, sha, sha, sha, datetime(2026, 1, 1, tzinfo=UTC), None, "RUN-" + sha
    )
    decision = RuleDecision("CERT_BUNDLE_NOT_HELD", "denied", "missing (A:NOT_HELD)", (ref,))
    assert decode_canonical(canonical_bytes(decision), RuleDecision) == decision
