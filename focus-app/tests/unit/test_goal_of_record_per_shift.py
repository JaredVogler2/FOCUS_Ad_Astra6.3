"""End-to-end attribution from finalized goals to D-27 team components (A57–60)."""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from focus.contracts.sequence import SequenceViolation
from focus.ids import digest_id
from focus.performance import lifecycle, outcomes, score
from focus.policy import load_policy
from tests.unit.test_lifecycle import END, SHIFTS, TEAM, A, B, C, event, plan, t


@pytest.fixture(scope="module")
def policy():
    return load_policy(Path(__file__).resolve().parents[2], "grading-demo-v1")


def _day(policy, version, finalized, shift, *phases, minutes=100, overtime=False):
    p = plan(
        policy,
        version,
        finalized,
        shifts=(shift,),
        phases=tuple((ph, None) for ph in phases),
        ot=overtime,
    )
    (g,) = p.goals
    units = tuple(replace(u, standard_person_minutes=Fraction(minutes)) for u in g.units)
    goal = replace(g, units=units, b0=Fraction(minutes * len(units)))
    return replace(p, goals=(goal,))


def _result(reg, shift, events, *, violations=()):
    credits = lifecycle.credit_completions(reg, events, as_of=END)
    goal = reg.goal_of_record(TEAM, shift)
    units = reg.units_for(goal) if goal else ()
    facts = lifecycle.unit_facts(reg, goal, credits) if goal else ()
    extras = lifecycle.offplan_facts(
        reg,
        credits,
        teams=dict.fromkeys((A, B, C), TEAM),
        efforts=dict.fromkeys((A, B, C), Fraction(100)),
        violations=violations,
    )
    offplan = tuple(e for e in extras if e.shift_id == shift.shift_id)
    oos = tuple(
        v for v in lifecycle.oos_facts(reg, credits, violations) if goal and v.goal_id == goal.id
    )
    c = score.components(facts, offplan, oos, reg.policy)
    jobs = outcomes.job_rows(units, facts, offplan, oos, ())
    assert sum(j.minutes for j in jobs if j.origin) == c.B
    for status, minutes in (("done", c.Cp), ("excused", c.E), ("unplanned", c.U)):
        assert sum(j.minutes for j in jobs if j.outcome == status) == minutes
    gaps = () if goal else ("NO_OBLIGATION_PLAN",)
    return c, score.status_and_score(c, reg.policy, gaps), jobs


@pytest.mark.parametrize("done, expected", [((), "0.0"), ((A,), "50.0"), ((A, C), "90.0")])
def test_late_proposal_never_rewrites_the_team_obligation(policy, done, expected):
    # The same job number occurs on two aircraft. The late revision swaps B for C.
    base = _day(policy, 1, t(5, 55), 2, A, B)
    later = _day(policy, 2, t(14, 40), 2, A, C)
    reg = lifecycle.GoalRegistry([later, base], policy, shifts=SHIFTS)
    assert reg.goal_of_record(TEAM, SHIFTS[1]) == base.goals[0]
    events = [event(t(15, i), phase=phase) for i, phase in enumerate(done)]
    c, result, jobs = _result(reg, SHIFTS[1], events)
    assert c.B0 == c.B == 200 and c.Cp == (100 if A in done else 0)
    assert c.U == c.Uc == (100 if C in done else 0)
    assert result[1] == Decimal(expected)
    assert [j.outcome for j in jobs if j.line_number == B.job.line] == ["missed"]


@pytest.mark.parametrize("with_plan", [True, False])
def test_covered_empty_goal_and_uncovered_day_pool_differently(policy, with_plan):
    # P22-10 and Y12-01. A plan can cover the day without a row for this shift.
    plans = [_day(policy, 1, t(6), 3, B)] if with_plan else []
    reg = lifecycle.GoalRegistry(plans, policy, shifts=SHIFTS)
    c, result, (job,) = _result(reg, SHIFTS[0], [event(t(8))])
    assert c.B0 == c.B == c.E == c.Cp == c.O == 0
    assert result[:3] == ("neutral", None, None)
    assert (reg.goal_of_record(TEAM, SHIFTS[0]) is not None) == with_plan
    if with_plan:
        assert result[3] == ("NO_PLAN",)
        assert job.outcome == "unplanned" and c.U == c.Uc == 100
    else:
        assert result[3] == ("NO_OBLIGATION_PLAN",)
        assert job.outcome == "no_plan" and c.U == c.Uc == 0
    assert job.minutes == 100


def test_cutoff_gap_completion_earns_once_and_excuses_the_next_obligation(policy):
    first = _day(policy, 1, t(5, 55), 1, A)
    second = _day(policy, 2, t(14, 25), 2, A, B)
    reg = lifecycle.GoalRegistry([first, second], policy, shifts=SHIFTS)
    events = [event(t(14, 29)), event(t(15), phase=B)]
    prior, _, _ = _result(reg, SHIFTS[0], events)
    later, result, jobs = _result(reg, SHIFTS[1], events)
    assert prior.Cp == 100 and prior.U == 0
    assert later.B0 == later.B == 200 and later.E == later.Cp == 100
    assert result[1] == Decimal("100.0")
    assert "DONE_BEFORE_SHIFT" in jobs[0].causes
    _, result, _ = _result(reg, SHIFTS[1], [event(t(14, 29)), event(t(14, 28), phase=B)])
    assert result == ("neutral", None, None, ("ALL_EXCUSED",))


def test_last_on_time_plan_replaces_prior_overtime_for_the_same_phase(policy):
    first = _day(policy, 1, t(5, 55), 1, A, B, minutes=200, overtime=True)
    second = _day(policy, 2, t(14, 30), 2, B)
    reg = lifecycle.GoalRegistry([second, first], policy, shifts=SHIFTS)
    events = [event(t(8)), event(t(14, 30), phase=B)]
    morning, _, _ = _result(reg, SHIFTS[0], events)
    afternoon, _, _ = _result(reg, SHIFTS[1], events)
    assert (morning.D, morning.Cp, afternoon.D, afternoon.Cp) == (400, 200, 100, 100)
    assert score.status_and_score(score.pooled((morning, afternoon)), policy)[1] == Decimal("60.0")


def test_duplicate_planned_violation_once_and_extra_without_a_second_charge(policy):
    p = _day(policy, 1, t(5, 55), 1, A, minutes=200)
    reg = lifecycle.GoalRegistry([p], policy, shifts=SHIFTS)
    starts = [event(t(7, i), "STARTED", phase=ph) for i, ph in enumerate((A, A, C))]
    violations = tuple(
        SequenceViolation(
            digest_id("SQV", e.id),
            e.work,
            e.effective_at,
            "START",
            "EVENT",
            e.id,
            True,
            "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR",
            digest_id("SNP", 1),
            t(10),
            (C if e.work == A else A,),
        )
        for e in starts
    )
    events = [*starts, event(t(8)), event(t(9), phase=C)]
    c, result, jobs = _result(reg, SHIFTS[0], events, violations=violations)
    assert c.Cp == c.B == c.oos_affected == 200
    assert (c.U, c.Uc, c.O) == (100, 0, 20)
    assert result[1] == Decimal("90.0")
    assert all(j.out_of_sequence for j in jobs)
