"""Synthetic assembly positions through acquisition, snapshot replay and the real scheduler."""

from datetime import date
from fractions import Fraction

import pytest

from focus.codec import canonical_bytes
from focus.simulation.position_trial import (
    TRIAL_STATIONS,
    build_position_fixture,
    run_position_trial,
)
from focus.simulation.production_workload import WorkloadProfile
from focus.validation.plan import GATE_CHECKS, REQUIRED_CHECKS


def test_position_calendar_source_and_shared_templates():
    fx = build_position_fixture(5)
    docs = {k: v["rows"] for k, v in fx.datasets.items()}
    jobs = docs["master_task_list"]
    assert len(jobs) == 80
    assert all(j["CURRENT_CONTROL_STATION"] != "744" for j in jobs)
    assert len(docs["cs_windows"]) == 5 * 5
    line_jobs = {(j["LINE_NUMBER"], j["SHOP_ORDER_IDENTIFIER"]): j for j in jobs}
    assert len(line_jobs) == len(jobs)
    # Common definitions repeat only across aircraft with matching minor model.
    baseline = {}
    for job in jobs:
        if not job["IS_REWORK"]:
            key = (job["MINOR_MODEL_IDENT"], job["SHOP_ORDER_IDENTIFIER"])
            baseline.setdefault(key, set()).add(job["LINE_NUMBER"])
    assert len(baseline) == 24
    assert any(len(lines) > 1 for lines in baseline.values())
    assert len(docs["pnet_dag"]) == 40
    for row in docs["pnet_dag"]:
        model = row["PRED_MINOR_MODEL"]
        assert row["SUC_MINOR_MODEL"] == model
        assert baseline[model, row["PREDECESSOR_SOI"]] == baseline[model, row["SUCCESSOR_SOI"]]
    repairs = docs["neo_graph_rework"]
    assert len(repairs) == len({r["CHILD_SOI"] for r in repairs}) == 20
    for row in repairs:
        child = line_jobs[row["LINE_NUMBER"], row["CHILD_SOI"]]
        parent = line_jobs[row["LINE_NUMBER"], row["PARENT_SOI"]]
        assert child["IS_REWORK"] and not parent["IS_REWORK"]
        assert child["PARENT_SOI"] == parent["SHOP_ORDER_IDENTIFIER"]
        assert child["SHOP_ORDER_STATUS"] == row["CHILD_STATUS"] == "AVAILABLE"
        assert child["CURRENT_CONTROL_STATION"] == parent["CURRENT_CONTROL_STATION"]


def test_four_working_days_floor_hold_and_price():
    trial = run_position_trial(5)
    assert canonical_bytes(trial)
    checks = trial["validation"]
    assert checks["required_skips"] == checks["violations"] == 0
    assert set(checks["coverage"]) == set(REQUIRED_CHECKS)
    assert all(checks["coverage"][key].status == "CHECKED" for key in GATE_CHECKS)
    assert checks["coverage"]["E_COMMITMENT"].status == "VACUOUS"
    assert checks["coverage"]["E_COMMITMENT"].reason
    assert trial["purpose"] == "EXECUTABLE"
    assert trial["gaps"]["CALENDAR_ENDS_BEFORE_DUE"] == 4
    assert trial["gaps"]["ATTENDANCE_FEED_EMPTY"] == 1
    windows = trial["windows"]
    assert all(len(dates) == 4 for w in windows for dates in w["workdays_by_position"])
    standard = next(w for w in windows if 1302 in w["lines"])
    # Oct 31 and Nov 1 are worked. The next Monday is closed.
    assert standard["workdays_by_position"][1] == (
        date(2026, 10, 30),
        date(2026, 10, 31),
        date(2026, 11, 1),
        date(2026, 11, 3),
    )
    assert standard["coverage_end"] == date(2026, 11, 15)
    result = trial["scheduling"]
    assert result["inventory"]["CensusJobs"] == 80
    assert result["edge_counts"] == {"SOURCE_PNET": 100, "REWORK_INJECTED": 20}
    assert result["blocked_reasons"]["STATUS_ON_HOLD"] == 1
    assert result["blocked_reasons"]["PART_NOT_RECEIVED"] == 1
    assert result["dispositions"]["BLOCKED"] == sum(result["blocked_reasons"].values()) > 2
    for st in map(str, TRIAL_STATIONS):
        counts = result["station_counts"][st]
        assert counts["baseline"] == 15 and counts["rework"] == 5
        assert counts["SCHEDULED"] > 0 and counts["assignments"] > 0
        assert result["assignment_examples"][st]["people"]
    assert result["station_counts"]["9903"]["jobs_starting_segments_after_unload"] > 0
    assert result["by_phase"]["IP_QA"] > 0 and result["by_phase"]["FINAL_QA"] > 0
    lines = {r["line"]: r for r in trial["economics"]["lines"]}
    assert {k for k, r in lines.items() if r["penalty_cents"] is None} == {1304, 1305}
    late = lines[1301]
    assert late["cs744_unload"] == date(2026, 11, 10)
    assert late["due_local"] == "2026-11-13T00:00:00-05:00"
    assert late["delay_minutes"] > 0
    assert late["penalty_cents"] == late["daily_cents"] * Fraction(late["delay_minutes"], 1440)


def test_mixed_rework_snapshot_does_not_reassign_complete_repairs():
    profile = WorkloadProfile(72, 48, position_weights=(1, 2, 2, 1), open_rework_percent=25)
    trial = run_position_trial(1, profile=profile, station_ids=(700, 9911, 9912, 9913))
    result = trial["scheduling"]
    assert result["inventory"]["CensusJobs"] == 120
    assert result["dispositions"]["VERIFIED_COMPLETE"] == 36
    assert result["aircraft_specific_repairs"] == 48
    assert result["injected_rework_edges"] == 12
    assert result["station_counts"]["9911"]["baseline"] == 24
    assert result["station_counts"]["9913"]["rework"] == 8


@pytest.mark.parametrize("ids", [(701, 1, 2, 3), (700, 1, 2, 744), (700, 1, 2, 2)])
def test_stations_cannot_alias_another_position_or_the_delivery_milestone(ids):
    with pytest.raises(ValueError, match="INVALID_POSITION_STATIONS"):
        build_position_fixture(1, station_ids=ids)
