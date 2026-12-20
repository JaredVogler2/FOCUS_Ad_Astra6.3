"""Reconcile A98, A161 and SQL delivery replay on the same isolated instance."""

import json
from importlib import import_module
from pathlib import Path

import pytest

audit = import_module("evidence.30.access_recheck.review")


def read():
    return json.loads(Path(__file__).with_name("receipt.json").read_bytes())


def test_independent_principal_and_login_proof():
    proof = read()
    audit.check(proof)
    assert proof["commit"].startswith("3ba0b1e")
    assert len(proof["reader_get"]) == 54


@pytest.mark.parametrize(
    "case", ["missing", "different", "scope", "counts", "grants", "payload", "skip", "provenance"]
)
def test_invalid_evidence_is_not_accepted(case):
    data = read()
    match case:
        case "missing":
            data["reader_get"].pop()
        case "different":
            data["reader_get"][0] = data["reader_get"][1]
        case "scope":
            data["non_signer_denials"]["usp_AcceptPlan"].pop("app")
        case "counts":
            data["batches"]["history"]["totals"]["passed"] -= 1
        case "grants":
            data["non_signer_denials"]["usp_FinalizePlanAcceptance"]["app"] = 230
        case "payload":
            data["payload_denials"]["web"]["PlanStage"] = 230
        case "skip":
            data["batches"]["web"]["totals"]["skipped"] = 1
        case "provenance":
            data["batches"]["history"]["commit"] = "wrong"
    with pytest.raises(ValueError):
        audit.check(data)
