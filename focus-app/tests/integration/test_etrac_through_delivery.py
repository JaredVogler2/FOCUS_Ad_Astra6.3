"""A late eTRAC release must move a whole aircraft's chain through delivery."""

from datetime import datetime, timedelta
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.timebase import to_minute
from focus.validation.plan import validate
from tests.integration.validator_cases import _move
from tests.unit.test_decoder import _admit, _small_source
from tests.unit.test_template import relation

SITE = ZoneInfo("America/New_York")
# CS744 unload on October 26 leaves all of October 27 and 28 as grace days.
DUE = datetime(2026, 10, 29, tzinfo=SITE)
ECD = "2026-10-29"


def _source(ecd, event=None):
    # One model-10 template serves both lines. Only 1302/A has a shortage.
    names = {f"FX-{line}-J0{i}": soi for line in (1301, 1302) for i, soi in enumerate("ABC", 1)}
    fixture, rows = _small_source(names)
    for dataset, field in (
        ("master_task_list", "SHOP_ORDER_IDENTIFIER"),
        ("flow_budget", "JOB_NUMBER"),
        ("buyoff_plan", "SHOP_ORDER_IDENTIFIER"),
        ("soi_cert_requirements", "SOI_ID"),
    ):
        for row in rows[dataset]:
            row[field] = names[row[field]]
    for row in rows["flow_budget"]:
        row.update(TOTAL_MECHANICS=1, TOTAL_LABOR_MINUTES=20, CRITICAL_FLOW_MINUTES=20)
    for pred, succ in (("A", "B"), ("B", "C")):
        rows["pnet_dag"].append(
            dict(
                relation(pred, succ, pm="10", sm="10"),
                ORIGINAL_PRED_JOBNUMBER=None,
                ORIGINAL_SUC_JOBNUMBER=None,
                LOAD_TIMESTAMP="2026-10-26T05:35:00",
            )
        )
    rows["etracs_active"].append(
        {
            "RECORD_ID": 501302,
            "LINE_NUMBER": 1302,
            "MINOR_MODEL_IDENT": "10",
            "USED_ON": "A",
            "ITEM_NUMBER": "TEST-KIT",
            "ETRAC_ECD": ecd,
            "ETRAC_CREATED_DT": None,
            "REASON_CODE": None,
            "TEAM": "PROD-A",
            "LOAD_TIMESTAMP": "2026-10-26T05:35:00",
        }
    )
    if event:
        rows["part_events"].append(
            {
                "RECORD_ID": 501302,
                "EVENT": event,
                "EFFECTIVE_AT_UTC": "2026-10-29T04:10:05Z"
                if event == "ETA"
                else "2026-10-26T09:30:00Z",
                "OBSERVED_AT_UTC": "2026-10-26T09:35:00Z",
                "EVIDENCE_REF": "observed",
                "PART_EVENT_KEY": "FOCUS-A",
                "SOURCE_REVISION": "1",
                "IS_VOIDED": False,
            }
        )
    return fixture


def _cut(root, ecd, event=None):
    return _admit(root, _source(ecd, event)).snapshot


def _plan(snapshot, purpose):
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    run, plan, check = solve(ctx, max_moves=0, solver_enabled=False)
    assert check.valid and not check.violations and not check.required_skips, check
    assert check.check_counts["V9"] and not run.validator_rejections
    assert len(plan.dispositions) == len(ctx.jobs) == 6
    work = {(a.phase.job.line, a.phase.job.native_id): a for a in plan.assignments}
    assert len(work) == len(plan.assignments)
    assert all(
        len(a.crew) == 1 and not a.crew[0].person.namespace.startswith("virtual:")
        for a in work.values()
    )
    assert work[1301, "C"].end < DUE and run.best.costs[1301].penalty_cents == 0
    assert all("PART_CONDITIONAL" not in work[1301, soi].conditional_reasons for soi in "ABC")
    return run.best, plan, work


@pytest.mark.parametrize(
    ("event", "floor", "label", "late_minutes"),
    [
        (None, datetime(2026, 10, 30, tzinfo=SITE), "DATE_ONLY_ECD_FLOOR", 1500),
        ("ETA", datetime(2026, 10, 29, 0, 11, tzinfo=SITE), "TIMED_ETA", 71),
    ],
)
def test_forecast_prices_late_chain_to_the_minute_and_preserves_line_scope(
    tmp_path, event, floor, label, late_minutes
):
    snapshot = _cut(tmp_path, ECD, event)
    best, plan, work = _plan(snapshot, "FORECAST")
    assert len(work) == 6 and all(d["release_minute"] is not None for d in plan.dispositions)
    a, b, c = (work[1302, soi] for soi in "ABC")
    assert a.start == floor and a.end == b.start and b.end == c.start
    assert all(label in task.conditional_reasons for task in (a, b, c))
    assert all("PREDECESSOR_CONDITIONAL" in task.conditional_reasons for task in (b, c))
    assert best.completions[1302].finish_minute == to_minute(c.end)
    cost = best.costs[1302]
    assert cost.due_minute == to_minute(DUE) and cost.delay_minutes == late_minutes
    assert cost.status == "CONDITIONAL" and cost.daily_rate_cents == 7_947_004  # UA, model 10
    assert cost.penalty_cents == Fraction(7_947_004 * late_minutes, 1440)

    # Re-seal one-minute violations so the independent checks must inspect the actual timing.
    for task, check, code in ((a, "V9", "BEFORE_PART_FLOOR"), (b, "V2", "PRECEDENCE_VIOLATION")):
        early = _move(plan, task, task.start - timedelta(minutes=1))
        result = validate(snapshot, snapshot.policy, early, purpose="FORECAST", kind="FINAL")
        assert not result.valid and not result.required_skips
        assert (check, code) in {(v.check, v.code) for v in result.violations}


@pytest.mark.parametrize(
    ("purpose", "ecd", "block", "downstream"),
    [
        ("EXECUTABLE", ECD, "PART_NOT_RECEIVED", "PREDECESSOR_NOT_EXECUTABLE"),
        ("FORECAST", None, "PART_RELEASE_UNKNOWN", "PREDECESSOR_NOT_SCHEDULABLE"),
    ],
)
def test_unresolved_shortage_keeps_chain_visible_and_cost_unknown(
    tmp_path, purpose, ecd, block, downstream
):
    snapshot = _cut(tmp_path, ecd)
    best, plan, work = _plan(snapshot, purpose)
    assert set(work) == {(1301, soi) for soi in "ABC"}
    by_job = {d["job"]: d for d in plan.dispositions}
    for soi in "ABC":
        held = by_job[snapshot.census.job_index[1302, soi]]
        assert held["disposition"] == "BLOCKED" and held["release_minute"] is None
        assert held["reason"].startswith(block if soi == "A" else downstream)
    assert best.completions[1302].finish_minute is None
    assert best.costs[1302].penalty_cents is None


def test_physical_receipt_releases_chain_before_old_estimated_date(tmp_path):
    best, plan, work = _plan(_cut(tmp_path, ECD, "RECEIVED"), "EXECUTABLE")
    assert len(work) == 6 and all(d["disposition"] == "SCHEDULED" for d in plan.dispositions)
    assert work[1302, "C"].end < DUE and best.costs[1302].penalty_cents == 0
