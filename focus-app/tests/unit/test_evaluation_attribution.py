"""Protect historical credit when a later schedule or correction changes the inputs."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.clock import FixedClock
from focus.codec import content_sha256
from focus.config import load_settings
from focus.contracts.events import FeedReceipt, ObservationRun
from focus.data.observation_store import ObservationHistory, Observations
from focus.data.registry import observation_feeds
from focus.ids import digest_id
from focus.performance import evaluation, history, lifecycle, outcomes
from focus.performance.registry import load_registry
from focus.policy import load_policy_set
from tests.integration.test_dispatch_accepted import _accepted, _as
from tests.unit.test_lifecycle import END, SHIFTS, TEAM, A, B, C, event, interval, plan, t


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def _snapshot(team, minutes):
    return SimpleNamespace(
        sections={
            "phases": tuple(
                SimpleNamespace(
                    key=p,
                    job=p.job.id,
                    role_demands=(SimpleNamespace(team=team),),
                    standard_person_minutes=minutes,
                )
                for p in (A, B, C)
            ),
            "workforce": SimpleNamespace(org_chart=()),
            "pools": SimpleNamespace(book=SimpleNamespace(pool_rows=())),
        },
        job_facts={p.job.id: SimpleNamespace(description=f"Description for {team}") for p in (A, B, C)},
    )


def test_offplan_work_uses_the_owner_and_standard_of_its_wall_shift(policy):
    morning = replace(plan(policy, 1), snapshot_id="morning")
    revision = replace(plan(policy, 2, t(14, 25), shifts=()), snapshot_id="afternoon")
    # A third snapshot changes the owner again but misses the S2 start.
    late = replace(plan(policy, 3, t(14, 40), shifts=()), snapshot_id="late")
    registry = lifecycle.GoalRegistry([late, revision, morning], policy, shifts=SHIFTS)
    snapshots = {
        "morning": _snapshot(TEAM, 40),
        "afternoon": _snapshot("BETA", 90),
        "late": _snapshot("GAMMA", 999),
    }
    facts = ObservationHistory(events=(event(t(8), phase=B), event(t(15), phase=C)))
    data = evaluation._inputs(
        registry, facts, SimpleNamespace(graph_snapshot_id="late"), snapshots.__getitem__
    )
    credits = lifecycle.credit_completions(registry, facts.events, as_of=END, known_phases=data.known)
    first, second = lifecycle.offplan_facts(
        registry, credits, teams={}, efforts={}, attribution=data.attribution
    )
    assert (first.shift_id, first.team, first.standard_person_minutes) == (SHIFTS[0].shift_id, TEAM, 40)
    assert (second.shift_id, second.team, second.standard_person_minutes) == (
        SHIFTS[1].shift_id,
        "BETA",
        90,
    )
    assert data.names[data.source(SHIFTS[0])][B.job.native_id] == f"Description for {TEAM}"
    assert data.names[data.source(SHIFTS[1])][C.job.native_id] == "Description for BETA"


def test_worked_hours_split_at_the_wall_even_when_credit_uses_overtime(policy):
    morning = replace(plan(policy, ot=True), snapshot_id="morning")
    reg = lifecycle.GoalRegistry([morning], policy, shifts=SHIFTS)
    facts = ObservationHistory(
        events=(event(t(15)),),
        intervals=(
            interval("work", t(14), t(15, 15), received=t(16)),
            interval("overlap", t(14, 5), t(15), received=t(16)),
            interval("other", t(14, 30), t(15), person="N", received=t(16)),
        ),
    )
    snap = _snapshot(TEAM, 45)
    data = evaluation._inputs(reg, facts, None, lambda sid: snap)
    assert [r.source_key for r in data.intervals[SHIFTS[0].shift_id]] == ["work", "overlap"]
    credits = lifecycle.credit_completions(reg, facts.events, as_of=END)
    assert set(credits.earned) == {morning.goals[0].units[0].id}

    def worked(shift, covered=True):
        return outcomes.record(
            scope="DEMO",
            team=TEAM,
            shift=shift,
            goal=reg.goal_of_record(TEAM, shift),
            plan=reg.plan_of_record(TEAM, shift),
            snapshot=snap,
            jobs=(),
            diagnostics={},
            intervals=data.intervals[shift.shift_id],
            attendance=(),
            teams=data.owners[data.source(shift)],
            interval_covered=covered,
        ).hours_worked

    assert worked(SHIFTS[0]) == Fraction(1, 2)
    assert worked(SHIFTS[1]) == Fraction(5, 4)
    assert worked(SHIFTS[1], covered=False) is None


def test_unknown_frozen_tier_keeps_cause_and_effort(policy):
    base = plan(policy, phases=((A, None), (B, None)))
    goal = base.goals[0]
    missing = replace(goal.units[0], tier=None, tier_reason="TIER_UNKNOWN")
    goal = replace(goal, units=(missing, goal.units[1]))
    reg = lifecycle.GoalRegistry([replace(base, goals=(goal,))], policy, shifts=SHIFTS)
    credits = lifecycle.credit_completions(reg, (event(t(8), phase=B),), as_of=END)
    facts = lifecycle.unit_facts(reg, goal, credits)
    first, second = outcomes.job_rows(goal.units, facts, (), (), ())
    assert first.priority_tier is None and first.outcome == "missed"
    assert set(first.causes.split(",")) == {"TIER_UNKNOWN", "NO_REASON_ON_RECORD"}
    assert second.priority_tier == "PLAN" and second.outcome == "done" and second.causes is None
    assert first.minutes + second.minutes == goal.b0


def _seal(repo, scope, snapshot_id, version, at, records):
    assert repo.append(scope, records).inserted == len(records)
    receipts = tuple(
        FeedReceipt(
            feed.name, "ROWS", True, len(records), len(records), 0, 0, at, content_sha256(records)
        )
        if feed.name == "lifecycle_events"
        else FeedReceipt(feed.name, "CERTIFIED_EMPTY", True, 0, 0, 0, 0, at, content_sha256(()))
        for feed in observation_feeds()
    )
    run = ObservationRun(scope, at, "FIXTURE", receipts, (), snapshot_id)
    assert repo.record_observation_run(run, version, at) == (False, version + 1)


def test_late_void_revises_even_an_offplan_only_shift_and_removes_current_output(tmp_path):
    # Real fixture publication and sealed observations. Only S1 has obligations.
    app, plan_id, _ = _accepted(tmp_path)
    at = app.clock.now() + timedelta(days=1)
    svc = replace(_as(app, "evaluator"), clock=FixedClock(at))
    scope = svc.settings.scope_key
    repo = Observations(svc.repositories.plans.store)
    registry = load_registry(svc, at)
    (first,) = registry.plans[plan_id].goals
    sid = registry.plans[plan_id].snapshot_id
    second = first.shift_id.removesuffix("S1") + "S2"
    assert registry.goal_of_record(first.team, second).b0 == 0
    # Also replay work that predates the plan and the normal as-of horizon.
    earlier = first.window.start - timedelta(days=3) + timedelta(hours=1)
    uncovered = f"{svc.settings.site}:{earlier.date()}:S1"

    def observed(key, instant, work, previous=None):
        kind = "VOIDED" if previous else "COMPLETED"
        row = event(instant, kind, work, key=key, supersedes=previous)
        return replace(row, id=digest_id("EVT", (scope, f"lifecycle_events:{key}#1")))

    finished = observed(
        "extra", registry.shifts[second].window.start + timedelta(hours=2), first.units[0].phase
    )
    prior = observed("prior", earlier, first.units[1].phase)
    _seal(repo, scope, sid, 0, at, (finished, prior))
    original = {row.shift_id: row for row in evaluation.evaluate_all(svc, at)}
    assert original[second].goal_id is None and original[second].status_reasons == ("NO_PLAN",)
    assert original[second].components.Uc == first.units[0].standard_person_minutes
    assert original[uncovered].status_reasons == ("NO_OBLIGATION_PLAN",)
    assert original[uncovered].components.U == 0
    assert history.evidence(svc, original[uncovered])["shift"]["jobs"][0]["outcome"] == "no_plan"

    def extras(services):
        return {
            r.shift_id: r.job.outcome
            for r in history.jobs(services, earlier.date(), first.window.start.date())
            if r.shift_id in (second, uncovered)
        }

    assert extras(svc) == {second: "unplanned", uncovered: "no_plan"}

    later = at + timedelta(hours=1)
    svc = replace(svc, clock=FixedClock(later))
    _seal(
        repo,
        scope,
        sid,
        1,
        later,
        (
            observed("void-extra", later, finished.work, finished),
            observed("void-prior", later, prior.work, prior),
        ),
    )
    corrected = {row.shift_id: row for row in evaluation.evaluate_all(svc, later)}
    assert extras(svc) == {}
    for shift in (second, uncovered):
        current = corrected[shift]
        assert current.revision == 2 and current.supersedes == original[shift].evaluation_id
        assert current.components.U == current.components.Uc == 0
        assert history.evidence(svc, current)["shift"]["jobs"] == []
        assert len(history.evidence(svc, original[shift])["shift"]["jobs"]) == 1
        assert evaluation.evaluate_shift(first.team, shift, later, svc) == current


@pytest.mark.parametrize("review", ["open", "approved", "rejected", "withdrawn", "later", "self"])
def test_single_pass_preserves_approval_and_miss_reasons(policy, monkeypatch, review):
    from focus.contracts.events import DisruptionClaim, ExcusalDecision

    # Replay the historical independent review contract.
    policy = load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"})).grading
    original = plan(policy, phases=((A, None), (B, None), (C, None)))
    registry = lifecycle.GoalRegistry([original], policy)
    goal = original.goals[0]
    first, second, third = (u.id for u in goal.units)
    claim = DisruptionClaim(
        digest_id("CLM", goal.id),
        goal.id,
        (first, second),
        "LATE_PART",
        "SUBMITTED",
        "MANUAL",
        TEAM,
        TEAM,
        "Synthetic shortage",
        "lead",
        t(15),
    )
    approval = ExcusalDecision(
        digest_id("DEC", goal.id),
        goal.id,
        (claim.id,),
        claim.units,
        "APPROVED",
        "STANDARD",
        "lead" if review == "self" else "reviewer",
        "excusal_decider",
        t(33) if review == "later" else t(16),
        None,
        unit_claims=((first, claim.id), (second, claim.id)),
    )
    claims, decisions = [claim], [approval]
    if review == "withdrawn":
        claims.append(
            replace(
                claim,
                id=digest_id("CLM", "withdraw"),
                supersedes=claim.id,
                status="WITHDRAWN",
                reported_at=t(17),
            )
        )
    if review == "rejected":
        decisions.append(
            replace(
                approval,
                id=digest_id("DEC", "reverse"),
                supersedes=approval.id,
                decision="REJECTED",
                approved_units=(),
                unit_claims=(),
                decided_at=t(17),
            )
        )
    if review == "open":
        decisions.clear()
    credits = lifecycle.credit_completions(registry, [event(t(9), phase=A)], as_of=END)
    expected = {second} if review == "approved" else set()
    baseline = lifecycle.unit_facts(
        registry,
        goal,
        credits,
        explained=() if review == "withdrawn" else (first, second),
        approved=expected,
    )
    calls = []
    builder = lifecycle.unit_facts

    def once(*args, **kwargs):
        calls.append(args[1].id)
        return builder(*args, **kwargs)

    monkeypatch.setattr(lifecycle, "unit_facts", once)
    by_goal, relief = evaluation._shift_inputs(
        registry, SimpleNamespace(claims=claims, decisions=decisions), END, credits
    )
    actual, _, _, approved, pending = by_goal[goal.id]
    assert calls == [goal.id]
    assert actual == baseline
    assert set(approved) == relief == expected
    assert actual[0].status == "EARNED" and not actual[0].approved
    assert actual[2].unit_id == third and actual[2].reasons == ("NO_REASON_ON_RECORD",)
    assert pending == int(review in {"open", "later"})
