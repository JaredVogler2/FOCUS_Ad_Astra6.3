"""Use the same accepted plan and frozen goal as sql/tests/01 and 02."""

from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from focus.codec import content_sha256
from focus.contracts.evaluation import Components, Evaluation, FormulaResult
from focus.data.fixture_store import FixtureStore
from focus.data.history_store import DeliveryEvent, DeliveryObservation, History, JobOutcome, TeamShift
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.policy import load_policy

SCOPE = "SITE=DEMO;PROGRAM=787"
PLAN = "PLN-" + "1" * 64
GOAL = "GOAL-" + "1" * 64
ROOT = Path(__file__).resolve().parents[2]
TEAM = "PROD-A"
SHIFT = "DEMO:2026-10-26:S1"
NOW = datetime(2026, 10, 26, 18, 30, tzinfo=UTC)
DAY = date(2026, 10, 26)
EVIDENCE = {"input": "élève", "version": 1}


@pytest.fixture
def history(store):
    if isinstance(store, FixtureStore):
        with store.transaction("publication:" + SCOPE) as publication:
            publication["plans"] = {PLAN: {"scope": SCOPE}}
            publication["goals"] = {GOAL: {"plan_id": PLAN, "shift_id": SHIFT, "team": TEAM}}
    return History(store)


def test_delivery_replay_and_receipt(history, store):
    line = 991004
    state = {"date": DAY.isoformat(), "customer": "café"}
    event = DeliveryEvent("COMMITMENT_ESTABLISHED", state)
    obs = DeliveryObservation(
        SCOPE, line, PLAN, 0, "ESTABLISHED", DAY, 0, DAY, DAY, None, 0, state, NOW, events=(event,)
    )
    assert history.delivery_state(SCOPE, line) is None
    assert history.delivery_receipt(SCOPE, PLAN) is None
    with pytest.raises(SqlError, match="REQUIRES_AN_ACCEPTED_PLAN"):
        history.record_delivery_observation(replace(obs, plan_id=digest_id("PLN", ("not-accepted",))))
    with pytest.raises(SqlError, match="COMMITMENT_VERSION_MOVED"):
        history.record_delivery_observation(replace(obs, expected_version=1))
    assert history.delivery_state(SCOPE, line) is None
    assert history.record_delivery_observation(obs) is False
    with pytest.raises(SqlError, match="DELIVERY_OBSERVATION_CONFLICT"):
        history.record_delivery_observation(replace(obs, state={"date": "changed"}))
    assert history.record_delivery_observation(obs) is True
    assert history.delivery_state(SCOPE, line) == (1, state)
    if isinstance(store, FixtureStore):
        assert len(store.get("history:" + SCOPE)["events"]) == 1
    else:
        with store.transaction() as cursor:
            cursor.execute(
                f"SELECT COUNT_BIG(*) FROM {store.resolve('focus.Event')} WHERE ScopeKey=%s AND LineNumber=%s AND EventType=%s",
                (SCOPE, line, event.kind),
            )
            assert cursor.fetchone() == (1,)
    unknown = DeliveryObservation(
        SCOPE,
        line + 1,
        PLAN,
        0,
        "UNKNOWN",
        None,
        None,
        None,
        None,
        None,
        0,
        {},
        NOW,
    )
    assert history.record_delivery_observation(unknown) is False
    assert history.record_delivery_observation(unknown) is True
    assert history.delivery_state(SCOPE, line + 1) is None
    with pytest.raises(SqlError, match="DELIVERY_RECEIPT_COUNT_MISMATCH"):
        history.record_delivery_receipt(SCOPE, PLAN, 1, state, NOW)
    assert history.delivery_receipt(SCOPE, PLAN) is None
    for _ in range(2):
        history.record_delivery_receipt(SCOPE, PLAN, 2, state, NOW)
    # A sealed plan is immutable, including lines without a committed date.
    assert history.record_delivery_observation(obs) is True
    assert history.record_delivery_observation(unknown) is True
    for late in (replace(obs, line=line + 2), replace(obs, state={"date": "changed"})):
        with pytest.raises(SqlError, match="DELIVERY_RECEIPT_SEALED"):
            history.record_delivery_observation(late)
    assert history.delivery_state(SCOPE, line + 2) is None
    assert history.delivery_state(SCOPE, line) == (1, state)
    with pytest.raises(SqlError, match="DELIVERY_RECEIPT_REPLAYED_WITH_DIFFERENT_CONTENT"):
        history.record_delivery_receipt(SCOPE, PLAN, 2, {}, NOW)
    for other in (SCOPE.lower(), SCOPE + " "):
        assert history.delivery_receipt(other, PLAN) is None
        assert history.delivery_state(other, line) is None
        with pytest.raises(SqlError, match="REQUIRES_AN_ACCEPTED_PLAN"):
            history.record_delivery_observation(replace(obs, scope=other))
    assert history.delivery_receipt(SCOPE, PLAN) == {
        "scope": SCOPE,
        "plan_id": PLAN,
        "count": 2,
        "detail": state,
    }


@pytest.fixture
def evaluation(store):
    policy = load_policy(ROOT, "grading-demo-v1")
    Sources(store).register(policy)
    z, f = Fraction(), Fraction(200)
    components = Components(f, f, z, f, f, z, z, z, z, ())
    result = FormulaResult(
        Fraction(1), Fraction(1), Fraction(100), Fraction(100), Decimal("100.0"), "A"
    )
    return Evaluation(
        digest_id("EVL", ("history-smoke",)),
        SCOPE,
        "GOAL:CONTRACT04:PROD-A:2026-10-26:S1",
        "GOAL",
        1,
        None,
        GOAL,
        TEAM,
        SHIFT,
        NOW,
        NOW,
        policy.policy_id,
        policy.semantic_sha,
        "DEMONSTRATION",
        "7" * 64,
        content_sha256(EVIDENCE),
        "demonstration",
        result.score,
        result.grade,
        components,
        result,
        (),
        "DEMONSTRATION",
    )


@pytest.fixture
def shift():
    job = JobOutcome(
        "DEMO-ORDER01",
        None,
        "done",
        Fraction(200),
        False,
        line_number=1301,
        unit_id="UNIT-" + "1" * 64,
        origin="planned",
    )
    return TeamShift(
        DAY, 1, NOW.replace(hour=10, minute=0), NOW, "demo", "Original", None, PLAN, False, (job,)
    )


def test_goal_and_jobs_commit_together_and_keep_original_attribution(history, store, evaluation, shift):
    e = evaluation
    with pytest.raises(SqlError, match="ROW_REQUIRED"):
        history.append_evaluation(e, 0, EVIDENCE, 90, NOW)
    broken = replace(shift, jobs=(replace(shift.jobs[0], minutes=Fraction(199)),))
    with pytest.raises(SqlError, match="JOB_RECORD_DOES_NOT_ADD_UP"):
        history.append_evaluation(e, 0, EVIDENCE, 90, NOW, broken)
    assert history.current_evaluation(SCOPE, e.series_key) is None
    assert history.append_evaluation(e, 0, EVIDENCE, 90, NOW, shift) == (
        True,
        e.evaluation_id,
        1,
        "INSERTED",
        1,
    )
    assert history.current_evaluation(SCOPE, e.series_key) == (1, e)
    assert history.upsert_team_shift(e, shift, NOW) == ("UNCHANGED", 0)
    with pytest.raises(SqlError, match="HEAD_MOVED"):
        history.append_evaluation(e, 0, EVIDENCE, 90, NOW, shift)
    revision = replace(
        e, evaluation_id=digest_id("EVL", ("revision",)), supersedes=e.evaluation_id, revision=2
    )
    assert history.append_evaluation(revision, 1, EVIDENCE, 90, NOW) == (
        False,
        e.evaluation_id,
        1,
        "UNCHANGED",
        0,
    )
    corrected = dict(EVIDENCE, version=2)
    revision = replace(revision, evidence_sha=content_sha256(corrected))
    with pytest.raises(SqlError, match="REVISION_SEQUENCE"):
        history.append_evaluation(replace(revision, revision=3), 1, corrected, 90, NOW, shift)
    moved = replace(shift, superintendent="Replacement")
    assert history.append_evaluation(revision, 1, corrected, 90, NOW, moved) == (
        True,
        revision.evaluation_id,
        2,
        "UPDATED",
        1,
    )
    assert history.upsert_team_shift(e, shift, NOW) == ("STALE_SKIPPED", 0)
    assert history.current_evaluation(SCOPE, e.series_key) == (2, revision)
    for other in (SCOPE.lower(), SCOPE + " "):
        assert history.current_evaluation(other, e.series_key) is None
        with pytest.raises(SqlError, match="ROW_EVALUATION_MISMATCH"):
            history.upsert_team_shift(replace(revision, scope_key=other), shift, NOW)
    if isinstance(store, FixtureStore):
        doc = store.get("history:" + SCOPE)
        assert next(iter(doc["shifts"].values()))["superintendent"] == "Original"
        assert set(doc["jobs"]) == {e.evaluation_id, revision.evaluation_id}
    else:
        with store.transaction() as cursor:
            cursor.execute(
                f"SELECT Superintendent FROM {store.resolve('focus.TeamShiftPerformance')} WHERE ScopeKey=%s AND EvaluationId=%s",
                (SCOPE, revision.evaluation_id),
            )
            assert cursor.fetchone() == ("Original",)
            cursor.execute(
                f"SELECT Superintendent FROM {store.resolve('focus.JobOutcome')} WHERE ScopeKey=%s AND EvaluationId IN (%s,%s)",
                (SCOPE, e.evaluation_id, revision.evaluation_id),
            )
            assert list(cursor.fetchall()) == [("Original",), ("Original",)]


def test_aggregate_has_no_team_shift_record(history, evaluation, shift):
    e = replace(
        evaluation,
        evaluation_id=digest_id("EVL", ("aggregate",)),
        series_key="AGGREGATE:CONTRACT04:2026-10-26",
        goal_id=None,
        shift_id=None,
        team=None,
        kind="AGGREGATE",
    )
    for invalid in (None, True, -1, 2**63 - 1):
        with pytest.raises(SqlError, match="INVALID_INTEGER"):
            history.append_evaluation(e, invalid, EVIDENCE, 90, NOW)
    with pytest.raises(SqlError, match="ROW_FOR_AGGREGATE"):
        history.append_evaluation(e, 0, EVIDENCE, 90, NOW, shift)
    with pytest.raises(SqlError, match="EVIDENCE_SHA_MISMATCH"):
        history.append_evaluation(e, 0, {}, 90, NOW)
    with pytest.raises(SqlError, match="KEEP_DAYS_TOO_SHORT"):
        history.append_evaluation(e, 0, EVIDENCE, 6, NOW)
    with pytest.raises(SqlError, match="EVALUATION_POLICY_MISMATCH"):
        history.append_evaluation(
            replace(e, policy_status="OFFICIAL", status="official"), 0, EVIDENCE, 90, NOW
        )
    with pytest.raises(SqlError, match="EVALUATION_POLICY_MISMATCH"):
        history.append_evaluation(replace(e, policy_sha=e.policy_id[4:]), 0, EVIDENCE, 90, NOW)
    assert history.append_evaluation(e, 0, EVIDENCE, 90, NOW) == (True, e.evaluation_id, 1, None, 0)
    assert history.current_evaluation(SCOPE, e.series_key) == (1, e)
    assert history.current_evaluation(SCOPE, e.series_key + " ") is None
    assert history.current_evaluation(SCOPE, e.series_key.lower()) is None
    expected = "HEAD_MOVED" if isinstance(history.store, FixtureStore) else "SCOPE_MISMATCH"
    with pytest.raises(SqlError, match=expected):
        history.append_evaluation(replace(e, scope_key=SCOPE + " "), 1, EVIDENCE, 90, NOW)


def test_unscored_shift_without_plan_keeps_unknowns(history, evaluation, shift):
    zero = Fraction()
    e = replace(
        evaluation,
        evaluation_id=digest_id("EVL", ("no-plan",)),
        series_key="GOAL:CONTRACT04:PROD-B:2026-10-26:S1",
        team="PROD-B",
        goal_id=None,
        status="unknown",
        status_reasons=("NO_PLAN",),
        result=None,
        score=None,
        grade=None,
        components=Components(zero, zero, zero, zero, zero, None, None, None, None, ("NO_PLAN",)),
    )
    job = JobOutcome("DEMO-ORDER02", None, "no_plan", None, False)
    unplanned = replace(
        shift, plan_of_record_id=None, plan_finalized_after_shift_start=None, jobs=(job,)
    )
    assert history.append_evaluation(e, 0, EVIDENCE, 90, NOW, unplanned) == (
        True,
        e.evaluation_id,
        1,
        "INSERTED",
        1,
    )
    assert history.current_evaluation(SCOPE, e.series_key) == (1, e)
