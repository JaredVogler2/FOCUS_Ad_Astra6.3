"""A82 / A128 and P26-20, including a real accepted plan and a fresh source cut."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.contracts.events import (
    AttendanceEvidenceFact,
    GoalAmendmentFact,
    HoldingEvidenceFact,
    LifecycleEvent,
)
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.contracts.runs import Edge
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.addition_store import AdditionStore
from focus.data.observation_store import ObservationHistory
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance.amendments import (
    AdditionIndex,
    _current,
    amend_goal,
    amendment_unit,
    assess_addition,
    current_addition,
)
from focus.performance.context import plan_inputs, registry_with_history
from focus.publication.dispatch import CurrentFacts, dispatch_check
from focus.timebase import Interval
from tests.integration.test_dispatch_accepted import _accepted, _as
from tests.integration.test_economic_steering import CUT, _steering_cut

TEAM = "PROD-A"
SHIFT = "DEMO:2026-10-26:S1"
START = CUT + timedelta(minutes=35)
PLAN = digest_id("PLN", "test")
KEY = digest_id("GOAL", (PLAN, TEAM, SHIFT))


def _phase(soi):
    return PhaseKey(JobKey("DEMO", "787", 1301, soi, None, None, None, None), "WORK", 0)


def _goal():
    phase = _phase("ORIGINAL")
    unit = EarningUnit(
        digest_id("UNIT", (KEY, phase.id, 1)),
        phase.job,
        phase,
        1,
        Fraction(41, 3),
        None,
        None,
        None,
        None,
        "MUST",
        "COMMITMENT",
        "tiers-1",
    )
    return FrozenGoal(
        KEY,
        PLAN,
        TEAM,
        SHIFT,
        Interval(START, START + timedelta(hours=8)),
        None,
        (unit,),
        unit.standard_person_minutes,
        content_sha256((unit,)),
        digest_id("POL", "grade"),
    )


def _fact(goal, at, soi="EXTRA", key="addition"):
    return GoalAmendmentFact(
        digest_id("AMD", ("demo", key)),
        key,
        at,
        at,
        goal.team,
        goal.shift_id,
        _phase(soi),
        Fraction(91, 3),
        "ELAPSED_TIMES_CREW",
        content_sha256("producer evidence"),
        "lead",
        at,
        "Extra repair requested",
    )


def test_amendment_waits_for_its_shift_and_never_mutates_b0():
    goal = _goal()
    frozen = canonical_bytes(goal)
    for at, reason in (
        (goal.window.start - timedelta(microseconds=1), "SHIFT_NOT_STARTED"),
        (goal.window.end, "SHIFT_ENDED"),
    ):
        with pytest.raises(ValueError, match=reason):
            amend_goal(goal, _fact(goal, at), plan_id=PLAN)
    raw = _fact(goal, goal.window.start)
    with pytest.raises(ValueError, match="PLAN_NOT_OF_RECORD"):
        amend_goal(goal, raw, plan_id=digest_id("PLN", "later"))
    with pytest.raises(ValueError, match="ALREADY_IN_GOAL"):
        amend_goal(goal, replace(raw, work=goal.units[0].phase), plan_id=PLAN)
    with pytest.raises(ValueError, match="FEASIBILITY_REQUIRED"):
        amend_goal(goal, replace(raw, feasibility_sha=""), plan_id=PLAN)
    approved = amend_goal(goal, raw, plan_id=PLAN)
    assert approved.goal_id == goal.id and goal.b0 + approved.unit.standard_person_minutes == 44
    assert approved == amend_goal(
        goal, replace(raw, ingested_at=goal.window.end), plan_id=PLAN, existing=(approved,)
    )
    with pytest.raises(ValueError, match="ALREADY_AMENDED"):
        amend_goal(goal, _fact(goal, START, key="second"), plan_id=PLAN, existing=(approved,))
    with pytest.raises(ValueError, match="REVISION_CONTENT_CONFLICT"):
        amend_goal(goal, replace(raw, reason="changed"), plan_id=PLAN, existing=(approved,))
    assert canonical_bytes(goal) == frozen


def test_amendment_units_are_plan():
    goal = _goal()
    unit = amend_goal(goal, _fact(goal, START), plan_id=PLAN).unit
    assert unit == amendment_unit(goal.id, _phase("EXTRA"), Fraction(91, 3))
    assert (unit.tier, unit.tier_reason, unit.segment) == ("PLAN", "AMENDMENT", None)
    assert unit.id == digest_id("UNIT", (goal.id, unit.phase.id, "AMENDMENT"))
    assert goal.units[0].tier == "MUST"
    assert unit.id != digest_id("UNIT", (goal.id, unit.phase.id, None))


def _new_jobs(root, app):
    # Two independent same-team jobs plus one waiting on an unfinished predecessor.
    folder = root / "fixtures" / "inputs" / "extras"
    _steering_cut(folder)
    cutoff = app.clock.now() - timedelta(minutes=1)
    for path in folder.glob("*.json"):
        doc = strict_loads(path.read_bytes())
        for key in ("captured_at_utc", "covered_through_utc"):
            if key in doc["receipt"]:
                doc["receipt"][key] = cutoff.isoformat()
        col = {
            "master_task_list": "SHOP_ORDER_IDENTIFIER",
            "buyoff_plan": "SHOP_ORDER_IDENTIFIER",
            "flow_budget": "JOB_NUMBER",
            "soi_cert_requirements": "SOI_ID",
        }.get(path.stem)
        if col:
            source = next(r for r in doc["rows"] if r[col] == "DEMO-1301-A1")
            for i, soi in enumerate(("EXTRA", "NEXT", "BLOCKED")):
                row = {**source, col: soi}
                if path.stem == "master_task_list":
                    row["RECORD_KEY"] = 98000 + i
                doc["rows"].append(row)
        elif path.stem == "pnet_dag":
            doc["rows"].append(dict(doc["rows"][0], SUCCESSOR_SOI="BLOCKED"))
        path.write_bytes(canonical_bytes(doc))
    store = app.repositories.plans.store
    deps = Dependencies(
        replace(app.settings, app_root=root),
        app.policies,
        Sources(store, clock=FixedClock(cutoff)),
        Snapshots(store),
    )
    req = AcquireRequest("fixture", app.settings.scope_key, cutoff, "emergency", scenario="extras")
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED", result


@pytest.fixture(scope="module")
def accepted(tmp_path_factory):
    root = tmp_path_factory.mktemp("additions")
    app, plan_id, actions = _accepted(root)
    action = actions[0]
    app = replace(app, clock=FixedClock(action.start))
    _new_jobs(root / "new", app)
    registry, _ = registry_with_history(app, app.clock.now())
    goal = registry.goal_of_record(action.pool.team, action.shift_id)
    assert goal and goal.plan_id == plan_id
    return app, goal, actions


def test_dispatch_stores_feasible_and_blocked_only_inside_shift(accepted):
    app, goal, actions = accepted
    store = AdditionStore(app.repositories.plans.store, app.settings.scope_key)

    def check(at):
        dispatch_check(replace(app, clock=FixedClock(at)), goal.plan_id, actions[0].id)
        return store.read(goal.plan_id, goal.team, goal.shift_id, at)

    at = app.clock.now()
    proposals = check(at)
    assert proposals == check(at)
    by_soi = {a.soi: a for a in proposals}
    assert set(by_soi) == {"EXTRA", "NEXT", "BLOCKED"}
    assert by_soi["BLOCKED"].reasons == ("PREDECESSOR_INCOMPLETE",)
    result = by_soi["EXTRA"]
    assert result.feasible and result.feasibility_basis == "QUALIFIED_POOL_HEADROOM"
    assert result.start >= max(a.end for a in actions)
    assert result.crew == tuple(seat.person.id for seat in actions[0].crew)
    assert result.id == digest_id("ADP", (goal.plan_id, goal.team, goal.shift_id, result.phase_id, at))
    assert current_addition(_as(app, "evaluator"), goal, result.phase_id) == result
    with pytest.raises(SqlError, match="EVALUATOR_ROLE_REQUIRED"):
        current_addition(_as(app, "web"), goal, result.phase_id)
    assert not check(goal.window.end)


def test_command_capacity_survives_replay_and_prior_additions(accepted):
    app, goal, actions = accepted
    evaluator = _as(app, "evaluator")
    first = current_addition(evaluator, goal, _phase("EXTRA").id)
    assert first.feasible
    fact = replace(
        _fact(goal, first.assessed_at),
        standard_person_minutes=first.standard_person_minutes,
        effort_basis=first.effort_basis,
        feasibility_basis=first.feasibility_basis,
        feasibility_sha=first.feasibility_sha,
    )
    kwargs = {"plan_id": goal.plan_id, "assessment": first}
    with pytest.raises(ValueError, match="STALE_VERSION"):
        amend_goal(goal, fact, expected_version=1, **kwargs)
    with pytest.raises(ValueError, match="FEASIBILITY_REQUIRED"):
        amend_goal(
            goal, replace(fact, standard_person_minutes=Fraction(1)), expected_version=0, **kwargs
        )
    added = amend_goal(goal, fact, expected_version=0, **kwargs)
    assert (added.start, added.end, added.crew) == (first.start, first.end, first.crew)
    assert amend_goal(goal, fact, expected_version=0, existing=(added,), **kwargs) == added
    later = current_addition(evaluator, goal, _phase("NEXT").id, existing=(added,))
    assert later.feasible and later.start >= added.end
    assert current_addition(evaluator, goal, actions[0].phase.id).reasons == ("ALREADY_IN_GOAL",)
    assert current_addition(evaluator, goal, first.phase_id, existing=(added,)).reasons == (
        "ALREADY_AMENDED",
    )


def test_crew_delay_cannot_break_required_concurrency(accepted):
    app, goal, _ = accepted
    plan, original = plan_inputs(app, goal.plan_id)
    at = app.clock.now()
    head = app.repositories.sources.head(app.settings.scope_key)
    latest = replace(_current(app, head, original), cutoff=at)
    current = CurrentFacts(goal.plan_id, plan, original, latest, at)
    pred, succ = _phase("NEXT").id, _phase("EXTRA").id
    current.phases[pred] = replace(current.phases[pred], actual_start=at)
    params = (current, goal.team, goal.shift_id, succ)
    ready = assess_addition(*params, goal=goal)
    assert ready.feasible and ready.start > at
    # Both jobs could open at the cutoff. The only qualified person is already
    # committed. A later slot still has capacity but misses the hard same-start gate.
    current.incoming[succ].append(
        Edge(
            digest_id("EDG", (pred, succ, "CONCURRENT", 0, "SOURCE_PNET")),
            pred,
            succ,
            "CONCURRENT",
            0,
            True,
            "TEMPLATE",
            "SOURCE_PNET",
            None,
            None,
            "SAME_START",
            None,
            (),
        )
    )
    assert assess_addition(*params, goal=goal).reasons == ("PREDECESSOR_INCOMPLETE",)


def test_post_cut_absence_and_credential_withdrawal_block_new_duty(accepted):
    app, goal, actions = accepted
    person = actions[0].crew[0].person
    at = app.clock.now()
    args = (digest_id("EVT", "absence"), "evidence", at, at, person)
    absent = AttendanceEvidenceFact(*args, goal.shift_id, False, None, at, content_sha256("evidence"))
    revoked = HoldingEvidenceFact(*args, "A", "REVOKED", at, content_sha256("evidence"))
    for history in (ObservationHistory(attendance=(absent,)), ObservationHistory(holdings=(revoked,))):
        result = current_addition(_as(app, "evaluator"), goal, _phase("EXTRA").id, history=history)
        assert result.reasons == ("CREW_UNAVAILABLE",)


def test_assigned_in_later_accepted_plan_uses_prior_goal_and_current_dispatch(accepted):
    app, goal, actions = accepted
    action = actions[0]
    plan, snapshot = plan_inputs(app, goal.plan_id)
    current = CurrentFacts(goal.plan_id, plan, snapshot, snapshot, app.clock.now())
    # A zero-obligation goal must remain valid for additions. Its synthetic
    # registry identity is not yet a database row and the proposal FK stays NULL.
    prior = digest_id("PLN", "prior")
    previous = replace(
        goal,
        plan_id=prior,
        id=digest_id("GOAL", (prior, goal.team, goal.shift_id)),
        b0=Fraction(),
        units=(),
        membership_sha=content_sha256(()),
    )
    index = AdditionIndex(current, authority_plan_id=prior)
    assessment = assess_addition(
        current, goal.team, goal.shift_id, action.phase.id, goal=previous, index=index
    )
    assert assessment.feasible and assessment.feasibility_basis == "ASSIGNED_IN_ACCEPTED_PLAN"
    assert assessment.crew == tuple(s.person.id for s in action.crew)
    assert assessment.plan_id == previous.plan_id and assessment.goal_id is None
    assert current.plan_id == goal.plan_id
    with pytest.raises(ValueError, match="OUT_OF_SCOPE"):
        assess_addition(current, "OTHER", goal.shift_id, action.phase.id, goal=previous, index=index)
    wrong = assess_addition(
        current,
        goal.team,
        goal.shift_id,
        action.phase.id,
        goal=previous,
        plan_id=goal.plan_id,
        index=index,
    )
    assert wrong.reasons == ("PLAN_NOT_OF_RECORD",)


def test_fresh_verified_work_cannot_be_retroactively_added(accepted):
    app, goal, _ = accepted
    at = app.clock.now()
    phase = _phase("EXTRA")
    event = LifecycleEvent(
        digest_id("EVT", "fresh"),
        "lifecycle_events",
        "SOURCE",
        "COMPLETED",
        phase,
        None,
        at,
        at,
        at,
        at,
        None,
        "1",
        True,
        None,
        (),
    )
    result = current_addition(
        _as(app, "evaluator"), goal, phase.id, history=ObservationHistory(events=(event,))
    )
    assert result.reasons == ("NOT_EXECUTABLE_CAPABILITY",)
