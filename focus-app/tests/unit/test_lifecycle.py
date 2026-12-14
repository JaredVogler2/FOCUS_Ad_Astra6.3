"""Stage 21 executable history selection and as-known physical output, A56/A82/A83."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

import pytest

from focus.codec import content_sha256
from focus.contracts.events import ActualIntervalFact, GoalAmendmentFact, LifecycleEvent
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.contracts.sequence import SequenceViolation
from focus.ids import JobKey, PersonKey, PhaseKey, digest_id
from focus.performance.lifecycle import (
    GoalRegistry,
    PlanHistory,
    ShiftKey,
    actual_effort,
    credit_completions,
    derive_disappearances,
    effective_events,
    effective_intervals,
    offplan_facts,
    phase_lifecycle,
    unit_facts,
)
from focus.performance.sequence import charge_reason
from focus.policy import load_policy
from focus.timebase import Interval

DAY = date(2027, 1, 4)
A = PhaseKey(JobKey("SITE", "A", 1, "repeated", None, None, None, None), "WORK", 1)
B = replace(A, job=replace(A.job, line=2))
C = replace(A, job=replace(A.job, native_id="adjacent"))
TEAM = "ALPHA"


def t(hour, minute=0):
    return datetime(2027, 1, 4, tzinfo=UTC) + timedelta(hours=hour, minutes=minute)


SHIFTS = tuple(
    ShiftKey(f"SITE:{DAY}:S{number}", Interval(start, end))
    for number, start, end in ((1, t(6), t(14, 30)), (2, t(14, 30), t(23)), (3, t(23), t(30)))
)


@pytest.fixture(scope="module")
def policy():
    return load_policy(Path(__file__).resolve().parents[2], "grading-demo-v1")


MORNING = t(5, 55)
END = t(32)
RECEIVED = t(14)


def plan(policy, n=1, finalized=MORNING, *, shifts=(1,), phases=((A, None),), ot=False):
    pid = digest_id("PLN", n)
    goals = []
    for shift in shifts:
        s = SHIFTS[shift - 1]
        gid = digest_id("GOAL", (pid, TEAM, s.shift_id))
        units = tuple(
            EarningUnit(
                digest_id("UNIT", (gid, phase.id, segment)),
                phase.job,
                phase,
                segment,
                Fraction(15, 2),
                None,
                None,
                None,
                None,
                "PLAN",
                "RULE",
                "v1",
            )
            for phase, segment in phases
        )
        overtime = Interval(s.window.end, s.window.end + timedelta(hours=1)) if ot else None
        goals.append(
            FrozenGoal(
                gid,
                pid,
                TEAM,
                s.shift_id,
                s.window,
                overtime,
                units,
                sum((u.standard_person_minutes for u in units), Fraction()),
                content_sha256(tuple(u.id for u in units)),
                policy.policy_id,
            )
        )
    return PlanHistory(pid, finalized, tuple(goals), (DAY,), head_version=n)


def registry(policy, **kwargs):
    p = plan(policy, **kwargs)
    return GoalRegistry([p], policy, shifts=SHIFTS), p.goals[0]


def event(
    at,
    kind="COMPLETED",
    phase=A,
    *,
    key=None,
    revision="1",
    verified=None,
    segments=(),
    observed=None,
    ingested=None,
    supersedes=None,
    seq=None,
):
    key = key or kind + at.isoformat()
    observed = observed or at
    return LifecycleEvent(
        digest_id("EVT", (key, revision)),
        "lifecycle_events",
        "SOURCE",
        kind,
        phase,
        None,
        at,
        at,
        observed,
        ingested or observed,
        seq,
        revision,
        kind in {"COMPLETED", "PROGRESS"} if verified is None else verified,
        supersedes.id if supersedes else None,
        (),
        source_key=key,
        segments=segments,
        supersedes_key=supersedes.source_key if supersedes else None,
    )


def facts(reg, goal, *events, as_of=END, **kwargs):
    return unit_facts(reg, goal, credit_completions(reg, events, as_of=as_of), **kwargs)


def test_plan_of_record_per_shift_with_late_finalize(policy):
    day = (1, 2, 3)
    morning = plan(policy, 1, t(5, 55), shifts=day)
    afternoon = plan(policy, 2, t(14, 40), shifts=day)
    night = plan(policy, 3, t(22, 50), shifts=day)
    unfinalized = plan(policy, 4, None, shifts=day)
    forecast = replace(plan(policy, 5, t(5, 59), shifts=day), purpose="FORECAST")
    reg = GoalRegistry([night, unfinalized, forecast, afternoon, morning], policy)
    assert [reg.plan_of_record(TEAM, s).plan for s in SHIFTS] == [morning, morning, night]
    assert reg.goal_of_record(TEAM, SHIFTS[1]) == morning.goals[1]
    assert reg.later_goal_ids(morning.goals[1]) == (afternoon.goals[1].id, night.goals[1].id)
    assert not reg.plan_of_record(TEAM, SHIFTS[1]).stand_in
    with pytest.raises(ValueError, match="PLAN_NOT_OF_RECORD"):
        facts(reg, afternoon.goals[1], event(t(16)))
    late = plan(policy, 6, t(6, 2))
    reg = GoalRegistry([late, morning], policy)
    assert reg.plan_of_record(TEAM, SHIFTS[0]).plan == morning
    late_only = GoalRegistry([late, unfinalized, forecast], policy)
    assert late_only.plan_of_record(TEAM, SHIFTS[0]).stand_in
    exact = GoalRegistry([plan(policy, 7, t(6))], policy)
    assert not exact.plan_of_record(TEAM, SHIFTS[0]).stand_in
    assert not GoalRegistry([unfinalized, forecast], policy).plan_of_record(TEAM, SHIFTS[0])


def test_no_goal_on_covered_shift_and_no_plan_are_distinct(policy):
    reg = GoalRegistry([plan(policy, shifts=())], policy, shifts=SHIFTS)
    base = reg.goal_of_record(TEAM, SHIFTS[0])
    assert base.b0 == 0 and not base.units and reg.is_of_record(base)
    no_plan = GoalRegistry([], policy, shifts=SHIFTS)
    assert no_plan.goal_of_record(TEAM, SHIFTS[0]) is None
    for owner, expected in ((reg, False), (no_plan, True)):
        credit = credit_completions(owner, [event(t(7))], as_of=t(12))
        (row,) = offplan_facts(owner, credit, teams={A: TEAM}, efforts={A: Fraction(2)})
        assert row.no_plan is expected
        assert row.credited is not expected
        assert row.shift_id == SHIFTS[0].shift_id


def test_credit_window_shift_then_overtime_never_early(policy):
    reg, g = registry(policy, ot=True)
    for instant in (t(6), t(14, 29), t(14, 30), t(15, 29)):
        assert facts(reg, g, event(instant))[0].status == "EARNED"
    late = facts(reg, g, event(t(15, 30)))[0]
    assert late.status == "MISSED" and "COMPLETION_CREDITED_ELSEWHERE_OR_LATE" in late.reasons
    assert facts(reg, g, event(t(5, 59)))[0].reasons == ("VERIFIED_COMPLETE_BEFORE_SHIFT_START",)
    assert facts(reg, g, event(t(5, 59)))[0].status == "DONE_BEFORE_SHIFT"
    reg, g = registry(policy, phases=((A, 1), (A, 2)))
    progress = event(t(5), "PROGRESS", segments=(1,))
    assert [f.status for f in facts(reg, g, progress, event(t(7), "PROGRESS", segments=(2,)))] == [
        "MISSED",
        "EARNED",
    ]
    assert facts(reg, g, progress, as_of=t(10))[0].status == "PENDING"


def test_job_finished_in_overtime_held_by_next_plan_credits_next_shift(policy):
    reg, g = registry(policy, shifts=(1, 2), ot=True)
    e = event(t(15))
    second = reg.goal_of_record(TEAM, SHIFTS[1])
    assert facts(reg, second, e)[0].status == "EARNED"
    assert "COMPLETION_CREDITED_ELSEWHERE_OR_LATE" in facts(reg, g, e)[0].reasons
    early = event(t(13))
    assert facts(reg, g, early, e)[0].status == "EARNED"
    assert facts(reg, second, early, e)[0].status == "DONE_BEFORE_SHIFT"


def test_repeated_segments_and_final_completion_pay_once_across_goals(policy):
    reg, g = registry(policy, shifts=(1, 2), phases=((A, 1), (A, 2)))
    events = [
        event(t(13), "PROGRESS", segments=(1,)),
        event(t(15), "PROGRESS", segments=(1,)),
        event(t(16)),
    ]
    credits = credit_completions(reg, events, as_of=t(25))
    second = reg.goal_of_record(TEAM, SHIFTS[1])
    assert set(credits.earned) == {g.units[0].id, second.units[1].id}
    assert not credits.unplanned


def test_reported_completion_is_a_claim_never_credit(policy):
    reg, g = registry(policy)
    report = replace(event(t(7), "REPORTED_COMPLETION"), origin="REPORTED")
    assert facts(reg, g, report, event(t(8), verified=False))[0].reasons == ("NO_REASON_ON_RECORD",)
    with pytest.raises(ValueError, match="REPORTED_EVENT_VERIFIED"):
        replace(report, verified=True)
    assert facts(reg, g, report, explained=(g.units[0].id,))[0].reasons == ()


@pytest.mark.parametrize("kind", ["CANCELLED", "DETABBED"])
def test_cancel_before_completion_earns_nothing_and_stays_in_b0(policy, kind):
    reg, g = registry(policy)
    withdrawn = event(t(9), kind)
    before = facts(reg, g, event(t(10)), withdrawn)[0]
    assert before.status == "MISSED" and "WITHDRAWN_WORK_STAYS_IN_B0" in before.reasons
    assert before.standard_person_minutes == g.b0
    assert facts(reg, g, event(t(8)), withdrawn)[0].status == "EARNED"


def test_terminal_status_and_disappearance_are_unknown(policy):
    reg, g = registry(policy, phases=((A, None), (B, None)))
    terminal = event(t(7), "TERMINAL_STATUS")
    assert facts(reg, g, terminal, as_of=t(8))[0].status == "UNKNOWN"
    (vanished,) = derive_disappearances(reg, [B.job], t(9), scope="one")
    assert vanished.job == A.job and vanished.work is None
    assert [v.status for v in facts(reg, g, vanished)] == ["UNKNOWN", "MISSED"]
    assert facts(reg, g, vanished, event(t(7)))[0].status == "EARNED"
    assert not derive_disappearances(reg, [B.job], t(11), scope="one", events=[vanished])
    assert len(g.units) == 2


def test_reopen_revokes_and_late_void_appends(policy):
    reg, g = registry(policy)
    events = [event(t(6)), event(t(7), "REOPENED"), event(t(8))]
    assert facts(reg, g, *events[:2])[0].status == "MISSED"
    assert facts(reg, g, *events)[0].event_id == events[-1].id
    void = event(t(9), "VOIDED", supersedes=events[-1], ingested=t(26))
    assert facts(reg, g, *events, void, as_of=t(25))[0].status == "EARNED"
    assert facts(reg, g, *events, void, as_of=t(26))[0].status == "MISSED"
    restored = event(t(27), "CORRECTION", supersedes=void)
    assert facts(reg, g, *events, void, restored)[0].status == "EARNED"


def test_revisions_survive_out_of_order_data_and_do_not_cross_aircraft(policy):
    reg, g = registry(policy, phases=((A, None), (B, None)))
    old = event(t(8), key="source", revision="9")
    latest = event(t(9), key="source", revision="10", phase=B)
    assert effective_events([latest, old]) == (latest,)
    assert [f.status for f in facts(reg, g, latest, old)] == ["MISSED", "EARNED"]
    assert phase_lifecycle(
        (event(t(9), seq=1), event(t(9), "CANCELLED", seq=2)), policy
    ).completed_at == t(9)
    assert (
        phase_lifecycle((event(t(9), seq=2), event(t(9), "CANCELLED", seq=1)), policy).completed_at
        is None
    )


def test_amendment_credit_begins_at_decision_without_mutating_frozen_units(policy):
    reg, base = registry(policy)
    a = GoalAmendmentFact(
        digest_id("AMD", "a"),
        "a",
        t(8),
        t(8),
        TEAM,
        base.shift_id,
        B,
        Fraction(30),
        "FLOW_STANDARD",
        "1" * 64,
        "manager",
        t(8),
        "approved",
        goal_id=base.id,
    )
    revised = reg.with_amendments([a])
    assert revised.goals[base.id] == base and len(reg.units_for(base)) == 1
    assert revised.units_for(base)[-1].tier_reason == "AMENDMENT"
    assert facts(revised, base, event(t(7), phase=B))[-1].status == "MISSED"
    assert facts(revised, base, event(t(8), phase=B))[-1].status == "EARNED"
    assert reg.goals[base.id].b0 == Fraction(15, 2)


def interval(key, start, end, *, person="M", revision="1", void=False, received=RECEIVED):
    return ActualIntervalFact(
        digest_id("AIV", (key, revision)),
        key,
        received,
        received,
        revision,
        A,
        PersonKey(person, "fixture-demo"),
        start,
        end,
        void,
        None,
    )


def test_actual_effort_union_is_exact_by_worker_phase_and_as_known_revision():
    rows = [
        interval("a", t(6), t(8)),
        interval("b", t(7), t(9)),
        interval("c", t(6), t(6) + timedelta(seconds=10), person="N"),
    ]
    void = interval("b", t(7), t(9), void=True, revision="2", received=t(18))
    assert actual_effort(rows + [void], as_of=t(15)) == {A: Fraction(180) + Fraction(1, 6)}
    assert actual_effort(rows + [void], as_of=t(20), start=t(7, 30), end=t(9)) == {A: 30}
    assert set(effective_intervals(rows + [void])) == {rows[0], rows[2]}


def test_offplan_late_relief_unknown_standards_and_voided_sequence_charge(policy):
    reg, g = registry(policy)
    credits = credit_completions(reg, [event(t(16)), event(t(17), phase=B)], as_of=t(26))
    first = interval("a", t(14, 50), t(15))
    v = SequenceViolation(
        digest_id("SQV", "test"),
        A,
        t(14, 50),
        "START",
        "INTERVAL",
        first.id,
        True,
        "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR",
        digest_id("SNP", "graph"),
        t(17),
        (C,),
    )

    def output(*, intervals=(first,), violations=(v,), relieved=()):
        return offplan_facts(
            reg,
            credits,
            teams={A: TEAM},
            efforts={},
            violations=violations,
            intervals=intervals,
            relieved=relieved,
        )

    late, unknown = output()
    assert late.shift_id == SHIFTS[1].shift_id and late.standard_person_minutes == g.b0
    assert late.credited is False and late.reasons == (
        "LATE_FOR_GOAL:" + g.id,
        "OUT_OF_SEQUENCE_BY_CHOICE",
    )
    assert unknown.credited is None and {
        "NOT_IN_ANY_GOAL_OF_RECORD",
        "STANDARD_EFFORT_UNKNOWN",
        "TEAM_UNKNOWN",
    } <= set(unknown.reasons)
    assert output(relieved=[g.units[0].id]) == (unknown,)
    unclassified = replace(v, is_discretionary=None, classification="UNCLASSIFIED")
    row = output(violations=(unclassified,))[0]
    assert row.credited is None and "OOS_CLASSIFICATION_UNKNOWN" in row.reasons
    void = interval("a", t(14, 50), t(15), revision="2", void=True, received=t(18))
    assert charge_reason(v, (first, void)) == "TRIGGER_EVIDENCE_VOIDED"
    assert output(intervals=(first, void))[0].credited is True


def test_verified_job_level_fact_applies_to_every_phase_of_that_line_only(policy):
    qa = replace(A, kind="FINAL_QA")
    reg, g = registry(policy, phases=((A, None), (qa, None), (B, None)))
    row = replace(event(t(7)), job=A.job, work=None)
    assert [f.status for f in facts(reg, g, row)] == ["EARNED", "EARNED", "MISSED"]
    assert all(f.status == "MISSED" for f in facts(reg, g, replace(row, verified=False)))
    # Outside the goal, separate phase standards remain attached to one source attestation.
    credits = credit_completions(
        reg, [replace(row, job=C.job)], as_of=t(22), known_phases=(C, replace(C, kind="RELEASE"))
    )
    (out,) = offplan_facts(reg, credits, teams={C: TEAM}, efforts={C: Fraction(11, 3)})
    assert out.event_id == row.id and out.phase == C and out.standard_person_minutes == Fraction(11, 3)


def test_early_offplan_and_late_segment_effort_preserve_exact_standards(policy):
    reg, g = registry(policy, shifts=(2,), phases=((A, 1), (A, 2)))
    first = event(t(11), "PROGRESS", segments=(1,))
    second = event(t(25))
    credits = credit_completions(reg, [first, second], as_of=t(30))
    pulled, late = offplan_facts(reg, credits, teams={A: TEAM}, efforts={A: g.b0})
    assert pulled.reasons == ("NOT_IN_ANY_GOAL_OF_RECORD",)
    assert late.reasons == ("LATE_FOR_GOAL:" + g.id,)
    assert late.unit_ids == (g.units[1].id,)
    assert pulled.standard_person_minutes + late.standard_person_minutes == g.b0
    assert not credits.earned


def test_equal_effective_time_ambiguity_and_revised_effective_time_do_not_resurrect(policy):
    reg, goal = registry(policy)
    old = event(t(7), "TERMINAL_STATUS", key="status")
    superseding = event(t(20), "TERMINAL_STATUS", key="status", revision="2")
    superseding = replace(superseding, recorded_at=t(8), observed_at=t(9), ingested_at=t(10))
    assert facts(reg, goal, old, superseding, as_of=t(8))[0].status == "UNKNOWN"
    assert facts(reg, goal, old, superseding, as_of=t(12))[0].status == "PENDING"
    assert facts(reg, goal, old, superseding, as_of=t(20))[0].status == "UNKNOWN"


def test_source_suggested_oos_after_output_cannot_retroactively_withhold_credit(policy):
    reg, _ = registry(policy)
    finished = event(t(17), phase=B)
    later = event(t(18), "STARTED", phase=B)
    before = event(t(16), "STARTED", phase=B)
    v = SequenceViolation(
        digest_id("SQV", "after"),
        B,
        t(18),
        "START",
        "EVENT",
        later.id,
        True,
        "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR",
        digest_id("SNP", "graph"),
        t(19),
        (replace(C, job=replace(C.job, line=2)),),
    )
    credits = credit_completions(reg, [before, finished, later], as_of=t(20))
    (row,) = offplan_facts(reg, credits, teams={B: TEAM}, efforts={B: Fraction(2)}, violations=(v,))
    assert row.credited is True
    delayed = replace(v, effective_at=t(16), detected_at=t(21), trigger_id=before.id)
    (row,) = offplan_facts(
        reg, credits, teams={B: TEAM}, efforts={B: Fraction(2)}, violations=(delayed,)
    )
    assert row.credited is True


def test_multiple_triggers_select_goal_once_even_during_overtime(policy):
    from focus.performance.lifecycle import oos_facts

    reg, first = registry(policy, shifts=(1, 2), ot=True, phases=((A, 1), (A, 2)))
    second = reg.goal_of_record(TEAM, SHIFTS[1])
    credits = credit_completions(reg, (), as_of=t(26))

    def trigger(at):
        return SequenceViolation(
            digest_id("SQV", at),
            A,
            at,
            "START",
            "EVENT",
            event(at).id,
            True,
            "STARTED_WITH_KNOWN_INCOMPLETE_PREDECESSOR",
            digest_id("SNP", "graph"),
            t(17),
            (C,),
        )

    rows = oos_facts(reg, credits, [trigger(t(15)), trigger(t(14, 30)), trigger(t(5, 55))])
    assert not rows[0].planned and not rows[0].charged_once and rows[0].affected_spm == 0
    assert [r.goal_id for r in rows[1:]] == [second.id] * 4
    assert [r.charged_once for r in rows[1:]] == [True, True, False, False]
    assert sum(r.affected_spm for r in rows if r.charged_once) == 15
    assert not any(r.goal_id == first.id for r in rows)
    pending = replace(trigger(t(7)), classification="UNCLASSIFIED", is_discretionary=None)
    assert all(
        r.discretionary is None and not r.charged_once for r in oos_facts(reg, credits, [pending])
    )
    one = interval("a", t(7), t(8))
    lost = replace(trigger(t(7)), trigger_source="INTERVAL", trigger_id=one.id)
    void = interval("a", t(7), t(8), revision="2", void=True)
    assert all(r.charged_once for r in oos_facts(reg, credits, [lost], [one]))
    assert all(
        r.classification == "TRIGGER_EVIDENCE_VOIDED" and not r.charged_once
        for r in oos_facts(reg, credits, [lost], [one, void])
    )


@pytest.mark.parametrize("when", [t(5, 59), t(6), t(7, 1), t(14, 30), t(15, 30)])
def test_single_completion_and_multi_goal_matching_agree_at_boundaries(policy, when):
    # The same completion is eligible for at most the first goal. Adding a
    # future all-night goal forces the ordinary multi-goal selection algorithm.
    phases = ((A, 1), (A, 2), (B, 1))
    single = plan(policy, shifts=(1,), phases=phases, ot=True)
    multi = plan(policy, shifts=(1, 3), phases=phases, ot=True)
    row = event(when)
    results = []
    for p in (single, multi):
        reg = GoalRegistry((p,), policy)
        credits = credit_completions(reg, [row], as_of=END)
        results.append(
            (credits.phases, credits.earned, credits.unplanned, unit_facts(reg, p.goals[0], credits))
        )
    assert results[0] == results[1]
    assert len(results[0][1]) == (2 if t(6) <= when < t(15, 30) else 0)
    assert results[0][-1][-1].status == "MISSED"


def test_no_event_leaves_phase_eligible_for_miss_without_replay(policy):
    reg, goal = registry(policy, phases=((A, None), (B, None)))
    credits = credit_completions(reg, (event(t(7), "STARTED"),), as_of=END)
    assert set(credits.phases) == {A}
    assert set(credits.by_phase) == {A, B}
    assert not credits.earned and not credits.unplanned
    assert [f.status for f in unit_facts(reg, goal, credits)] == ["MISSED", "MISSED"]
