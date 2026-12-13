"""The duration rehearsal uses the raw manufacturing_demo files at the pre-shift cut."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from focus.data.datasets import FixtureDatasetReader
from focus.data.registry import REGISTRY
from tools.generate_census_fixture import CUT, DEFAULT_DIR

PRE_SHIFT = datetime(2026, 10, 26, 9, 40, tzinfo=UTC)


def _rows(name, cutoff=PRE_SHIFT):
    result = FixtureDatasetReader().capture(REGISTRY[name], DEFAULT_DIR, cutoff)
    assert not result.errors and result.status in ("ROWS", "CERTIFIED_EMPTY")
    return result.rows


def test_flow_standards_have_exactly_one_row_per_open_order():
    orders = {(r["LINE_NUMBER"], r["SHOP_ORDER_IDENTIFIER"]): r for r in _rows("master_task_list")}
    rows = _rows("flow_budget")
    flow = {(r["LINE_NUMBER"], r["JOB_NUMBER"]): r for r in rows}
    assert len(orders) == 19 and len(rows) == len(flow) == 18
    assert flow.keys() == {k for k, r in orders.items() if r["SHOP_ORDER_STATUS"] != "COMPLETE"}
    assert {k for k, r in flow.items() if r["TOTAL_MECHANICS"] == 0} == {(1306, "DEMO-1306-TST6B")}
    for r in rows:
        assert r["DURATION_SOURCE"] == "SYNTHETIC_DEMO"
        assert r["CRITICAL_FLOW_MINUTES"] > 0 and r["TOTAL_MECHANICS"] >= 0
        labor = r["CRITICAL_FLOW_MINUTES"] * r["TOTAL_MECHANICS"]
        assert r["TOTAL_LABOR_MINUTES"] == (labor or None)
    root = flow[(1305, "DEMO-1305-ROOT5")]
    assert (root["TOTAL_MECHANICS"], root["PRIMARY_MECHANIC_COUNT"], root["ASSIST_COUNT"]) == (3, 2, 1)
    assert root["TOTAL_LABOR_MINUTES"] == 270
    assert not _rows("actual_labor") and not _rows("labor_shift")


def test_progress_and_completion_known_at_pre_shift_cut():
    rows = {r["SHOP_ORDER_IDENTIFIER"]: r for r in _rows("master_task_list")}
    assert rows["DEMO-1301-DONE1"]["ACT_COMP"] == "2026-10-26T05:35:00"
    assert rows["DEMO-1304-ROOT4"]["ACT_START"] == "2026-10-26T05:00:00"
    (progress,) = _rows("work_progress")
    assert progress["SOI"] == "DEMO-1304-ROOT4"
    assert (progress["PERFORMED_ELAPSED_MINUTES"], progress["REMAINING_ELAPSED_MINUTES"]) == (40, 60)
    assert not _rows("work_progress", PRE_SHIFT - timedelta(microseconds=1))
    assert _rows("work_progress", datetime.fromisoformat(CUT)) == (progress,)


def test_exact_cohorts_are_distinct_from_union_diagnostic():
    history = _rows("duration_episodes")
    keys = {row["EPISODE_KEY"] for row in history}
    assert len(history) == len(keys) == 90 and "UNION-DEMO" not in keys
    for kind in ("NC", "PU", "CI"):
        rows = [r for r in history if r["REWORK_CLASS"] == kind]
        assert sorted(Decimal(r["ELAPSED_MINUTES"]) for r in rows) == list(range(30, 60))
        for row in rows:
            assert (row["TEAM"], row["MODEL"], row["CREW"]) == ("PROD-B", "9", 2)
            assert row["STATUS"] == "verified_complete"
            assert row["COMPLETED_AT_UTC"] < row["OBSERVED_AT_UTC"]
            elapsed = Decimal(row["ELAPSED_MINUTES"])
            assert Decimal(row["PERSON_EFFORT_MINUTES"]) == 2 * elapsed
            assert Decimal(row["CYCLE_MINUTES"]) == elapsed + 10

    clocks = _rows("clock_observations")
    assert len(clocks) == 5 and all(r["EPISODE_KEY"] == "UNION-DEMO" for r in clocks)
    assert all(r["LINE_NUMBER"] == 1303 and r["END_UTC"] <= r["OBSERVED_AT_UTC"] for r in clocks)
    assert {r["SOURCE_EVENT_KEY"] for r in clocks if r["IS_VOIDED"]} == {"CLK-5"}
    assert _rows("clock_observations", datetime.fromisoformat(CUT)) == clocks
    assert _rows("duration_episodes", datetime.fromisoformat(CUT)) == history
