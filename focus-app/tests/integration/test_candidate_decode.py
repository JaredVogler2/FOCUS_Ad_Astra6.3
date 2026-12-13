"""Decode real sealed plans independently from their producer, including bad wire input."""

import subprocess
import sys
from dataclasses import fields, replace
from datetime import UTC, date
from fractions import Fraction
from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.contracts.planning import Assignment, CommitmentResult, CrewRole, Duty
from focus.economics.types import Completion, CostSummary, LineCost, WeightRecord
from focus.engine.max.optimizer import orchestrator
from focus.engine.model import EngineContext
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, digest_id
from focus.validation import decode
from focus.validation.decode import CandidateDecodeError, decode_candidate, decode_candidate_object


@pytest.fixture(scope="module")
def cut(tmp_path_factory):
    root = tmp_path_factory.mktemp("decode")
    services, _, snap = import_module("evidence.16.previous_shift").prepare(root)
    return services, snap


def _run(cut, purpose, mode):
    services, snap = cut
    ctx = EngineContext.build(snap, snap.policy, purpose, services)
    run, plan, check, _ = orchestrator.run_plan(
        ctx, services, requested_mode=mode, max_moves=0, max_repairs=0, solver_enabled=False
    )
    assert check.valid and run.retained
    return run, plan


@pytest.fixture(scope="module")
def full(cut):
    return _run(cut, "EXECUTABLE", "auto")


def _payload(plan):
    return {f.name: getattr(plan, f.name) for f in fields(plan) if f.name not in plan.__hash_exclude__}


def _check_pair(plan):
    raw = canonical_bytes(plan)
    unsigned = canonical_bytes(_payload(plan))
    assert plan.id == "CND-" + sha256(unsigned).hexdigest()
    embedded = decode_candidate_object(strict_loads(raw), candidate_id=plan.id)
    assert canonical_bytes(embedded) == raw
    for wire in (raw, unsigned):
        decoded = decode_candidate(wire, candidate_id=plan.id)
        assert canonical_bytes(decoded) == raw
        assert decoded == embedded
        with pytest.raises(CandidateDecodeError, match="PLAN_HASH_MISMATCH"):
            decode_candidate(wire, candidate_id=digest_id("CND", ("foreign",)))
    assert decode_candidate(unsigned).id == plan.id
    assert decoded.assignments == plan.assignments and decoded.duties == plan.duties
    assert (
        decoded.dispositions == plan.dispositions
        and decoded.aircraft_outcomes == plan.aircraft_outcomes
    )
    assert (
        decoded.commitment_results == plan.commitment_results
        and decoded.objective_key == plan.objective_key
    )
    assert isinstance(dict(decoded.objective_key)["controllable_known_cents"], Fraction)
    return decoded


def test_unsigned_full_and_nested_recover_identity_and_exact_outcomes(full):
    run, plan = full
    for path, _ in run.retained:
        assert _check_pair(path).receipt["path"]
    decoded = _check_pair(plan)
    first = decoded.assignments[0]
    assert isinstance(first, Assignment) and isinstance(first.phase, PhaseKey)
    assert isinstance(first.phase.job, JobKey) and isinstance(first.pool, PoolKey)
    assert first.start.tzinfo is UTC and type(first.pool.shift_date) is date
    assert isinstance(first.crew[0], CrewRole) and isinstance(first.crew[0].person, PersonKey)
    assert isinstance(decoded.duties[0], Duty)
    assert isinstance(decoded.commitment_results[0], CommitmentResult)
    assert all(
        isinstance(row["completion"], Completion) and isinstance(row["cost"], LineCost)
        for row in decoded.aircraft_outcomes
    )
    rec = decoded.receipt
    assert rec["created_at"].tzinfo is UTC
    assert isinstance(rec["baseline_comparison"]["final_costs"], CostSummary)
    assert all(isinstance(w, WeightRecord) for w in rec["weights"].values())
    assert isinstance(rec["planning"]["drift"]["repair_seconds"], Fraction)
    assert isinstance(rec["criticality"]["highest_cost_per_day_usd"], Fraction)
    with pytest.raises(TypeError):
        decoded.dispositions[0]["reason"] = "new"
    with pytest.raises(TypeError):
        rec["planning"]["target_shift"]["number"] = 2


@pytest.mark.parametrize(
    ("purpose", "mode", "expected"),
    [("EXECUTABLE", "repair", "REPAIR"), ("FORECAST", "full", "FULL_SOLVE")],
)
def test_repair_and_forecast(cut, purpose, mode, expected):
    run, plan = _run(cut, purpose, mode)
    assert _check_pair(plan).mode == expected
    for path, _ in run.retained:
        assert _check_pair(path).mode == expected
    if purpose == "FORECAST":
        assert any(a.conditional_reasons for a in plan.assignments)
        assert not plan.commitment_results


def test_fallback_retains_rejected_repair_evidence(cut, monkeypatch):
    original = orchestrator.build_candidate

    def short_crew(*args, **kwargs):
        plan = original(*args, **kwargs)
        if plan.mode != "REPAIR":
            return plan
        first = next(a for a in plan.assignments if len(a.crew) > 1)
        data = _payload(plan)
        data["assignments"] = tuple(
            replace(a, crew=a.crew[:1]) if a == first else a for a in plan.assignments
        )
        digest = content_sha256(data)
        return replace(plan, id="CND-" + digest, sha=digest, **data)

    monkeypatch.setattr(orchestrator, "build_candidate", short_crew)
    _, plan = _run(cut, "EXECUTABLE", "repair")
    info = _check_pair(plan).receipt["planning"]
    assert info["reason"] == "REPAIR_INVALID"
    (failure,) = info["repair_rejection"]["rejections"]
    assert {v.code for v in failure["sample"]} >= {"CREW_SIZE_MISMATCH"}


@pytest.mark.parametrize(
    "path",
    [
        (),
        ("assignments", 0),
        ("assignments", 0, "phase", "job"),
        ("assignments", 0, "crew", 0, "person"),
        ("duties", 0),
        ("dispositions", 0),
        ("aircraft_outcomes", 0, "completion"),
        ("aircraft_outcomes", 0, "cost"),
        ("commitment_results", 0),
        ("receipt",),
        ("receipt", "planning", "drift"),
        ("receipt", "criticality", "lines", 0),
        ("receipt", "baseline_comparison", "final_costs"),
        ("receipt", "path_validations", 0),
    ],
)
def test_unrecognized_fields_rejected_even_if_resealed(full, path):
    doc = strict_loads(canonical_bytes(_payload(full[1])))
    obj = doc
    for key in path:
        obj = obj[key]
    obj["extra"] = 1
    with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE") as failure:
        decode_candidate(canonical_bytes(doc))
    assert failure.value.reason == "UNKNOWN_FIELD"


def test_duplicate_key_nonfinite_lossy_and_wrong_fields(full):
    wire = canonical_bytes(full[1])
    for damaged in (
        wire.replace(b'"moves":', b'"moves":0,"moves":', 1),
        wire.replace(b'"moves":0', b'"moves":NaN', 1),
        wire.replace(b'"moves":0', b'"moves":0.0', 1),
        wire.replace(b'"moves":0', b'"moves":false', 1),
        wire.replace(b'"moves":0,', b"", 1),
        b"\xff",
        wire[:-1],
        b"[" * 4096 + b"]" * 4096,
    ):
        assert damaged != wire
        with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE"):
            decode_candidate(damaged)


def test_canonical_and_identity_checks(full):
    wire = canonical_bytes(full[1])
    doc = strict_loads(wire)
    for damaged in (wire + b"\n", b" " + wire, wire.replace(b'"moves"', b'"\\u006doves"', 1)):
        with pytest.raises(CandidateDecodeError, match="NON_CANONICAL"):
            decode_candidate(damaged)
    with pytest.raises(CandidateDecodeError, match="ARTIFACT_TYPE"):
        decode_candidate(b"[]")
    doc["receipt"]["moves"] += 1
    with pytest.raises(CandidateDecodeError, match="PLAN_HASH_MISMATCH"):
        decode_candidate(canonical_bytes(doc))
    with pytest.raises(CandidateDecodeError, match="PLAN_HASH_MISMATCH"):
        decode_candidate_object(doc)
    del doc["id"]
    with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE"):
        decode_candidate(canonical_bytes(doc))
    del doc["sha"]
    with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE"):
        decode_candidate_object(doc)


def test_unsorted_set_is_noncanonical_even_if_domain_hash_is_unchanged(full):
    doc = strict_loads(canonical_bytes(full[1]))
    lines = doc["receipt"]["baseline_comparison"]["final_costs"]["known_lines"]
    assert len(lines) > 1
    lines.reverse()
    with pytest.raises(CandidateDecodeError, match="NON_CANONICAL"):
        decode_candidate(canonical_bytes(doc))


def test_exact_nonintegral_cents_and_unknowns_round_trip(full):
    doc = strict_loads(canonical_bytes(_payload(full[1])))
    aircraft = doc["aircraft_outcomes"]
    priced = next(r for r in aircraft if r["cost"]["penalty_cents"] is not None)
    # Exercise a precise minute beyond the due instant without touching the
    # original candidate or inferring any amount for an unpriced aircraft.
    rate = priced["cost"]["daily_rate_cents"]
    cents = Fraction(rate["num"], rate["den"] * 1440)
    assert cents.denominator > 1
    priced["cost"]["penalty_cents"] = cents
    wire = canonical_bytes(doc)
    decoded = decode_candidate(wire)
    costs = {r["line"]: r["cost"].penalty_cents for r in decoded.aircraft_outcomes}
    assert costs[priced["line"]] == cents and None in costs.values()
    assert canonical_bytes(_payload(decoded)) == wire


@pytest.mark.parametrize(
    "bad", [{"num": 1, "den": 0}, {"num": 2, "den": 2}, {"num": True, "den": 1}, 0, None]
)
def test_invalid_rational_never_coerced(full, bad):
    doc = strict_loads(canonical_bytes(_payload(full[1])))
    amount = next(pair for pair in doc["objective_key"] if pair[0] == "controllable_known_cents")
    amount[1] = bad
    with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE"):
        decode_candidate(canonical_bytes(doc))


def test_duplicate_and_empty_crew_are_distinct_wire_errors(full):
    doc = strict_loads(canonical_bytes(_payload(full[1])))
    assignment = doc["assignments"][0]
    for crew, code in (
        ([assignment["crew"][0]] * 2, "CREW_DUPLICATE_PERSON"),
        ([], "CREW_SIZE_MISMATCH"),
    ):
        assignment["crew"] = crew
        with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE") as error:
            decode_candidate(canonical_bytes(doc))
        assert error.value.reason == code


def test_bytes_only_and_size_before_parse(full, monkeypatch):
    raw = canonical_bytes(full[1])
    monkeypatch.setattr(decode, "_MAX_BYTES", len(raw))
    assert decode_candidate(raw).id == full[1].id
    monkeypatch.setattr(
        decode, "strict_loads", lambda _: pytest.fail("oversize or non-byte input parsed")
    )
    for bad in (raw + b" ", bytearray(raw), raw.decode(), None):
        with pytest.raises(CandidateDecodeError, match="ARTIFACT_UNDECODABLE"):
            decode_candidate(bad)


def test_candidate_reader_never_imports_the_scheduler():
    script = """import sys
import focus.validation.decode
assert not any(name.startswith("focus.engine") for name in sys.modules)
"""
    subprocess.run(
        [sys.executable, "-B", "-E", "-s", "-S", "-c", script],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        timeout=10,
    )
