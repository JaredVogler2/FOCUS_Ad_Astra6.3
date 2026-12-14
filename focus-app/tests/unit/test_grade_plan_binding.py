"""D-26/D-27. Frozen obligations and corrected physical output have separate clocks."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction
from pathlib import Path

from focus.performance import diagnostics, lifecycle, score
from focus.policy import load_policy
from tests.unit.test_goal_of_record_per_shift import _day
from tests.unit.test_lifecycle import END, SHIFTS, TEAM, A, B, C, event, t

POLICY = load_policy(Path(__file__).resolve().parents[2], "grading-demo-v1")
TICK = timedelta(microseconds=1)


def _grade(plans, events, shift, as_of=END):
    registry = lifecycle.GoalRegistry(plans, POLICY, shifts=SHIFTS)
    goal = registry.goal_of_record(TEAM, shift)
    credits = lifecycle.credit_completions(registry, events, as_of=as_of)
    facts = lifecycle.unit_facts(registry, goal, credits)
    extras = lifecycle.offplan_facts(
        registry,
        credits,
        teams=dict.fromkeys((A, B, C), TEAM),
        efforts=dict.fromkeys((A, B, C), Fraction(100)),
    )
    extra = tuple(e for e in extras if (e.team, e.shift_id) == (TEAM, shift.shift_id))
    components = score.components(facts, extra, (), POLICY)
    status, trace, reasons = score.score_trace(components, POLICY)
    assert status == "demonstration" and not reasons
    watch = diagnostics.swap_watch(facts, extra, tiers={u.id: u.tier for u in goal.units})
    return goal, components, trace, watch


def test_same_output_changes_adherence_with_plan_membership_but_only_diagnostics_with_tier():
    # A and B share a job number on different aircraft. Only A and C were completed.
    events = (event(t(8), phase=A), event(t(9), phase=C))
    planned = _day(POLICY, 1, t(6), 1, A, C)
    _, exact, full, _ = _grade([planned], events, SHIFTS[0])
    assert (exact.Cp, exact.Uc, full.A, full.H, full.score) == (200, 0, 1, 1, 100)

    def substitute(version, tier):
        plan = _day(POLICY, version, t(6), 1, A, B)
        (goal,) = plan.goals
        earned, missed = goal.units
        changed = replace(goal, units=(earned, replace(missed, tier=tier)))
        return _grade([replace(plan, goals=(changed,))], events, SHIFTS[0])

    _, partial, trace, must = substitute(2, "MUST")
    _, changed, retiered, fill = substitute(3, "FILL")
    assert (partial.D, partial.Cp, partial.U, partial.Uc) == (200, 100, 100, 100)
    assert (trace.A, trace.H, trace.score, trace.grade) == (1, Fraction(1, 2), 90, "A")
    assert (changed, retiered) == (partial, trace)
    assert (must.possible_swap_MUST, fill.possible_swap_MUST) == (100, 0)


def test_shift_start_binds_the_plan_and_a_late_correction_moves_credit_only_once():
    boundary = SHIFTS[1].start_utc
    morning = _day(POLICY, 1, t(5, 55), 1, A, B, overtime=True)
    afternoon = _day(POLICY, 2, boundary, 2, B, C)
    late = _day(POLICY, 3, boundary + TICK, 2, B, A)
    events = (event(t(8)), event(boundary, phase=B, key="finish"))
    correction = event(boundary - TICK, phase=B, key="finish", revision="2", ingested=t(25))
    original = (morning, afternoon)

    def replay(at):
        return [_grade((late, *original), (*events, correction), s, at) for s in SHIFTS[:2]]

    before = replay(t(25) - TICK)
    assert before == [_grade(original, events, s) for s in SHIFTS[:2]]
    after = replay(t(25))
    for pair in (before, after):
        assert [goal for goal, *_ in pair] == [p.goals[0] for p in original]
        assert sum(c.Cp for _, c, _, _ in pair) == 200
        assert all(c.B0 == c.B == 200 and c.U == 0 for _, c, _, _ in pair)
    # Regular shift wins over prior overtime. Moving back one tick excuses B in shift 2.
    assert [(c.Cp, c.E, r.score) for _, c, r, _ in before] == [(100, 0, 50), (100, 0, 50)]
    assert [(c.Cp, c.E, r.score) for _, c, r, _ in after] == [(200, 0, 100), (0, 100, 0)]
