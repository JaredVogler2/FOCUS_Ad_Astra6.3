"""Dense operational publications must bind the entire independent graph."""

from dataclasses import replace
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.ids import digest_id
from focus.publication import serializer
from focus.validation.decode import CandidateDecodeError
from focus.validation.plan import ARTIFACT_CHECKS
from focus.validation.publication import validate_artifact, validate_final_artifact
from tests.integration.test_publication_serializer import demo
from tests.integration.test_publication_service import recover_at, second

__all__ = ["demo"]
FIELDS = ("hard_edges", "rework_links")


def _compact(data, purpose, monkeypatch):
    snap, staging, results = data
    plan, old, old_binding = results[purpose]
    with monkeypatch.context() as scope:
        scope.setattr(serializer, "_GRAPH_REFERENCE_JOBS", len(plan.dispositions))
        raw, binding = serializer.prepare_plan(plan, snap)
        assert serializer.decode_plan(old, staging, expected=old_binding) == plan
    assert binding == replace(old_binding, content_sha=sha256(raw).hexdigest())
    assert len(raw) < len(old)
    return raw, binding


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_all_gates_bind_complete_lineage_in_source_order(demo, purpose, monkeypatch):
    snap, staging, results = demo
    plan, old, _ = results[purpose]
    raw, binding = _compact(demo, purpose, monkeypatch)
    current = serializer.read_document(raw)
    assert current["publication_version"] == 2
    assert serializer.decode_plan(raw, staging, expected=binding) == plan
    assert canonical_bytes(current) == raw
    reference = strict_loads(old)
    assert reference["publication_version"] == 1
    for field in FIELDS:
        rows = reference[field]
        assert current[field] == {
            "count": len(rows),
            "sha256": sha256(canonical_bytes(rows)).hexdigest(),
        }
        reference[field] = current[field]
    reference["publication_version"] = 2
    assert canonical_bytes(reference) == raw
    final = validate_final_artifact(raw, expected=binding, snapshot=snap, policy=snap.policy)
    detached = validate_artifact(
        raw, kind="DETACHED", expected=binding, snapshot=snap, policy=snap.policy
    )
    stage = replace(binding, stage_id=digest_id("STG", binding.content_sha))
    read = validate_artifact(
        raw, kind="READBACK", expected=stage, snapshot=staging, policy=staging.policy
    )
    for proof in (final, detached, read):
        assert proof.valid and not proof.required_skips and not proof.violations
        assert set(proof.coverage) == set(ARTIFACT_CHECKS)
        assert proof.check_counts["V2"] > 0 and proof.check_counts["E_ARTIFACT"] > 0


@pytest.mark.parametrize("field", FIELDS)
def test_resealed_missing_and_changed_links_fail_independent_checks(demo, monkeypatch, field):
    snap, staging, results = demo
    raw, binding = _compact(demo, "EXECUTABLE", monkeypatch)
    rows = strict_loads(results["EXECUTABLE"][1])[field]
    assert rows
    altered = [dict(rows[0], evidence=[]), *rows[1:]]
    if altered == rows:
        altered = [*rows, rows[0]]
    for damaged in (rows[:-1], altered):
        doc = strict_loads(raw)
        doc[field]["sha256"] = sha256(canonical_bytes(damaged)).hexdigest()
        doc[field]["count"] = len(damaged)
        wire = canonical_bytes(doc)
        claim = replace(binding, content_sha=sha256(wire).hexdigest())
        for kind, source in (("DETACHED", snap), ("READBACK", staging)):
            trusted = (
                claim
                if kind == "DETACHED"
                else replace(claim, stage_id=digest_id("STG", claim.content_sha))
            )
            proof = validate_artifact(
                wire, kind=kind, expected=trusted, snapshot=source, policy=source.policy
            )
            assert not proof.valid
            assert "GRAPH_LINEAGE_MISMATCH" in {v.code for v in proof.violations}
    doc = strict_loads(raw)
    doc[field]["count"] += 1
    with pytest.raises(CandidateDecodeError, match="GRAPH_LINEAGE_MISMATCH"):
        serializer.decode_plan(canonical_bytes(doc), snap)


def test_wrong_versions_aliases_and_unknown_fields_fail_closed(demo, monkeypatch):
    raw, _ = _compact(demo, "EXECUTABLE", monkeypatch)
    prior = strict_loads(demo[2]["EXECUTABLE"][1])
    doc = strict_loads(raw)
    for version in (True, 1, 0, 3, None, "2"):
        with pytest.raises(CandidateDecodeError):
            serializer.read_document(canonical_bytes(dict(doc, publication_version=version)))
    field = "hard_edges"
    for replacement in (
        prior[field],
        None,
        {},
        dict(doc[field], extra=None),
        dict(doc[field], sha256="A" * 64),
        *(dict(doc[field], count=value) for value in (True, "1", -1, 2**63)),
    ):
        with pytest.raises(CandidateDecodeError):
            serializer.read_document(canonical_bytes(dict(doc, hard_edges=replacement)))


def test_recovery_to_compact_stage_preserves_prior_goals_and_incumbent(tmp_path, monkeypatch):
    monkeypatch.setattr(serializer, "_GRAPH_REFERENCE_JOBS", 1)
    trial = second(tmp_path / "cuts")
    assert serializer.read_document(trial[3].raw)["publication_version"] == 2
    # A future writer threshold change cannot alter a stored stage's bytes.
    monkeypatch.setattr(serializer, "_GRAPH_REFERENCE_JOBS", 10**9)
    result = recover_at(trial, "stage")
    assert result["repeat_stable"] and result["old_goals_unchanged"] > 0
    assert not result["old_replay_became_current"]
