"""Derive one canonical candidate digest and independently validate every projected path."""

from dataclasses import fields, replace
from hashlib import sha256

import pytest

from focus import plan_wire
from focus.codec import CodecError, canonical_bytes, content_sha256, decode_canonical
from focus.contracts.planning import CandidatePlan
from focus.engine import projections
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.validation import plan as validator
from tests.integration.test_economic_steering import steering_context


def _unsigned():
    return {
        "snapshot_id": digest_id("SNP", ("test",)),
        "purpose": "FORECAST",
        "mode": "FULL_SOLVE",
        "assignments": (),
        "duties": (),
        "dispositions": ({"reason": "Jalapeño Δ", "release_minute": 123},),
        "aircraft_outcomes": (),
        "commitment_results": (),
        "objective_key": (("signature", "seed"),),
        "receipt": {"stages": ({"elapsed_ms": 123},)},
        "global_optimality_proven": False,
    }


@pytest.mark.parametrize("dense", [False, True])
def test_candidate_seal_is_the_exact_wire_hash_and_external_ids_remain_mandatory(dense, monkeypatch):
    unsigned = _unsigned()
    if dense:
        monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 128)
        unsigned["receipt"]["candidate_encoding"] = plan_wire.CANDIDATE
    expected = sha256(b"".join(plan_wire.candidate_chunks(unsigned))).hexdigest()
    plan = CandidatePlan._seal(**unsigned)
    original = CandidatePlan(id="CND-" + expected, sha=expected, **unsigned)
    assert plan == original and plan.sha == content_sha256(plan) == expected
    unsigned["receipt"]["stages"][0]["elapsed_ms"] = 999
    unsigned["dispositions"][0]["reason"] = "edited"
    assert plan.receipt["stages"][0]["elapsed_ms"] == 123
    assert plan.dispositions[0]["reason"] == "Jalapeño Δ"
    encoded = canonical_bytes(plan)
    assert decode_canonical(encoded, CandidatePlan) == plan
    with pytest.raises(ValueError, match="CANDIDATE_HASH_MISMATCH"):
        decode_canonical(
            encoded.replace(b'"release_minute":123', b'"release_minute":124'), CandidatePlan
        )
    with pytest.raises(ValueError, match="CANDIDATE_HASH_MISMATCH"):
        replace(plan, id="CND-" + "0" * 64, sha="0" * 64)
    with pytest.raises(TypeError):
        CandidatePlan._seal(id=plan.id, sha=plan.sha, **unsigned)
    with pytest.raises(ValueError):
        CandidatePlan(id="", sha="", **unsigned)
    with pytest.raises(ValueError):
        CandidatePlan(id=None, sha=None, **unsigned)


@pytest.mark.parametrize(
    "invalid",
    [
        {"purpose": "UNKNOWN"},
        {"assignments": ("not an assignment",)},
        {"dispositions": ({"time": 1.5},)},
        {"receipt": {"nested": ({1: "not a string"},)}},
        {"receipt": {"candidate_encoding": "unknown"}},
        {"global_optimality_proven": 1},
    ],
)
def test_candidate_seal_never_skips_nested_validation(invalid):
    with pytest.raises(CodecError):
        CandidatePlan._seal(**{**_unsigned(), **invalid})


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    return steering_context(tmp_path_factory.mktemp("seal")).snapshot


@pytest.mark.parametrize("dense", [False, True])
def test_economic_winner_reuses_only_rows_and_every_gate_still_rehashes(cut, monkeypatch, dense):
    if dense:
        monkeypatch.setattr(plan_wire, "MIN_JOBS", 1)
        monkeypatch.setattr(plan_wire, "_FRAME_BYTES", 512)
    ctx = EngineContext.build(cut, cut.policy)
    activities = projections._activities
    hashes = validator._hashes
    visits = []
    checks = []

    def project(context, decode):
        visits.append(decode)
        return activities(context, decode)

    def verify(plan, *args, **kwargs):
        checks.append(plan)
        return hashes(plan, *args, **kwargs)

    monkeypatch.setattr(projections, "_activities", project)
    monkeypatch.setattr(validator, "_hashes", verify)
    run, final, proof = orchestrator.solve(ctx, clock=lambda: 0, max_moves=0, solver_enabled=False)
    assert run.validated == len(run.retained) == len(visits) == 2
    assert proof.valid and not proof.required_skips and not proof.violations
    assert checks == [candidate for candidate, _ in run.retained] + [final]
    winner, path = run.retained[-1]
    assert winner.receipt["path"] == "economic_redispatch" and path.kind == "PATH"
    assert final.assignments is winner.assignments and final.duties is winner.duties
    assert "path" not in final.receipt and final.id != winner.id
    assert proof.kind == "FINAL" and proof.candidate_id == final.id
    rebuilt = projections.build_candidate(ctx, run, cut.cutoff)
    assert canonical_bytes(final) == canonical_bytes(rebuilt)
    assert len(visits) == 3
    payload = {f.name: getattr(rebuilt, f.name) for f in fields(rebuilt) if f.name not in ("id", "sha")}
    assert plan_wire.payload_hash(payload) == final.sha
    assert projections.decision_digest(final) == final.receipt["decision_digest"]


def test_finalization_rejects_a_path_proof_for_the_losing_plan(cut):
    optimizer = orchestrator.MaxOptimizer(
        EngineContext.build(cut, cut.policy), max_moves=0, solver_enabled=False
    )
    run = optimizer.run()
    run.retained[-1] = (run.retained[-1][0], run.retained[0][1])
    with pytest.raises(orchestrator.SchedulingError, match="VALIDATION_COVERAGE_MISMATCH"):
        orchestrator._finalize(optimizer, run, cut.cutoff)
