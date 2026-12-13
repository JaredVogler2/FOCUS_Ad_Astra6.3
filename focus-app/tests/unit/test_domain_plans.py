"""Cross-record invariants at the planning, observation and grading boundaries."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest

from focus.codec import (
    FloatNotAllowed,
    NaiveDatetimeError,
    canonical_bytes,
    content_sha256,
    decode_canonical,
)
from focus.contracts.evaluation import Components, Evaluation, FormulaResult, RecognitionEvent
from focus.contracts.events import DisruptionClaim, ExcusalDecision, LifecycleEvent
from focus.contracts.planning import (
    Assignment,
    CandidatePlan,
    CheckCoverage,
    CrewRole,
    Duty,
    EarningUnit,
    FrozenGoal,
    PublishedPlan,
    ValidationReceipt,
    ValidationViolation,
)
from focus.ids import JobKey, PersonKey, PhaseKey, PoolKey, digest_id
from focus.timebase import Interval

START = datetime(2026, 3, 8, 10, tzinfo=UTC)
END = START + timedelta(minutes=30)
SHIFT = "DEMO:2026-03-08:S1"
JOB = JobKey("DEMO", "787", 1301, "DEMO-ORDER01", None, None, None, None)
PHASE = PhaseKey(JOB, "WORK", 1)
PERSON = PersonKey("A", "fixture-demo")
POOL = PoolKey("DEMO", "T", START.date(), 1, digest_id("RUN", ("DEMO", "run")))
SHA = content_sha256(("example",))
PLAN_ID = digest_id("PLN", ("example",))
GOAL_ID = digest_id("GOAL", (PLAN_ID, "T", SHIFT))
UNIT_ID = digest_id("UNIT", (GOAL_ID, PHASE.id, None))
GRADING = digest_id("POL", ("grading",))


def check_roundtrip(record):
    encoded = canonical_bytes(record)
    decoded = decode_canonical(encoded, type(record))
    assert decoded == record
    assert canonical_bytes(decoded) == encoded
    assert not hasattr(record, "__dict__")


def test_candidate_preserves_crew_and_carry_in_and_binds_exact_payload():
    role = CrewRole(PERSON, "MECHANIC", SHA, digest_id("AVL", (POOL.id, PERSON.id)))
    assignment = Assignment(
        digest_id("ASG", (PLAN_ID, PHASE.id, 1)),
        PHASE,
        1,
        START,
        END,
        SHIFT,
        POOL,
        (role,),
        "EXECUTABLE",
        (),
        None,
        (),
    )
    carry = Duty(PERSON, START - timedelta(minutes=5), START, "CARRY_IN", None, None, None, 5, 0, SHIFT)
    receipt = {"stages": ({"elapsed_ms": 123},)}
    payload = {
        "snapshot_id": digest_id("SNP", ("example",)),
        "purpose": "EXECUTABLE",
        "mode": "FULL_SOLVE",
        "assignments": (assignment,),
        "duties": (carry,),
        "dispositions": (),
        "aircraft_outcomes": (),
        "commitment_results": (),
        "objective_key": (),
        "receipt": receipt,
        "global_optimality_proven": False,
    }
    plan = CandidatePlan(id=digest_id("CND", payload), sha=content_sha256(payload), **payload)
    receipt["stages"][0]["elapsed_ms"] = 456
    assert plan.receipt["stages"][0]["elapsed_ms"] == 123
    assert content_sha256(plan) == plan.sha
    check_roundtrip(plan)
    with pytest.raises(TypeError):
        plan.receipt["stages"][0]["elapsed_ms"] = 0
    with pytest.raises(ValueError, match="CANDIDATE_HASH_MISMATCH"):
        replace(plan, duties=())
    with pytest.raises(ValueError, match="CREW_SIZE_MISMATCH"):
        replace(assignment, crew=(role, role))
    with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
        replace(assignment, end=START)
    with pytest.raises(ValueError, match="INVALID_TRAVEL_LINES"):
        replace(carry, kind="TRAVEL")
    walk = replace(carry, kind="TRAVEL", from_line=None, to_line=1303)
    check_roundtrip(walk)
    with pytest.raises(ValueError, match="INVALID_TRAVEL_LINES"):
        replace(walk, from_line=1303)


def test_validation_result_agrees_with_coverage_and_violations():
    counts = {"V1": 1, "V9": 0}
    coverage = {
        "V1": CheckCoverage(1, "CHECKED", True, ""),
        "V9": CheckCoverage(0, "SKIPPED", True, "missing input"),
    }
    receipt = ValidationReceipt(
        digest_id("VAL", ("example",)),
        digest_id("CND", ("example",)),
        None,
        "FINAL",
        SHA,
        SHA,
        SHA,
        SHA,
        "example",
        counts,
        coverage,
        (),
        1,
        False,
    )
    check_roundtrip(receipt)
    with pytest.raises(ValueError, match="INCONSISTENT_VALIDATION_RESULT"):
        replace(receipt, valid=True, required_skips=0)
    coverage["V9"] = CheckCoverage(0, "VACUOUS", True, "no parts in scope")
    valid = replace(receipt, coverage=coverage, valid=True, required_skips=0)
    assert receipt.coverage["V9"].status == "SKIPPED"
    with pytest.raises(ValueError, match="MISSING_READBACK_STAGE"):
        replace(valid, kind="READBACK")
    with pytest.raises(ValueError, match="COVERAGE_MISMATCH"):
        replace(valid, check_counts={"V1": 1})
    violation = ValidationViolation("V1", "UNKNOWN_PHASE", "PHASE", PHASE.id, "no such phase")
    with pytest.raises(ValueError, match="INCONSISTENT_VALIDATION_RESULT"):
        replace(valid, violations=(violation,))
    check_roundtrip(replace(valid, violations=(violation,), valid=False))


def test_scenario_cannot_be_published():
    publication = PublishedPlan(
        PLAN_ID,
        digest_id("STG", ("example",)),
        digest_id("CND", ("example",)),
        digest_id("VAL", ("example",)),
        "DEMO",
        "EXECUTABLE",
        SHA,
        "TEST-1",
        "AQI=",
        SHA,
        "test",
        START,
    )
    check_roundtrip(publication)
    with pytest.raises(ValueError):
        replace(publication, purpose="SCENARIO")


def test_frozen_goal_binds_units_tiers_effort_and_grading_revision():
    unit = EarningUnit(
        UNIT_ID,
        JOB,
        PHASE,
        None,
        Fraction(10, 3),
        "actual_cs_gate",
        None,
        None,
        Fraction(2, 3),
        "PLAN",
        "SUCCESSOR_WITH_SLACK",
        "tiers-1",
    )
    goal = FrozenGoal(
        GOAL_ID,
        PLAN_ID,
        "T",
        SHIFT,
        Interval(START, END),
        None,
        (unit,),
        Fraction(10, 3),
        content_sha256((unit.id,)),
        GRADING,
    )
    assert goal.units[0].behind_factor is None
    check_roundtrip(goal)
    with pytest.raises(FrozenInstanceError):
        goal.units[0].tier = "MUST"
    with pytest.raises(ValueError, match="UNIT_ID_MISMATCH"):
        replace(goal, units=(replace(unit, segment=2),))
    with pytest.raises(ValueError, match="GOAL_EFFORT_MISMATCH"):
        replace(goal, b0=Fraction(3))
    with pytest.raises(FloatNotAllowed):
        replace(unit, standard_person_minutes=3.33)


def test_reported_completion_and_event_clocks():
    event = LifecycleEvent(
        digest_id("EVT", ("example",)),
        None,
        "REPORTED",
        "REPORTED_COMPLETION",
        PHASE,
        PERSON,
        START,
        END,
        END,
        END,
        None,
        "1",
        False,
        None,
        (),
    )
    check_roundtrip(event)
    with pytest.raises(ValueError, match="REPORTED_EVENT_VERIFIED"):
        replace(event, verified=True)
    with pytest.raises(ValueError, match="CLOCK_ORDER"):
        replace(event, observed_at=START)
    with pytest.raises(NaiveDatetimeError):
        replace(event, recorded_at=START.replace(tzinfo=None))


def test_claim_does_not_authorize_relief():
    claim = DisruptionClaim(
        digest_id("CLM", ("example",)),
        GOAL_ID,
        (UNIT_ID,),
        "LATE_PART",
        "SUBMITTED",
        "MANUAL",
        None,
        "T",
        None,
        "reporter",
        END,
    )
    check_roundtrip(claim)
    decision = ExcusalDecision(
        digest_id("DEC", ("example",)),
        GOAL_ID,
        (claim.id,),
        (),
        "PENDING",
        "STANDARD",
        "reviewer",
        "excusal_decider",
        END,
        None,
    )
    check_roundtrip(decision)
    with pytest.raises(ValueError, match="UNAPPROVED_RELIEF"):
        replace(decision, approved_units=claim.units)


def test_unknown_and_known_zero_are_distinct_in_evaluation():
    zero = Fraction(0)
    components = Components(
        Fraction(30), Fraction(30), zero, Fraction(30), zero, None, None, zero, zero, ()
    )
    evaluation = Evaluation(
        digest_id("EVL", ("example",)),
        "DEMO",
        "series",
        "GOAL",
        1,
        None,
        GOAL_ID,
        "T",
        SHIFT,
        END,
        END,
        GRADING,
        SHA,
        "DEMONSTRATION",
        SHA,
        SHA,
        "unknown",
        None,
        None,
        components,
        None,
        ("FEED_NOT_CERTIFIED",),
        "DEMONSTRATION",
    )
    check_roundtrip(evaluation)
    with pytest.raises(ValueError, match="UNSCORED_RESULT_REQUIRED"):
        replace(evaluation, score=Decimal("0.0"))
    result = FormulaResult(zero, zero, zero, zero, Decimal("0.0"), "F")
    known = replace(
        evaluation,
        evaluation_id=digest_id("EVL", ("revision",)),
        revision=2,
        supersedes=evaluation.evaluation_id,
        components=replace(components, U=zero, Uc=zero),
        status="demonstration",
        score=result.score,
        grade=result.grade,
        result=result,
        status_reasons=(),
    )
    check_roundtrip(known)
    with pytest.raises(ValueError, match="UNAPPROVED_GRADING_POLICY"):
        replace(known, status="official")
    with pytest.raises(ValueError, match="SCORE_TRACE_MISMATCH"):
        replace(known, score=Decimal("1.0"))


def test_only_recognition_corrections_can_be_negative():
    event = RecognitionEvent(
        digest_id("REC", ("DEMO", "credit#r1")),
        "DEMO",
        "credit#r1",
        "credit",
        "completion_credited",
        "T",
        GOAL_ID,
        Fraction(2, 3),
        1,
        None,
        GRADING,
        END,
        (UNIT_ID,),
        (),
        {"gate_basis": "actual_cs_gate"},
    )
    check_roundtrip(event)
    with pytest.raises(ValueError, match="INVALID_RECOGNITION_REVERSAL"):
        replace(event, value=-event.value)
    correction = replace(
        event,
        recognition_event_id=digest_id("REC", ("DEMO", "correction:credit#r1")),
        base_key="correction:credit#r1",
        dedupe_key="correction:credit#r1",
        supersedes=event.recognition_event_id,
        value=-event.value,
        event_type="correction_applied",
    )
    check_roundtrip(correction)
    with pytest.raises(ValueError, match="INVALID_RECOGNITION_REVERSAL"):
        replace(correction, base_key="credit", dedupe_key="credit#r2", revision=2)
