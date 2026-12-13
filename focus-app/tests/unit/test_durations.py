"""Crew and elapsed authority across a single immutable multi-aircraft cut."""

from dataclasses import replace
from datetime import timedelta
from fractions import Fraction

import pytest

from focus.contracts.runs import DurationEstimate, Unavailable
from focus.data.datasets import CaptureResult
from focus.data.durations import DurationsStep, flow_index
from focus.data.qualifications import QualificationsStep
from focus.data.snapshot_builder import admit
from focus.data.workforce import WorkforceStep
from focus.ids import digest_id
from tests.unit.test_workforce import CUT, _context


def _job(soi="FGI", line=1301, **extra):
    return {
        "LINE_NUMBER": line,
        "SHOP_ORDER_IDENTIFIER": soi,
        "SHOP_ORDER_STATUS": "PLANNED",
        "TEAM": "PROD-B",
        "MINOR_MODEL_IDENT": "9",
        "IS_REWORK": False,
        **extra,
    }


def _flow(soi="FGI", line=1301, **extra):
    return {
        "LINE_NUMBER": line,
        "JOB_NUMBER": soi,
        "CRITICAL_FLOW_MINUTES": 30,
        "TOTAL_MECHANICS": 2,
        "PRIMARY_MECHANIC_COUNT": 1,
        "TOTAL_LABOR_MINUTES": 89,
        "LOAD_TIMESTAMP": "2026-10-26T05:59:00",
        **extra,
    }


def _progress(**extra):
    return {
        "LINE_NUMBER": 1301,
        "SOI": "FGI",
        "AS_OF_UTC": CUT.isoformat(),
        "PERFORMED_ELAPSED_MINUTES": 40,
        "REMAINING_ELAPSED_MINUTES": 60,
        **extra,
    }


def _classification(cls="NC"):
    return {"LINE_NUMBER": 1301, "CHILD_SOI": "FGI", "REWORK_CLASS": cls}


def _episodes(count=30, *, age=1, **extra):
    return [
        {
            "EPISODE_KEY": f"episode-{i}",
            "REWORK_CLASS": "NC",
            "TEAM": "PROD-B",
            "MODEL": "9",
            "CREW": 2,
            "SOURCE_REVISION": "1",
            "OBSERVED_AT_UTC": CUT.isoformat(),
            "ELAPSED_MINUTES": str(30 + i),
            "PERSON_EFFORT_MINUTES": "1000",
            "CYCLE_MINUTES": "1500",
            "STATUS": "verified_complete",
            "COMPLETED_AT_UTC": (CUT - timedelta(days=age)).isoformat(),
            **extra,
        }
        for i in range(count)
    ]


def _admit(*, jobs=None, flow=None, classes=(), progress=(), episodes=(), override=None, **other):
    jobs = jobs or [_job()]
    supplied = {
        "master_task_list": jobs,
        "flow_budget": [_flow()] if flow is None else flow,
        "work_progress": progress,
        "duration_episodes": episodes,
        "rework_classification": classes,
        "requirement_census": [
            {
                "LINE_NUMBER": j["LINE_NUMBER"],
                "SOI_ID": j["SHOP_ORDER_IDENTIFIER"],
                "STATUS": "AFFIRMATIVELY_NONE",
                "EVIDENCE_REF": "review",
            }
            for j in jobs
        ],
        **other,
    }
    ctx = _context(
        {
            name: rows
            if isinstance(rows, CaptureResult)
            else CaptureResult(name, "ROWS" if rows else "CERTIFIED_EMPTY", tuple(rows))
            for name, rows in supplied.items()
        }
    )
    if override:
        key, value = override
        ctx.policy = replace(
            ctx.policy,
            values={
                **ctx.policy.values,
                key: replace(ctx.policy.raw(key), value=value),
            },
        )
        ctx.policy_set = replace(ctx.policy_set, planning=ctx.policy)
    result = admit(ctx, steps=(WorkforceStep(), QualificationsStep(), DurationsStep()))
    facts = result.sections["durations"]
    return result, facts, list(facts.estimates.values())


def _one(**kw):
    result, _, (estimate,) = _admit(**kw)
    if isinstance(estimate, Unavailable):
        assert result.book.final(estimate.job_id) == "BLOCKED"
        assert all(reason in result.book.reasons(estimate.job_id) for reason in estimate.reasons)
    return estimate


def _reason(estimate, code):
    assert isinstance(estimate, Unavailable)
    assert estimate.reasons[0].partition(":")[0] == code


def test_flow_lookup_is_exact_composite_key():
    _, _, (a, b, c, d) = _admit(
        jobs=[_job(), _job(line=1302), _job("FGI "), _job("fgi")],
        flow=[_flow(), _flow(line=1302, CRITICAL_FLOW_MINUTES=40)],
    )
    assert (a.elapsed_minutes, b.elapsed_minutes) == (30, 40)
    assert a.basis == b.basis == "FLOW_CRITICAL_MINUTES"
    assert a.statistic is None and a.statistic_id is None
    _reason(c, "STANDARD_MISSING")
    _reason(d, "STANDARD_MISSING")


def test_total_mechanics_is_simultaneous_crew_not_primary():
    estimate = _one(flow=[_flow(TOTAL_MECHANICS=3, PRIMARY_MECHANIC_COUNT=2)])
    assert estimate.crew_size == 3
    assert estimate.standard_person_minutes == 90


@pytest.mark.parametrize("value", [None, 0, -1])
def test_invalid_crew_never_defaults_to_one(value):
    estimate = _one(flow=[_flow(TOTAL_MECHANICS=value)])
    _reason(estimate, "FLOW_CREW_INVALID")
    assert f"TOTAL_MECHANICS={value}" in estimate.reasons[0]
    assert estimate.crew_size is None


def test_sequential_semantics_blocks_every_job():
    _, _, estimates = _admit(
        jobs=[_job(), _job(line=1302)],
        flow=[_flow(), _flow(line=1302)],
        override=("duration.total_mechanics_semantics", "SEQUENTIAL"),
    )
    for estimate in estimates:
        _reason(estimate, "FLOW_SEMANTICS_SEQUENTIAL")
        assert estimate.crew_size == 2


def test_flow_conflict_beats_missing_and_identical_repeats_collapse():
    latest = _flow(LOAD_TIMESTAMP="2026-10-26T06:00:00")
    result, facts, (estimate,) = _admit(flow=[_flow(), latest, _flow()])
    assert isinstance(estimate, DurationEstimate)
    row = facts.flow[1301, "FGI"]
    assert row.load_timestamp == latest["LOAD_TIMESTAMP"]
    assert row.evidence.ordinal == 1 and row.evidence.source_clock == CUT
    assert row.evidence.dataset_id == digest_id("DS", (result.ctx.run.id, "flow_budget"))
    assert estimate.evidence == (row.evidence,)
    assert estimate.source_hash != _one().source_hash
    assert flow_index([row, row]) == ({(1301, "FGI"): row}, {})
    _, facts, (bad,) = _admit(
        flow=[
            _flow(),
            _flow(CRITICAL_FLOW_MINUTES=70),
            _flow(ASSIST_LABOR_MINUTES=3),
            _flow(DURATION_SOURCE="alternate"),
        ]
    )
    _reason(bad, "FLOW_CONFLICT")
    assert not facts.flow and bad.reasons == (facts.flow_conflicts[1301, "FGI"],)
    assert "assist_labor_minutes, critical_flow_minutes, duration_source" in bad.reasons[0]


@pytest.mark.parametrize("critical", [None, 0, -1])
def test_control_standard_required_even_for_progress_and_rework(critical):
    rows = [_flow(CRITICAL_FLOW_MINUTES=critical)]
    for estimate in (
        _one(flow=rows),
        _one(flow=rows, jobs=[_job(SHOP_ORDER_STATUS="IN WORK")], progress=[_progress()]),
        _one(flow=rows, classes=[_classification()], episodes=_episodes()),
    ):
        _reason(estimate, "STANDARD_INVALID")
        assert estimate.crew_size == 2


def test_total_labor_effort_is_not_multiplied_again():
    basis = ("duration.standard_effort_basis", "TOTAL_LABOR_MINUTES")
    assert _one(override=basis).standard_person_minutes == 89
    for labor in (None, 0, -1):
        estimate = _one(override=basis, flow=[_flow(TOTAL_LABOR_MINUTES=labor)])
        _reason(estimate, "STANDARD_EFFORT_UNAVAILABLE")
        assert estimate.crew_size == 2


def test_in_progress_uses_remaining_elapsed():
    jobs = [_job(SHOP_ORDER_STATUS="IN WORK")]
    result, facts, (estimate,) = _admit(
        jobs=jobs,
        progress=[
            _progress(AS_OF_UTC=(CUT + timedelta(seconds=1)).isoformat(), REMAINING_ELAPSED_MINUTES=5),
            _progress(),
        ],
        classes=[_classification()],
    )
    progress = facts.progress[1301, "FGI"]
    assert progress.performed_elapsed_minutes == 40 and progress.remaining_elapsed_minutes == 60
    assert progress.evidence.ordinal == 1 and progress.as_of_utc == CUT
    assert estimate.elapsed_minutes == 60 and estimate.standard_person_minutes == 120
    assert estimate.basis == "REMAINING_ELAPSED" and estimate.statistic is None
    assert estimate.evidence[-1] == progress.evidence
    assert result.book.final(estimate.job_id) == "ADMITTED"
    for remaining in (0, -1):
        _reason(
            _one(jobs=jobs, progress=[_progress(REMAINING_ELAPSED_MINUTES=remaining)]),
            "REMAINING_NONPOSITIVE",
        )
    _reason(_one(jobs=jobs), "REMAINING_UNKNOWN")
    _reason(
        _one(jobs=jobs, progress=[_progress(), _progress(REMAINING_ELAPSED_MINUTES=2)]),
        "REMAINING_UNKNOWN",
    )


def test_progress_on_other_status_is_information_only():
    result, facts, (estimate,) = _admit(progress=[_progress()])
    assert not facts.progress
    assert estimate.elapsed_minutes == 30 and result.book.final(estimate.job_id) == "ADMITTED"
    assert [(g.effect, g.entity_key) for g in result.gaps if g.code == "WORK_PROGRESS_NOT_IN_WORK"] == [
        ("INFO", estimate.job_id)
    ]


def test_rework_without_classification_is_blocked():
    _reason(_one(jobs=[_job(IS_REWORK=True)]), "REWORK_CLASS_UNKNOWN")
    for bad in ("nc", "NC ", "other", None):
        _reason(_one(classes=[_classification(bad)]), "REWORK_CLASS_UNKNOWN")
    for flag in (None, False):
        estimate = _one(jobs=[_job(IS_REWORK=flag)], classes=[_classification()], episodes=_episodes())
        assert estimate.statistic == "P75"


def test_scheduled_minutes_are_ceiling_of_elapsed_p75_not_effort():
    result, facts, (estimate,) = _admit(classes=[_classification()], episodes=_episodes())
    assert estimate.precise_elapsed == Fraction("51.75")
    assert estimate.elapsed_minutes == 52 and estimate.standard_person_minutes == 104
    assert estimate.basis == "ELAPSED_ACTIVE_EPISODES" and estimate.group_level == "EXACT"
    assert estimate.policy_id == result.ctx.policy.policy_id
    assert estimate.statistic_id == next(s.id for s in facts.statistics if s.group_level == "EXACT")
    assert [e.ordinal for e in estimate.evidence] == [0, 0]
    assert {e.dataset_id for e in facts.episodes} == {
        digest_id("DS", (result.ctx.run.id, "duration_episodes"))
    }


def test_insufficient_or_stale_cohort_is_unavailable():
    for rows in (_episodes(29), _episodes(age=366)):
        estimate = _one(classes=[_classification()], episodes=rows)
        _reason(estimate, "DURATION_UNAVAILABLE")
        assert estimate.crew_size == 2
    assert _one(classes=[_classification()], episodes=_episodes(age=365)).elapsed_minutes == 52


def test_group_fallback_order():
    kwargs = {"classes": [_classification()], "episodes": _episodes(MODEL="other")}
    assert _one(**kwargs).group_level == "CLASS_TEAM"
    assert _one(**kwargs, jobs=[_job(TEAM="other")]).group_level == "CLASS"
    _reason(_one(**kwargs, override=("duration.group_fallback", ())), "DURATION_UNAVAILABLE")


def test_actual_labor_never_feeds_elapsed():
    for capture in ((), CaptureResult("duration_episodes", "FAILED", tuple(_episodes()))):
        estimate = _one(
            classes=[_classification()],
            episodes=capture,
            actual_labor=[{"LABOR_MINUTES": 999}],
            labor_shift=[{"LABOR_MINUTES": 999}],
        )
        _reason(estimate, "DURATION_UNAVAILABLE")


def test_no_estimates_for_anchors_existing_blocks_preserved():
    result, facts, (estimate,) = _admit(
        jobs=[_job(SHOP_ORDER_STATUS="ON HOLD"), _job("done", SHOP_ORDER_STATUS="COMPLETE")]
    )
    assert result.census.verified_complete.isdisjoint(facts.estimates)
    assert estimate.elapsed_minutes == 30
    assert result.book.final(estimate.job_id) == "BLOCKED"
    assert result.book.reasons(estimate.job_id)[0] == "STATUS_ON_HOLD"
