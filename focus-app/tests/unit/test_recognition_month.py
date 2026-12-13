"""Month decisions require the complete, current set of obligations in local production time."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.analytics import progression, recognition_inputs
from focus.analytics import recognition_worker as worker
from focus.codec import canonical_bytes, content_sha256, decode_canonical, strict_loads
from focus.config import load_settings
from focus.contracts.events import UnitFact
from focus.contracts.planning import FrozenGoal
from focus.data.observation_store import ObservationHistory
from focus.data.performance_store import StoredEvaluation
from focus.data.recognition_store import Appended, RecognitionStore, Snapshot
from focus.data.sql import SqlError
from focus.performance import score
from focus.performance.lifecycle import GoalRegistry, PlanHistory
from focus.runtime import build_services
from focus.timebase import Interval
from tests.unit.test_amendments import _fact
from tests.unit.test_badges import OCTOBER, _shift

# October's last S3 crosses both midnight and the autumn clock transition in New York.
END = datetime(2026, 11, 1, 11, tzinfo=UTC)
CLOSED = END + timedelta(days=1)


@pytest.fixture
def svc(tmp_path):
    return build_services(
        load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path), "FOCUS_ROLE": "evaluator"})
    )


def _published(revision):
    e = revision.evaluation
    units = tuple(revision.units.values())
    return FrozenGoal(
        e.goal_id,
        revision.plan_id,
        e.team,
        e.shift_id,
        Interval(e.cutoff_utc - timedelta(minutes=510), e.cutoff_utc),
        None,
        units,
        e.components.B0,
        content_sha256(units),
        e.policy_id,
    )


def _bind(revision, goal, policy, amendments=(), *, missed=None):
    """Rebuild the sealed membership, credit, score and evidence as a single revision."""
    e = revision.evaluation
    proof = revision.evidence
    facts = decode_canonical(canonical_bytes(proof["unit_facts"]), tuple[UnitFact, ...])
    facts += tuple(
        UnitFact(goal.id, unit.id, "MISSED", unit.standard_person_minutes, (), is_added=True)
        for unit in amendments
    )
    if missed is not None:
        facts = tuple(
            replace(f, status="MISSED", event_id=None, effective_at=None, reasons=missed) for f in facts
        )
    proof = strict_loads(canonical_bytes({**proof, "unit_facts": facts}))
    return replace(
        revision,
        units={u.id: u for u in (*goal.units, *amendments)},
        evidence=proof,
        evaluation=score.build_evaluation(
            scope_key=e.scope_key,
            series_key=e.series_key,
            revision=e.revision + int(missed is not None),
            supersedes=e.evaluation_id if missed is not None else e.supersedes,
            goal_id=goal.id,
            team=e.team,
            shift_id=e.shift_id,
            cutoff_utc=e.cutoff_utc,
            knowledge_time_utc=CLOSED if missed is not None else e.knowledge_time_utc,
            policy=policy,
            goal_set_sha=content_sha256((goal, tuple(amendments))),
            evidence_sha=content_sha256(proof),
            components=score.components(facts, (), (), policy),
        ),
    )


def _history(monkeypatch, svc, *goals, additions=(), finalized_at=None):
    policy = svc.policies.grading
    finalized_at = finalized_at or goals[0].window.start - timedelta(minutes=20)
    plan = PlanHistory(goals[0].plan_id, finalized_at, goals)
    monkeypatch.setattr(worker, "load_registry", lambda *_a, **_kw: GoalRegistry((plan,), policy))
    monkeypatch.setattr(
        worker, "_sealed_history", lambda *_a, **_kw: ObservationHistory(amendments=additions)
    )
    return GoalRegistry((plan,), policy).with_amendments(additions)


def _sealed_sources(monkeypatch, registry, history):
    """Provide source documents to the worker while retaining its evidence verification."""

    def evidence(svc, e):
        return next(r.evidence for r in history if r.evaluation.evaluation_id == e.evaluation_id)

    def accepted(plans, scope, plan_id):
        return SimpleNamespace(accepted_at=registry.plans[plan_id].finalized_at_utc)

    monkeypatch.setattr(worker.history, "evidence", evidence)
    monkeypatch.setattr(worker.publication_store, "accepted_plan", accepted)
    monkeypatch.setattr(worker, "plan_inputs", lambda *_args: (None, None))
    monkeypatch.setattr(recognition_inputs, "prepare_inputs", lambda *_args: lambda goal: {})


def test_month_closes_only_after_last_local_overnight_and_every_final_shift(svc, monkeypatch):
    policy = svc.policies.grading
    a, b = (_shift(policy, team=team) for team in ("A", "B"))
    ga, gb = map(_published, (a, b))
    a, b = _bind(a, ga, policy), _bind(b, gb, policy)
    _history(monkeypatch, svc, ga, gb)
    closed = worker._closed_months
    assert not closed(svc, END - timedelta(microseconds=1), [a, b])
    assert not closed(svc, END, [a])
    assert not closed(svc, END, [a, replace(b, evidence=None)])
    assert not closed(
        svc, END, [a, replace(b, evaluation=replace(b.evaluation, knowledge_time_utc=CLOSED))]
    )
    unknown = replace(b.evaluation, status="unknown", score=None, grade=None, result=None)
    assert not closed(svc, END, [a, replace(b, evaluation=unknown)])
    assert closed(svc, END, [a, b]) == {OCTOBER}


def test_neutral_prepublication_evaluation_cannot_cover_late_stand_in_goal(svc, monkeypatch):
    a = _shift(svc.policies.grading, team="A")
    ga = _published(a)
    old = _shift(svc.policies.grading, team="A", total=0, cp=0)
    late = ga.window.start + timedelta(minutes=30)
    registry = _history(monkeypatch, svc, ga, finalized_at=late)
    assert registry.plan_of_record("A", ga.shift_id).stand_in
    old = replace(old, evaluation=replace(old.evaluation, knowledge_time_utc=ga.window.start))
    assert not worker._closed_months(svc, CLOSED, [old])
    assert worker._closed_months(svc, CLOSED, [_bind(a, ga, svc.policies.grading)]) == {OCTOBER}


def test_amendment_only_shift_requires_own_evaluation_before_month_closes(svc, monkeypatch):
    a = _shift(svc.policies.grading, team="A")
    ga = _published(a)
    addition = replace(_fact(ga, ga.window.start + timedelta(minutes=5)), team="B")
    reg = _history(monkeypatch, svc, ga, additions=(addition,))
    gb = reg.goal_of_record("B", ga.shift_id)
    assert not gb.units and len(reg.amendments[gb.id]) == 1
    policy = svc.policies.grading
    a = _bind(a, ga, policy)
    assert not worker._closed_months(svc, CLOSED, [a])
    b = _shift(policy, team="B", total=0, cp=0)
    b = _bind(b, gb, policy, reg.amendments[gb.id])
    assert b.evaluation.components.B > b.evaluation.components.B0 == 0
    assert worker._closed_months(svc, CLOSED, [a, b]) == {OCTOBER}


def test_added_unit_on_existing_goal_requires_current_membership(svc, monkeypatch):
    a = _shift(svc.policies.grading, team="A")
    ga = _published(a)
    addition = _fact(ga, ga.window.start + timedelta(minutes=5))
    reg = _history(monkeypatch, svc, ga, additions=(addition,))
    policy = svc.policies.grading
    assert not worker._closed_months(svc, CLOSED, [_bind(a, ga, policy)])
    current = _bind(a, ga, policy, reg.amendments[ga.id])
    assert worker._closed_months(svc, CLOSED, [current]) == {OCTOBER}
    history = [current]
    _sealed_sources(monkeypatch, reg, history)
    load = worker._loader(svc)
    e = current.evaluation
    assert load(e).units == current.units
    with pytest.raises(SqlError, match="AWARD_EVIDENCE_MISSING"):
        load(replace(e, goal_set_sha=_bind(a, ga, policy).evaluation.goal_set_sha))
    incomplete = a.evidence
    history[0] = replace(current, evidence=incomplete)
    with pytest.raises(SqlError, match="INVALID_EVIDENCE"):
        load(e)
    # A new valid outer hash still cannot substitute a partial membership list.
    with pytest.raises(SqlError, match="AWARD_EVIDENCE_MISSING"):
        load(replace(e, evidence_sha=content_sha256(incomplete)))


def test_self_caused_miss_requires_review_even_without_explicit_origin_team():
    proof = {
        "unit_facts": [{"unit_id": "unit", "status": "MISSED", "approved": False}],
        "claims": [
            {
                "units": ["unit"],
                "cause": "SAME_TEAM_PREDECESSOR",
                "claim_id": "claim",
                "origin_team": None,
            }
        ],
    }
    claim = proof["claims"][0]
    assert worker._unreviewed("A", proof)
    for cause, origin in (("LATE_PART", None), ("CROSS_TEAM_PREDECESSOR", "B")):
        other = {**claim, "cause": cause, "origin_team": origin}
        assert not worker._unreviewed("A", {**proof, "claims": [other]})
    assert not worker._unreviewed("A", {**proof, "claims": [{**claim, "units": ["other"]}]})
    for decision in ("APPROVED", "REJECTED", "PENDING"):
        reviews = [{"claim_ids": ["claim"], "decision": decision}]
        assert worker._unreviewed("A", {**proof, "decisions": reviews}) == (decision == "PENDING")


@pytest.mark.parametrize("lineage", ["clean", "missing_previous", "missing_ancestor"])
def test_month_reconciliation_recovers_atomic_transition_and_replay(svc, monkeypatch, lineage):
    """Drive the real worker and awards. Substitute only the history and persistence boundaries."""
    policy = svc.policies.grading
    a, b = (_shift(policy, team=t, cp=1000) for t in ("A", "B"))
    ga, gb = map(_published, (a, b))
    a, b = _bind(a, ga, policy), _bind(b, gb, policy)
    registry = _history(monkeypatch, svc, ga, gb)
    changed = _bind(a, ga, policy, missed=())
    history = [a, b]
    _sealed_sources(monkeypatch, registry, history)
    heads = {r.evaluation.series_key: r.evaluation.evaluation_id for r in history}

    def revisions(*args, ascending):
        assert ascending
        for r in history:
            e = r.evaluation
            yield StoredEvaluation(e, heads[e.series_key] == e.evaluation_id, r.evidence is None)

    events = []
    badges = []
    fail = False

    def snapshot(_self, scope):
        return Snapshot(tuple(events), tuple(badges), {})

    def append(self, scope, add_events, add_badges, *, expected_version, expected_heads):
        assert expected_version == (len(events), len(badges))
        assert expected_heads == heads
        if fail:
            raise RuntimeError("failure before atomic append")
        events.extend(add_events)
        badges.extend(add_badges)
        return Appended(len(add_events), len(add_badges))

    monkeypatch.setattr(worker.performance_store, "revisions", revisions)
    monkeypatch.setattr(RecognitionStore, "snapshot", snapshot)
    monkeypatch.setattr(RecognitionStore, "append", append)
    early = worker.reconcile(svc, END - timedelta(minutes=1))
    assert early["reasons"] == ["MONTH_NOT_CLOSED"] and early["events_appended"] == 2
    assert worker.reconcile(svc, END)["badges_appended"] == 1
    assert worker.reconcile(svc, END)["events_appended"] == 0
    assert len(badges) == 1 and badges[0].team == "A"
    history.append(changed)
    if lineage == "missing_ancestor":
        changed = _bind(changed, ga, policy, missed=("NO_REASON_ON_RECORD",))
        history.append(changed)
    heads[changed.evaluation.series_key] = changed.evaluation.evaluation_id
    if lineage != "clean":
        # A void against previously credited work needs the previous sealed evidence.
        # The monthly award and its mirror must wait with the XP reversal.
        history[0] = replace(a, evidence=None, units={}, valuation_date=None)
        deferred = worker.reconcile(svc, CLOSED)
        assert "AWARD_EVIDENCE_MISSING" in deferred["reasons"]
        assert deferred["events_appended"] == deferred["badges_appended"] == 0
        assert len(badges) == 1 and len(events) == 3
        history[0] = a
    fail = True
    assert worker.after_evaluation(svc, CLOSED)["status"] == "RETRY"
    assert len(badges) == 1 and len(events) == 3
    fail = False
    updated = worker.reconcile(svc, CLOSED)
    assert updated["events_appended"] == 3 and updated["badges_appended"] == 2
    assert [b.revoked for b in badges] == [False, True, False]
    assert [b.team for b in progression.live_badges(badges)] == ["B"]
    assert sum(e.value for e in events) == Fraction(200)
    if lineage != "clean":
        # Receipt for the completed reversal still protects replay after detail expiration.
        history[0] = replace(a, evidence=None, units={}, valuation_date=None)
    assert not worker.reconcile(svc, CLOSED)["events_appended"]
    assert len(badges) == 3 and len(events) == 6
    stale = worker.after_evaluation(svc, END)
    assert stale["status"] == "RETRY" and stale["reasons"] == ["RECOGNITION_CONTEXT_MISMATCH"]
