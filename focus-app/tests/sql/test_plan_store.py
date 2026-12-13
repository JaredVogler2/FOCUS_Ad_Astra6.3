"""Repository contracts against a clean fixture or the disposable 2022 instance.

All validator receipts and signatures below are synthetic protocol test inputs.
"""

from base64 import b64encode
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.contracts.planning import (
    CheckCoverage,
    EarningUnit,
    FrozenGoal,
    PublishedPlan,
    ValidationReceipt,
    ValidationViolation,
)
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data.plan_store import Plans, projection_sha
from focus.data.runtime_store import RuntimeRepositories
from focus.data.source_store import Sources
from focus.data.sql import SqlError, encode_payload
from focus.ids import JobKey, PhaseKey, digest_id
from focus.policy import load_policy
from focus.runtime import PlanHead
from focus.timebase import Interval

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 10, 26, 12, 0, 0, 123456, tzinfo=UTC)
JOB = JobKey("TEST", "JET", 1, "00048", None, None, None, None)
PHASE = PhaseKey(JOB, "WORK", 0)
ASSIGNMENT = digest_id("ASG", (PHASE.id, NOW))
PERSON = digest_id("PER", ("TEST", 1))
SHIFT = "TEST:2026-10-26:S1"
END = NOW + timedelta(minutes=28)
MODEL = {
    "PlanAssignment": [
        {
            "AssignmentId": ASSIGNMENT,
            "JobId": JOB.id,
            "PhaseId": PHASE.id,
            "PhaseKind": "WORK",
            "SegmentOrdinal": 1,
            "LineNumber": JOB.line,
            "Soi": JOB.native_id,
            "Team": "Test β",
            "ShiftId": SHIFT,
            "ShiftDate": NOW.date(),
            "ShiftNumber": 1,
            "StartUtc": NOW,
            "EndUtc": END,
            "ElapsedMinutes": 28,
            "StandardPersonMinutesDisplay": Decimal("27.333333"),
            "DurationBasis": "FLOW_STANDARD",
            "CrewSize": 1,
            "Conditional": False,
            "CriticalityDisplay": Decimal("0.125"),
        }
    ],
    "PlanCrewMember": [
        {
            "AssignmentId": ASSIGNMENT,
            "PersonId": PERSON,
            "RoleCode": "TEST",
            "IsSynthetic": True,
            "QualificationSha": "e" * 64,
        }
    ],
    "PlanDuty": [
        {
            "PersonId": PERSON,
            "DutySeq": 1,
            "Kind": "WORK",
            "StartUtc": NOW,
            "EndUtc": END,
            "ShiftId": SHIFT,
            "AssignmentId": ASSIGNMENT,
            "RegularMinutes": 28,
            "OvertimeMinutes": 0,
        }
    ],
    "PlanAircraftOutcome": [
        {
            "LineNumber": JOB.line,
            "MinorModel": "TEST",
            "FinishState": "UNKNOWN",
            "CostState": "UNKNOWN",
            "CostUnknownReason": "MISSING_RATE",
            "CriticalityState": "FINISH_UNKNOWN",
            "OpenJobs": 1,
            "UnplannedOpenJobs": 0,
        }
    ],
    "CommitmentResult": [
        {
            "Ordinal": 1,
            "LineNumber": JOB.line,
            "JobId": JOB.id,
            "PhaseId": PHASE.id,
            "IncumbentAssignmentId": ASSIGNMENT,
            "DayOffset": 0,
            "Outcome": "KEPT",
            "Attempt1Result": "Exact",
            "Attempt2Result": "Unneeded",
            "Reason": "Exact",
            "NewAssignmentId": ASSIGNMENT,
        }
    ],
    "PlanJobDisposition": [
        {
            "JobId": JOB.id,
            "LineNumber": JOB.line,
            "Soi": JOB.native_id,
            "Team": "Test β",
            "Disposition": "SCHEDULED",
        }
    ],
}


@pytest.fixture
def scenario(store):
    scope = "SITE=TEST;PROGRAM=" + uuid4().hex
    sources = Sources(store)
    policy = load_policy(ROOT, "rebuild-v1")
    sources.register(policy)
    run = SourceRun(
        digest_id("RUN", (scope, "plan-test")),
        scope,
        "plan-test",
        "FIXTURE",
        "CAPTURING",
        NOW,
        NOW,
        None,
        (),
        None,
    )
    sources.begin(run, policy_id=policy.policy_id, code_ref="repository-test", actor="test")
    ds = SourceDataset(
        digest_id("DS", (run.id, "cs_windows")),
        run.id,
        "cs_windows",
        "WEB_APP.FOCUS_CS_WINDOWS",
        True,
        "CERTIFIED_EMPTY",
        0,
        "a" * 64,
        "b" * 64,
        sha256(b"").hexdigest(),
        NOW,
        "UTC",
        None,
    )
    sources.put_dataset(ds, None, receipt=b'{"certified":true}')
    sources.complete(run.id, b"{}", Decimal(0))
    sources.promote(scope, run.id, 0)
    return Plans(store), scope, run.id, policy.policy_id


def _snapshot(scenario):
    plans, scope, run_id, policy_id = scenario
    fields = {
        "SourceRunId": run_id,
        "PolicyId": policy_id,
        "Namespace": "FIXTURE",
        "CensusAircraft": 1,
        "CensusJobs": 1,
        "AdmittedJobs": 1,
        "BlockedJobs": 0,
        "QuarantinedJobs": 0,
        "ExcludedJobs": 0,
    }
    payload = encode_payload({"run": run_id, "policy": policy_id, "jobs": [JOB]})
    snapshot = plans.put_snapshot(scope, payload, fields)
    return snapshot, fields, payload


def _candidate(scenario, purpose="EXECUTABLE"):
    plans, scope, _, policy_id = scenario
    snapshot, _, _ = _snapshot(scenario)
    fields = {
        "SnapshotId": snapshot,
        "PolicyId": policy_id,
        "Purpose": purpose,
        "Mode": "FULL_SOLVE",
        "AlgorithmVersion": "contract",
        "StopReason": "MOVE_LIMIT",
        "SolverStatus": "DISABLED",
        "GlobalOptimalityProven": False,
        "Seed": 1,
        "BudgetSeconds": 60,
        "ElapsedMs": 113,
        "AircraftTotal": 1,
        "CostKnownAircraft": 0,
        "CostUnknownAircraft": 1,
        "NvaMinutes": 0,
        "OvertimeMinutes": 0,
        "CrewChanges": 0,
        "UnplacedForCapacity": 0,
        "DefendedCommitments": 0,
        "ExactCommitments": 0,
        "CostSteering": "none",
    }
    payload = encode_payload({"snapshot": snapshot, "purpose": purpose, "test": "π"})
    return plans.put_candidate(scope, payload, fields), fields, payload


def _receipt(candidate, fields, payload, kind, stage=None):
    return ValidationReceipt(
        digest_id("VAL", (candidate, kind, stage)),
        candidate,
        stage,
        kind,
        fields["SnapshotId"][4:],
        load_policy(ROOT, "rebuild-v1").semantic_sha,
        candidate[4:],
        payload.content_sha,
        "contract",
        {"V1": 1},
        {"V1": CheckCoverage(1, "CHECKED", True, "")},
        (),
        0,
        True,
    )


def _goal(plan, policy):
    phase = PhaseKey(JOB, "WORK", 0)
    shift = "TEST:2026-10-26:S1"
    identity = digest_id("GOAL", (plan.id, "Test β", shift))
    unit = EarningUnit(
        digest_id("UNIT", (identity, phase.id, 1)),
        JOB,
        phase,
        1,
        Fraction(82, 3),
        None,
        None,
        None,
        None,
        "PLAN",
        "protocol test",
        "v1",
    )
    return FrozenGoal(
        identity,
        plan.id,
        "Test β",
        shift,
        Interval(NOW, NOW + timedelta(hours=8)),
        None,
        (unit,),
        unit.standard_person_minutes,
        content_sha256([unit.id]),
        policy,
    )


def _plan(scenario, key, purpose="EXECUTABLE", accepted_at=NOW):
    plans, scope, _, _policy_id = scenario
    candidate, fields, payload = _candidate(scenario, purpose)
    for kind in ("FINAL", "DETACHED"):
        plans.record_validation(scope, _receipt(candidate, fields, payload, kind), NOW)
    stage = plans.stage(
        scope, candidate, purpose, load_policy(ROOT, "rebuild-v1").semantic_sha, key, payload.raw, NOW
    )
    assert plans.read_stage(scope, stage) == payload.raw
    receipt = _receipt(candidate, fields, payload, "READBACK", stage)
    identity = digest_id("PLN", (stage, payload.content_sha, "TEST-key"))
    plan = PublishedPlan(
        identity,
        stage,
        candidate,
        receipt.id,
        scope,
        purpose,
        payload.content_sha,
        "TEST-key",
        b64encode(b"test").decode(),
        projection_sha(identity, MODEL),
        "test",
        accepted_at,
    )
    return plan, receipt


def test_immutable_snapshot_and_candidate(scenario):
    plans, scope, _, _ = scenario
    snapshot, summary, raw = _snapshot(scenario)
    assert plans.put_snapshot(scope, raw, summary) == snapshot
    assert plans.read_snapshot(scope, snapshot) == raw.raw
    with pytest.raises(SqlError, match="ARTIFACT_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        plans.put_snapshot(scope, raw, {**summary, "CensusAircraft": 2})
    with pytest.raises(SqlError, match="INVALID_SNAPSHOT_CENSUS"):
        plans.put_snapshot(scope, raw, {**summary, "CensusJobs": 0})
    with pytest.raises(SqlError, match="ARTIFACT_LINEAGE_MISMATCH"):
        plans.put_snapshot(scope + "other", raw, summary)
    candidate, fields, payload = _candidate(scenario)
    assert plans.put_candidate(scope, payload, fields) == candidate
    assert plans.read_candidate(scope, candidate) == payload.raw
    with pytest.raises(SqlError, match="CANDIDATE_NOT_FOUND"):
        plans.read_candidate("wrong", candidate)
    with pytest.raises(SqlError, match="ARTIFACT_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        plans.put_candidate(scope, payload, {**fields, "Seed": 2})


def test_validation_must_cover_staged_bytes(scenario):
    plans, scope, _, _policy = scenario
    candidate, fields, payload = _candidate(scenario)

    def stage(raw):
        return plans.stage(
            scope,
            candidate,
            "EXECUTABLE",
            load_policy(ROOT, "rebuild-v1").semantic_sha,
            "same-key",
            raw,
            NOW,
        )

    final = _receipt(candidate, fields, payload, "FINAL")
    invalid = replace(
        final,
        id=digest_id("VAL", (candidate, "bad")),
        violations=(ValidationViolation("V1", "BAD_TEST", "PLAN", candidate, "test"),),
        valid=False,
    )
    plans.record_validation(scope, invalid, NOW)
    assert plans.validation(scope, invalid.id) == invalid
    with pytest.raises(SqlError, match="NO_VALID_FINAL_VALIDATION"):
        stage(payload.raw)
    plans.record_validation(scope, final, NOW)
    plans.record_validation(scope, final, NOW)
    with pytest.raises(SqlError, match="VALIDATION_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        plans.record_validation(scope, replace(final, validator_version="other"), NOW)
    with pytest.raises(SqlError, match="NO_VALID_DETACHED_VALIDATION"):
        stage(payload.raw)
    plans.record_validation(scope, _receipt(candidate, fields, payload, "DETACHED"), NOW)
    with pytest.raises(SqlError, match="NO_VALID_FINAL_VALIDATION"):
        stage(payload.raw + b" ")
    stage_id = stage(payload.raw)
    assert stage(payload.raw) == stage_id
    assert plans.read_stage(scope, stage_id) == payload.raw
    with pytest.raises(SqlError, match="STAGE_IDEMPOTENCY_CONFLICT"):
        stage(payload.raw + b" ")
    with pytest.raises(SqlError, match="VALIDATION_STAGE_MISMATCH"):
        plans.record_validation(
            scope,
            replace(_receipt(candidate, fields, payload, "READBACK", stage_id), content_sha="a" * 64),
            NOW,
        )


def test_publication_freezes_goals_then_projects_then_moves_head(scenario):
    plans, scope, _, policy = scenario
    plan, receipt = _plan(scenario, "first")
    goal = _goal(plan, policy)
    with pytest.raises(SqlError, match="NO_CLEAN_READBACK_VALIDATION"):
        plans.accept(plan, (goal,))
    with pytest.raises(SqlError, match="GOAL_NOT_FOUND"):
        plans.goal(scope, goal.id)
    plans.record_validation(scope, receipt, NOW)
    plans.accept(plan, (goal,))
    plans.accept(plan, (goal,))
    with pytest.raises(SqlError, match="PLAN_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        plans.accept(plan, ())
    assert canonical_bytes(plans.goal(scope, goal.id)) == canonical_bytes(goal)
    with pytest.raises(SqlError, match="CREW_ASSIGNMENT_NOT_FOUND"):
        plans.write_read_model(
            scope, plan.id, {**MODEL, "PlanAssignment": []}, plan.key_id, b"test", NOW
        )
    with pytest.raises(SqlError, match="COLUMN_NOT_ALLOWLISTED"):
        plans.write_read_model(
            scope,
            plan.id,
            {**MODEL, "PlanDuty": [{**MODEL["PlanDuty"][0], "NoSuchColumn": 1}]},
            plan.key_id,
            b"test",
            NOW,
        )
    assert plans.head(scope, plan.purpose) is None
    with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
        plans.finalize(scope, plan.id, 0, NOW)
    with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
        plans.write_read_model(scope, plan.id, {}, plan.key_id, b"test", NOW)
    for _ in range(2):
        plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"test", NOW)
    projected = plans.read_model(scope, plan.id)
    assert all(len(projected[k]) == 1 for k in MODEL)
    assert projected["PlanAssignment"][0]["CriticalityDisplay"] == "0.125000"
    assert projected["PlanCrewMember"][0]["PersonId"] == PERSON
    assert projected["PlanDuty"][0]["StartUtc"] == "2026-10-26T12:00:00.123456Z"
    assert projected["PlanJobDisposition"] == [{**MODEL["PlanJobDisposition"][0], "PlanId": plan.id}]
    assert plans.head(scope, plan.purpose) is None
    assert plans.finalize(scope, plan.id, 0, NOW) == 1
    assert plans.finalize(scope, plan.id, 0, NOW) == 1
    expected = PlanHead(plan.id, 1, NOW, False)
    assert plans.head(scope, plan.purpose) == expected
    assert plans.head(scope, "FORECAST") is None
    later = NOW + timedelta(minutes=1)
    second, receipt = _plan(scenario, "second", accepted_at=later)
    plans.record_validation(scope, receipt, later)
    plans.accept(second)
    plans.write_read_model(scope, second.id, MODEL, second.key_id, b"test", later)
    with pytest.raises(SqlError, match="PLAN_HEAD_MOVED"):
        plans.finalize(scope, second.id, 0, later)
    assert plans.head(scope, plan.purpose) == expected
    assert plans.finalize(scope, second.id, 1, later) == 2
    with pytest.raises(SqlError, match="PLAN_HEAD_ONLY_MOVES_FORWARD"):
        plans.finalize(scope, plan.id, 2, later)
    assert plans.head(scope, plan.purpose) == PlanHead(second.id, 2, later, False)
    assert plans.goal(scope, goal.id) == goal


def test_no_forecast_goals_or_published_scenarios(scenario):
    plans, scope, _, policy = scenario
    plan, receipt = _plan(scenario, "forecast", "FORECAST")
    plans.record_validation(scope, receipt, NOW)
    with pytest.raises(SqlError, match="GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS"):
        plans.accept(plan, (_goal(plan, policy),))
    plans.accept(plan)
    plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"test", NOW)
    assert plans.finalize(scope, plan.id, 0, NOW) == 1
    assert plans.head(scope, "EXECUTABLE") is None
    candidate, _, payload = _candidate(scenario, "SCENARIO")
    with pytest.raises(SqlError, match="PURPOSE_NOT_PUBLISHABLE"):
        plans.stage(
            scope,
            candidate,
            "SCENARIO",
            load_policy(ROOT, "rebuild-v1").semantic_sha,
            "blocked",
            payload.raw,
            NOW,
        )


def test_scope_aliases_cannot_read_or_publish_and_cas_is_mandatory(scenario):
    plans, scope, _, policy = scenario
    plan, receipt = _plan(scenario, "guard")
    goal = _goal(plan, policy)
    aliases = (scope.swapcase(), scope + " ")
    with pytest.raises(SqlError, match="VALIDATION_LINEAGE_MISMATCH"):
        plans.record_validation(scope, replace(receipt, plan_sha="b" * 64), NOW)
    with pytest.raises(SqlError, match="VALIDATION_LINEAGE_MISMATCH"):
        plans.record_validation(scope, replace(receipt, policy_sha=policy[4:]), NOW)
    with pytest.raises(SqlError, match="STAGE_POLICY_MISMATCH"):
        plans.stage(scope, plan.candidate_id, plan.purpose, policy[4:], "bad-policy", b"{}", NOW)
    plans.record_validation(scope, receipt, NOW)
    for alias in aliases:
        with pytest.raises(SqlError, match="CANDIDATE_NOT_FOUND"):
            plans.read_candidate(alias, plan.candidate_id)
        with pytest.raises(SqlError, match="CANDIDATE_NOT_FOUND"):
            plans.record_validation(alias, receipt, NOW)
        with pytest.raises(SqlError, match="VALIDATION_NOT_FOUND"):
            plans.validation(alias, receipt.id)
        with pytest.raises(SqlError, match="STAGE_NOT_FOUND"):
            plans.read_stage(alias, plan.stage_id)
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            plans.read_snapshot(alias, "SNP-" + receipt.snapshot_sha)
        with pytest.raises(SqlError, match="NO_STAGE_WITH_EXACTLY_THESE_BYTES"):
            plans.accept(replace(plan, scope=alias), (goal,))
    plans.accept(plan, (goal,))
    for alias in aliases:
        with pytest.raises(SqlError, match="GOAL_NOT_FOUND"):
            plans.goal(alias, goal.id)
        with pytest.raises(SqlError, match="PLAN_NOT_ACCEPTED"):
            plans.write_read_model(alias, plan.id, MODEL, plan.key_id, b"test", NOW)
    plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"test", NOW)
    for alias in aliases:
        with pytest.raises(SqlError, match="PROJECTION_MANIFEST_MISSING_OR_MISMATCHED"):
            plans.read_model(alias, plan.id)
        with pytest.raises(SqlError, match="PLAN_NOT_ACCEPTED"):
            plans.finalize(alias, plan.id, 0, NOW)
    for invalid in (None, False, -1, "0", 2**63 - 1):
        with pytest.raises(SqlError, match="INVALID_INTEGER"):
            plans.finalize(scope, plan.id, invalid, NOW)
    assert plans.head(scope, plan.purpose) is None
    assert plans.finalize(scope, plan.id, 0, NOW) == 1
    for alias in aliases:
        assert plans.head(alias, plan.purpose) is None
    assert plans.head(scope, plan.purpose.lower()) is None
    assert plans.head(scope, plan.purpose + " ") is None


def test_superseded_plan_cannot_return_on_timestamp_tie(scenario):
    plans, scope, _, _ = scenario
    accepted = []
    for version, key in enumerate(("earlier", "later")):
        plan, receipt = _plan(scenario, key, accepted_at=NOW)
        plans.record_validation(scope, receipt, NOW)
        plans.accept(plan)
        plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"unverified", NOW)
        assert plans.finalize(scope, plan.id, version, NOW) == version + 1
        head = plans.head(scope, plan.purpose)
        assert head.plan_id == plan.id and head.manifest_ok is False
        accepted.append(plan.id)
    with pytest.raises(SqlError, match="PLAN_HEAD_ONLY_MOVES_FORWARD"):
        plans.finalize(scope, accepted[0], 2, NOW)
    assert plans.head(scope, "EXECUTABLE") == PlanHead(accepted[1], 2, NOW, False)
    assert RuntimeRepositories(plans.store).heads(scope).executable.manifest_ok is False
    assert plans.finalize(scope, accepted[1], 1, NOW) == 2


def test_travel_with_unknown_origin_roundtrips(scenario, monkeypatch):
    plans, scope, _, policy = scenario
    duty = dict(MODEL["PlanDuty"][0], Kind="TRAVEL", FromLine=None, ToLine=JOB.line)
    monkeypatch.setitem(MODEL, "PlanDuty", [duty])
    plan, receipt = _plan(scenario, "unknown-travel")
    plans.record_validation(scope, receipt, NOW)
    plans.accept(plan, (_goal(plan, policy),))
    plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"test", NOW)
    [read] = plans.read_model(scope, plan.id)["PlanDuty"]
    assert read["Kind"] == "TRAVEL" and read["ToLine"] == JOB.line
    assert read.get("FromLine") is None
