"""A31, A233, A235. Production, in-process holds and buyoffs on one job clock."""

from dataclasses import replace

import pytest

from focus.config import load_settings
from focus.data.inspections import Hold, InspectionTrigger, PhaseSpec, allocate_effort, phase_plan
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _change(policy, key, value):
    return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=value)})


def _trigger(*holds, final=False, buyoffs=()):
    return InspectionTrigger(
        job_id="job",
        has_buyoff_row=True,
        final_required=final,
        ip_required=bool(holds),
        other_buyoffs=buyoffs,
        ip_holds=tuple(Hold(i, at, minutes, f"source-{i}") for i, (at, minutes) in enumerate(holds, 1)),
        ip_hold_status="SOURCED" if holds else "NOT_REQUIRED",
        raw_counts={},
        evidence=(),
    )


def _work(specs):
    return [s.minutes for s in specs if s.kind == "WORK"]


@pytest.mark.parametrize("passed", [50, 70])
def test_in_progress_hold_positions(policy, passed):
    trigger = _trigger((passed, 20), (120, 25))
    specs, problems, carved = phase_plan(130, 70, "REMAINING_ELAPSED", trigger, policy, {})
    assert specs == [
        PhaseSpec("WORK", 50, "work"),
        PhaseSpec("IP_QA", 25, "in-process hold @120", hold=trigger.ip_holds[1]),
        PhaseSpec("WORK", 80, "work"),
    ]
    assert problems == [
        ("EXECUTABLE_ONLY", f"IP_HOLD_STATUS_UNKNOWN: hold at {passed} precedes performed 70")
    ]
    assert carved == 0


def test_all_holds_passed_leaves_remaining_production_and_final(policy):
    trigger = _trigger((25, 20), (40, 25), final=True)
    specs, problems, carved = phase_plan(60, 40, "REMAINING_ELAPSED", trigger, policy, {})
    assert len(problems) == 2
    assert [spec.kind for spec in specs] == ["WORK", "FINAL_QA"]
    assert [spec.minutes for spec in specs] == [60, 45]
    assert allocate_effort(_work(specs), 120, "ELAPSED_TIMES_CREW", 2) == [120]
    assert carved == 0


def test_only_sourced_required_holds_split_work(policy):
    trigger = _trigger((40, 45))
    for invalid in (
        replace(trigger, ip_required=False),
        replace(trigger, ip_hold_status="POSITION_INVALID"),
    ):
        specs, problems, carved = phase_plan(100, 0, "FLOW_CRITICAL_MINUTES", invalid, policy, {})
        assert specs == [PhaseSpec("WORK", 100, "work")]
        assert not problems and carved == 0  # Invalid hold reasons belong to trigger admission.


def test_segment_split_and_effort(policy):
    specs, problems, carved = phase_plan(
        500, 0, "FLOW_CRITICAL_MINUTES", _trigger(final=True), policy, {}
    )
    assert specs == [
        PhaseSpec("WORK", 167, "work segment 1/3"),
        PhaseSpec("WORK", 167, "work segment 2/3"),
        PhaseSpec("WORK", 166, "work segment 3/3"),
        PhaseSpec("FINAL_QA", 45, "final inspection"),
    ]
    assert not problems and carved == 0
    assert allocate_effort(_work(specs), 1500, "ELAPSED_TIMES_CREW", 3) == [501, 501, 498]
    assert allocate_effort([40, 40, 20], 101, "TOTAL_LABOR_MINUTES", 2) == [41, 40, 20]


@pytest.mark.parametrize("minutes", [1, 239, 240, 241, 479, 480, 481, 1440, 2401])
def test_all_segments_positive_balanced_and_conserved(policy, minutes):
    specs, problems, carved = phase_plan(minutes, 0, "FLOW_CRITICAL_MINUTES", None, policy, {})
    work = _work(specs)
    assert len(work) == (minutes + 239) // 240
    assert 0 < min(work) <= max(work) <= 240
    assert max(work) - min(work) <= 1
    assert work == sorted(work, reverse=True)
    assert sum(work) == minutes and not problems and not carved
    assert sum(allocate_effort(work, 113, "TOTAL_LABOR_MINUTES", 2)) == 113


def test_split_at_holds_before_balancing(policy):
    policy = _change(policy, "duration.max_segment_minutes", 30)
    trigger = _trigger((31, 20), (96, 25))
    specs, _, _ = phase_plan(126, 0, "FLOW_CRITICAL_MINUTES", trigger, policy, {})
    assert [(spec.kind, spec.minutes) for spec in specs] == [
        ("WORK", 16),
        ("WORK", 15),
        ("IP_QA", 20),
        ("WORK", 22),
        ("WORK", 22),
        ("WORK", 21),
        ("IP_QA", 25),
        ("WORK", 30),
    ]


def test_apportionment_exact_for_large_totals_and_tied_remainders():
    whole = 2**54
    total = 6 * whole + 2
    assert allocate_effort([1, 2, 3], total, "TOTAL_LABOR_MINUTES", 1) == [
        whole,
        2 * whole + 1,
        3 * whole + 1,
    ]
    assert allocate_effort([1, 1, 1], 2, "TOTAL_LABOR_MINUTES", 3) == [1, 1, 0]
    assert allocate_effort([0], 0, "TOTAL_LABOR_MINUTES", 0) == [0]
    with pytest.raises(ValueError, match="unknown effort basis"):
        allocate_effort([40], 40, "UNKNOWN", 1)


def test_qa_carve_out_once(policy):
    policy = _change(policy, "qa.standard_includes_inspection_minutes", True)
    trigger = _trigger((40, 20), (80, 25), final=True, buyoffs=("ODAUNITMEMBER", "PARTNER_QT"))
    specs, problems, carved = phase_plan(
        190, 0, "FLOW_CRITICAL_MINUTES", trigger, policy, {"ODAUNITMEMBER": 27}
    )
    assert carved == 90 and not problems
    assert _work(specs) == [40, 40, 20]
    assert [s.minutes for s in specs if s.kind == "IP_QA"] == [20, 25]
    assert specs[-3:] == [
        PhaseSpec("FINAL_QA", 45, "final inspection"),
        PhaseSpec("OTHER_BUYOFF", 27, "ODAUNITMEMBER buyoff", True, "ODAUNITMEMBER"),
        PhaseSpec("OTHER_BUYOFF", 20, "PARTNER_QT buyoff", True, "PARTNER_QT"),
    ]
    assert allocate_effort(_work(specs), 200, "ELAPSED_TIMES_CREW", 2) == [80, 80, 40]
    assert allocate_effort(_work(specs), 101, "TOTAL_LABOR_MINUTES", 2) == [41, 40, 20]

    for too_short in (80, 90):
        specs, problems, carved = phase_plan(too_short, 0, "FLOW_CRITICAL_MINUTES", trigger, policy, {})
        assert carved == 0
        assert specs == [PhaseSpec("WORK", too_short, "work (QA reconciliation failed)")]
        assert problems == [
            (
                "BLOCK",
                f"QA_RECONCILIATION_INVALID: standard {too_short} cannot contain 90 embedded minutes",
            )
        ]

    for basis in ("REMAINING_ELAPSED", "ELAPSED_ACTIVE_EPISODES"):
        specs, problems, carved = phase_plan(190, 0, basis, trigger, policy, {})
        assert _work(specs) == [40, 40, 110]
        assert carved == 0 and not problems


@pytest.mark.parametrize(
    ("trigger", "carved"),
    [(_trigger(), 0), (_trigger(final=True), 45), (_trigger((40, 45)), 45)],
)
def test_only_required_inspections_are_carved(policy, trigger, carved):
    policy = _change(policy, "qa.standard_includes_inspection_minutes", True)
    specs, problems, actual = phase_plan(145, 0, "FLOW_CRITICAL_MINUTES", trigger, policy, {})
    assert actual == carved
    assert sum(_work(specs)) == 145 - carved and not problems
