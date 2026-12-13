"""All open jobs contribute to finish. Missing evidence is never converted to zero."""

from dataclasses import replace
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.data.scope import CensusJob, StatusClass
from focus.economics.evaluator import (
    JobDisposition,
    JobRelease,
    aircraft_completions,
    line_costs,
    objective_status,
    outcome_states,
    readiness_gaps,
    summarize,
)
from focus.economics.registry import EconomicsRegistry
from focus.economics.types import Completion
from focus.engine.max.optimizer.comparator import evaluate_key
from focus.ids import JobKey
from focus.policy import load_policy_set
from focus.timebase import from_minute
from tests.unit.test_economics_registry import DUE, _term


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _job(line, native, disposition="ADMITTED", reasons=()):
    key = JobKey("SITE", "787", line, native, None, None, None, None)
    status = StatusClass.TERMINAL_COMPLETE if disposition == "VERIFIED_COMPLETE" else StatusClass.OPEN
    return CensusJob(key, key.id, 1, status, disposition, reasons)


def _missing(line, cause):
    term = _term(line, "100")
    return replace(
        term,
        status="UNSUPPORTED" if cause.startswith("UNSUPPORTED") else "UNKNOWN",
        reasons=(cause,),
        daily_rate_text=term.daily_rate_text if cause == "DUE_UNKNOWN" else None,
        daily_rate_cents=None,
        due_minute=None if cause == "DUE_UNKNOWN" else term.due_minute,
    )


def _status(plan, economics, jobs, minute=DUE):
    snapshot = SimpleNamespace(
        sections={"economics": economics},
        census=SimpleNamespace(by_id={job.job_id: job for job in jobs}),
    )
    return objective_status(plan, snapshot, from_minute(minute))


def test_last_release_is_stable_and_an_earlier_conditional_job_matters():
    first, second, third = (_job(1, name) for name in ("A", "B", "C"))
    anchor = _job(2, "ANCHOR", "VERIFIED_COMPLETE")
    blocked = _job(3, "BLOCKED", "BLOCKED", ("CS_WINDOW_GAP",))
    missing = _job(4, "LOST")
    jobs = [first, second, third, anchor, blocked, missing]
    releases = {
        first.job_id: JobRelease(DUE - 50, conditional=True),
        second.job_id: JobRelease(DUE),
        third.job_id: JobRelease(DUE),
        anchor.job_id: JobRelease(DUE + 400),
    }
    result = aircraft_completions(iter(jobs), {}, releases, [1, 2, 3, 4])
    assert aircraft_completions(reversed(jobs), {}, releases, [1, 2, 3, 4]) == result
    assert result[1] == Completion(1, "CONDITIONAL", DUE, max(second.job_id, third.job_id), None)
    assert result[2] == Completion(2, "NO_OPEN_WORK", None, None, None)
    assert result[3] == Completion(3, "UNKNOWN", None, None, (blocked.job_id, "CS_WINDOW_GAP"))
    assert result[4] == Completion(4, "UNKNOWN", None, None, (missing.job_id, "RELEASE_MISSING"))


def test_t08_unknown_causes(policy):
    terms = {
        1: _missing(1, "NO_EFFECTIVE_TERM"),
        2: _missing(2, "TERM_VERSION_CONFLICT"),
        3: _missing(3, "DUE_UNKNOWN"),
        4: _term(4, "99999"),
        5: _term(5, "58282.43"),
    }
    jobs = [_job(line, "GOOD") for line in terms]
    releases = {job.job_id: JobRelease(DUE + 1) for job in jobs}
    held = [_job(4, "HELD"), _job(4, "HELD2"), _job(4, "QA")]
    jobs.extend(held)
    reasons = ("PART_NOT_RECEIVED: 12", "PART_NOT_RECEIVED: 13", "QA_HOLD")
    releases.update({job.job_id: JobRelease(None, reason=reason) for job, reason in zip(held, reasons)})
    completions = aircraft_completions(reversed(jobs), {}, releases, terms)
    unplaced = min((job.job_id, reason) for job, reason in zip(held, reasons))
    assert completions[4] == Completion(4, "UNKNOWN", None, None, unplaced)
    assert aircraft_completions(jobs, {}, releases, terms) == completions
    costs = line_costs(EconomicsRegistry(terms, policy), completions, DUE)
    summary = summarize(costs)
    assert summary.unknown_lines == {1, 2, 3, 4}
    assert summary.unknown_by_reason == {
        "NO_EFFECTIVE_TERM": 1,
        "TERM_VERSION_CONFLICT": 1,
        "DUE_UNKNOWN": 1,
        "COMPLETION_UNKNOWN": 1,
    }
    for line in summary.unknown_lines:
        assert costs[line].controllable_cents is costs[line].penalty_cents is None
        assert costs[line].unavoidable_cents is costs[line].delay_minutes is None
    key = evaluate_key(
        policy,
        SimpleNamespace(placements={}, deferred={}),
        summary,
        {},
        SimpleNamespace(all_items=tuple),
    )
    assert key.unknown == summary.unknown_lines
    assert dict(key.fields)["unknown_completion_aircraft"] == 4
    assert dict(key.fields)["controllable_known_cents"] == Fraction(5_828_243, 1440)
    plan = SimpleNamespace(
        purpose="EXECUTABLE",
        costs=costs,
        completions=completions,
        dispositions={
            job: JobDisposition("DEFERRED", r.reason)
            if r.minute is None
            else JobDisposition("SCHEDULED")
            for job, r in releases.items()
        },
    )
    block = _status(plan, terms, jobs)
    assert block["plan"] == "EXECUTABLE"
    assert block["aircraft_without_due_date"] == [3]
    assert block["aircraft_without_rate"] == [1, 2]
    assert block["aircraft_without_finish"] == [4]
    assert block["past_due_when_planned"] == [1, 2, 4, 5]
    assert block["unplanned_open_jobs"] == 3
    assert list(block["unplanned_open_jobs_by_reason"].items()) == [
        ("PART_NOT_RECEIVED", 2),
        ("QA_HOLD", 1),
    ]


def test_controllable_is_exact_and_conditional_is_priced(policy):
    terms = {1: _term(1, "60000"), 2: _term(2, "0"), 3: _term(3, "1440", floor=500_000)}
    completions = {
        1: Completion(1, "CONDITIONAL", DUE + 2160, "A", None),
        2: Completion(2, "KNOWN", DUE + 800, "B", None),
        3: Completion(3, "KNOWN", DUE + 1200, "C", None),
    }
    costs = line_costs(EconomicsRegistry(terms, policy), completions, DUE + 340)
    assert costs[1].penalty_cents == 9_000_000
    assert costs[1].delay_minutes == 2160
    assert costs[1].unavoidable_cents == Fraction(4_250_000, 3)
    assert costs[1].controllable_cents == Fraction(22_750_000, 3)
    assert outcome_states(costs[1], completions[1])["CostState"] == "CONDITIONAL"
    assert outcome_states(costs[2], completions[2])["CostState"] == "ZERO"
    assert outcome_states(costs[3], completions[3])["CostState"] == "KNOWN"
    summary = summarize(costs)
    assert summary.conditional_lines == {1}
    assert summary.known_lines == {2, 3}
    assert not summary.unknown_lines
    assert summary.controllable_known_cents == Fraction(22_750_000, 3)
    assert summary.unavoidable_known_cents == Fraction(4_250_000, 3) + 500_000


def test_empty_aircraft_keeps_fixed_liability_and_precise_unknown_reasons(policy):
    terms = {1: _term(1, "60000"), 2: _missing(2, "UNSUPPORTED_CURVE"), 3: _missing(3, "DUE_UNKNOWN")}
    jobs = [_job(line, "FINISHED", "VERIFIED_COMPLETE") for line in terms]
    completions = aircraft_completions(jobs, {}, {}, terms)
    costs = line_costs(EconomicsRegistry(terms, policy), completions, DUE + 340)
    assert costs[1].delay_minutes is None
    assert costs[1].penalty_cents == costs[1].unavoidable_cents == Fraction(4_250_000, 3)
    assert costs[1].controllable_cents == 0
    assert outcome_states(costs[1], completions[1]) == {
        "CostState": "ZERO",
        "FinishState": "UNKNOWN",
        "CostUnknownReason": None,
    }
    assert costs[2].status == "UNSUPPORTED"
    for line, code in ((2, "UNSUPPORTED_CURVE"), (3, "DUE_UNKNOWN")):
        assert outcome_states(costs[line], completions[line]) == {
            "CostState": "UNKNOWN",
            "FinishState": "UNKNOWN",
            "CostUnknownReason": code,
        }
    plan = SimpleNamespace(
        purpose="FORECAST",
        costs=costs,
        completions=completions,
        dispositions={job.job_id: JobDisposition("VERIFIED_COMPLETE") for job in jobs},
    )
    block = _status(plan, terms, jobs)
    assert block["finish_known"] == block["finish_conditional"] == block["finish_unknown"] == 0
    assert block["aircraft_without_finish"] == []
    assert block["cost_known"] == 1
    assert block["unplanned_open_jobs"] == 0
    assert block["cost_unknown_by_reason"] == {"UNSUPPORTED_CURVE": 1, "DUE_UNKNOWN": 1}


@pytest.mark.parametrize(
    ("known", "steering", "message"),
    [
        (
            0,
            "none",
            "None of the 4 aircraft have a late-delivery cost, so the plan was not chosen on cost.",
        ),
        (2, "partial", "Plans are compared on late-delivery cost for 2 of 4 aircraft."),
        (4, "full", "Plans are compared on late-delivery cost for all 4 aircraft."),
    ],
)
def test_a76_cost_steering_states(policy, known, steering, message):
    terms = {
        i: _term(i, "100") if i <= known else _missing(i, "NO_EFFECTIVE_TERM") for i in (4, 1, 3, 2)
    }
    jobs = [_job(line, "A") for line in terms]
    releases = {job.job_id: JobRelease(DUE, conditional=job.key.line == 1) for job in jobs}
    completions = aircraft_completions(jobs, {}, releases, terms)
    costs = line_costs(EconomicsRegistry(terms, policy), completions, DUE - 1)
    plan = SimpleNamespace(
        purpose="FORECAST",
        costs=costs,
        completions=completions,
        dispositions={
            j: JobDisposition("CONDITIONAL", "PART_ETA")
            if r.conditional
            else JobDisposition("SCHEDULED")
            for j, r in releases.items()
        },
    )
    assert _status(plan, terms, jobs, DUE - 1) == {
        "plan": "FORECAST",
        "message": message,
        "cost_steering": steering,
        "aircraft": 4,
        "cost_known": known,
        "rate_known": known,
        "aircraft_without_rate": list(range(known + 1, 5)),
        "due_date_known": 4,
        "aircraft_without_due_date": [],
        "past_due_when_planned": [],
        "finish_known": 3,
        "finish_conditional": 1,
        "finish_unknown": 0,
        "aircraft_without_finish": [],
        "cost_unknown_by_reason": {"NO_EFFECTIVE_TERM": 4 - known} if known < 4 else {},
        "unplanned_open_jobs": 0,
        "unplanned_open_jobs_by_reason": {},
    }


def test_readiness_gaps_include_calendar_coverage_largest_first():
    snapshot = SimpleNamespace(
        gaps_summary={
            "CALENDAR_NO_DAYS_LEFT": 1,
            "REQUIREMENTS_UNKNOWN": 10,
            "CALENDAR_ENDS_BEFORE_DUE": 1,
        }
    )
    assert list(readiness_gaps(snapshot).items()) == [
        ("REQUIREMENTS_UNKNOWN", 10),
        ("CALENDAR_ENDS_BEFORE_DUE", 1),
        ("CALENDAR_NO_DAYS_LEFT", 1),
    ]


def test_inventory_mismatch_never_drops_work(policy):
    job = _job(4, "A")
    with pytest.raises(ValueError, match="JOB_OUTSIDE_CENSUS"):
        aircraft_completions([job], {}, {}, [5])
    terms = {4: _term(4, "9000")}
    registry = EconomicsRegistry(terms, policy)
    with pytest.raises(ValueError, match="INCOMPLETE_AIRCRAFT_INVENTORY"):
        line_costs(registry, {}, DUE)
    completions = aircraft_completions([job], {}, {job.job_id: JobRelease(DUE)}, terms)
    plan = SimpleNamespace(
        costs=line_costs(registry, completions, DUE), completions=completions, dispositions={}
    )
    with pytest.raises(ValueError, match="INCOMPLETE_JOB_INVENTORY"):
        _status(plan, terms, [job])


def test_open_release_cannot_erase_liability_accrued_before_the_cut(policy):
    registry = EconomicsRegistry({1: _term(1, "60000")}, policy)
    comp = Completion(1, "KNOWN", DUE, "A", None)
    with pytest.raises(ValueError, match="OPEN_RELEASE_BEFORE_CUTOFF"):
        line_costs(registry, {1: comp}, DUE + 60)
