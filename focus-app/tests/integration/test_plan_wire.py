"""Stored fleet candidates through independent stage readback, retry and defense."""

from dataclasses import fields, replace
from hashlib import sha256
from io import BytesIO

import pytest

from focus import plan_wire
from focus.codec import CodecError, canonical_bytes, content_sha256, strict_loads
from focus.data import dense_snapshot
from focus.data.incumbent_lookup import _decode as incumbent
from focus.engine.projections import decision_digest
from focus.ids import digest_id
from focus.publication import serializer
from focus.validation.decode import CandidateDecodeError, decode_candidate
from focus.validation.plan import ARTIFACT_CHECKS, _hashes
from focus.validation.publication import validate_artifact, validate_final_artifact
from tests.integration.test_publication_serializer import demo
from tests.integration.test_publication_service import recover_at, second

__all__ = ["demo"]


def unsigned(plan):
    return {
        f.name: getattr(plan, f.name)
        for f in fields(plan)
        if f.init and f.name not in plan.__hash_exclude__
    }


def dense(plan):
    payload = unsigned(plan)
    payload["receipt"] = dict(plan.receipt, candidate_encoding=plan_wire.CANDIDATE)
    wire = b"".join(plan_wire.candidate_chunks(payload))
    return decode_candidate(wire), wire


def frame(doc, start):
    return b"".join(dense_snapshot.framed_parts((canonical_bytes(doc),), start, plan_wire._FRAME_BYTES))


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_typed_candidate_and_all_publication_gates(demo, purpose, monkeypatch):
    snap, staging, results = demo
    plan, original, _ = results[purpose]
    monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 4096)
    current, raw = dense(plan)
    assert len(strict_loads(raw)["frames"]) > 1
    assert raw.startswith(plan_wire.CANDIDATE_START)
    assert raw == canonical_bytes(strict_loads(raw))
    assert current.sha == content_sha256(current) == sha256(raw).hexdigest()
    assert current.id == "CND-" + current.sha
    assert current.receipt["decision_digest"] == decision_digest(current) == decision_digest(plan)
    assert current.assignments == plan.assignments and current.duties == plan.duties
    assert current.dispositions == plan.dispositions
    assert current.aircraft_outcomes == plan.aircraft_outcomes
    assert current.commitment_results == plan.commitment_results
    assert decode_candidate(canonical_bytes(current)) == current
    stream = BytesIO()
    assert _hashes(current, payload_stream=stream, limit=len(raw)) == (
        current.sha,
        sha256(canonical_bytes(current)).hexdigest(),
    )
    assert stream.getvalue() == raw
    with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
        _hashes(current, payload_stream=BytesIO(), limit=len(raw) - 1)
    assert decode_candidate(canonical_bytes(unsigned(plan))) == plan
    with pytest.raises(CandidateDecodeError, match="PLAN_HASH_MISMATCH"):
        decode_candidate(raw, candidate_id=plan.id)

    signed_body, binding = serializer.prepare_plan(current, snap)
    assert signed_body.startswith(plan_wire.PUBLICATION_START)
    assert len(signed_body) < len(original)
    assert binding.content_sha == sha256(signed_body).hexdigest()
    doc = serializer.read_document(signed_body)
    assert doc["publication_version"] == 2 and doc["plan"] == current
    assert incumbent(signed_body) == doc["incumbent"]
    assert serializer.decode_plan(signed_body, staging, expected=binding) == current
    assert b"".join(plan_wire.publication_chunks(doc, len(signed_body))) == signed_body
    with pytest.raises(CodecError, match="PAYLOAD_TOO_LARGE"):
        b"".join(plan_wire.publication_chunks(doc, len(signed_body) - 1))
    final = validate_final_artifact(signed_body, expected=binding, snapshot=snap, policy=snap.policy)
    detached = validate_artifact(
        signed_body, kind="DETACHED", expected=binding, snapshot=snap, policy=snap.policy
    )
    staged = replace(binding, stage_id=digest_id("STG", binding.content_sha))
    readback = validate_artifact(
        signed_body, kind="READBACK", expected=staged, snapshot=staging, policy=staging.policy
    )
    for check in (final, detached, readback):
        assert check.valid and not check.required_skips and not check.violations
        assert set(check.coverage) == set(ARTIFACT_CHECKS)
        assert check.plan_sha == current.sha and check.content_sha == binding.content_sha


def test_strict_encoding_and_framing(demo, monkeypatch):
    snap, _, results = demo
    plan = results["EXECUTABLE"][0]
    monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 4096)
    current, raw = dense(plan)
    start = plan_wire.CANDIDATE_START
    alternate = dict(current.receipt, candidate_encoding="unknown")
    for bad in (
        frame(unsigned(plan), start),
        canonical_bytes(unsigned(current)),
        frame(current, start),
        frame(dict(unsigned(current), receipt=alternate), start),
        frame(unsigned(current), plan_wire.PUBLICATION_START),
        dense_snapshot.encode(unsigned(current)),
        raw.replace(b'"offset":0', b'"offset":1', 1),
        raw[:-1],
        raw + b"\n",
        raw + raw,
        raw.replace(b'"schema_version":2', b'"schema_version":3'),
        raw.replace(b'"raw_sha256":"', b'"raw_sha256":"0', 1),
    ):
        with pytest.raises(CandidateDecodeError):
            decode_candidate(bad)
    body, binding = serializer.prepare_plan(current, snap)
    logical = plan_wire.read_framed(body, publication=True)
    original = logical["plan"]["assignments"][0]["crew"][0]["qualification_sha"]
    logical["plan"]["assignments"][0]["crew"][0]["qualification_sha"] = (
        "0" * 64 if original != "0" * 64 else "1" * 64
    )
    damaged = frame(logical, plan_wire.PUBLICATION_START)
    altered = replace(binding, content_sha=sha256(damaged).hexdigest())
    proof = validate_artifact(
        damaged, kind="DETACHED", expected=altered, snapshot=snap, policy=snap.policy
    )
    assert not proof.valid and "CREW_MISMATCH" in {v.code for v in proof.violations}
    for bad in (raw, body[:-1], body + b"x", canonical_bytes(serializer.read_document(body))):
        with pytest.raises(CandidateDecodeError):
            serializer.read_document(bad)
    with pytest.raises(ValueError):
        incumbent(body + b"x")
    monkeypatch.setattr(plan_wire, "_MAX_ITEMS", 8)
    with pytest.raises(CandidateDecodeError):
        decode_candidate(raw)


def test_two_framed_cuts_with_incumbent_and_crash_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(plan_wire, "MIN_JOBS", 1)
    trial = second(tmp_path / "framed")
    app, snap, args, ready, _ = trial
    assert app.repositories.plans.read_candidate(snap.scope, args[0]).startswith(
        plan_wire.CANDIDATE_START
    )
    assert ready.raw.startswith(plan_wire.PUBLICATION_START)
    monkeypatch.setattr(plan_wire, "MIN_JOBS", 10**9)
    result = recover_at(trial, "read_model")
    assert result["repeat_stable"] and result["old_goals_unchanged"] > 0
    assert not result["old_replay_became_current"]
