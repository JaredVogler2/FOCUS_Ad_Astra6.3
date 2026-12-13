"""Freshness, as-of staging and ordered acquisition rejections (A05, A06, A204)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from focus.data.datasets import REGISTRY, CaptureResult, planning_datasets
from focus.data.freshness import (
    capture_skew_minutes,
    dataset_freshness,
    freshness_gaps,
    row_clock,
    run_rejection,
    skew_gap,
    source_zone,
    stage_entries,
    stage_rejection,
)
from focus.data.sourcetime import TimezonePolicy
from focus.policy import load_policy

CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]
SITE = "America/New_York"


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


@pytest.fixture(scope="module")
def legacy_policy(policy):
    key = "workforce.assignment_attendance_feeds"
    return replace(
        policy,
        values={
            **policy.values,
            key: replace(policy.raw(key), value="PERSON_TEAM_MAP_AND_ATTENDANCE_SHIFT"),
        },
    )


@pytest.fixture
def tz():
    return TimezonePolicy.from_settings(None, SITE, SITE)


def _capture(name, *rows, at=CUT, receipt=None):
    return CaptureResult(
        name,
        "ROWS" if rows else "CERTIFIED_EMPTY",
        rows=rows,
        captured_at_utc=at,
        receipt=receipt or {},
    )


def test_freshness_and_skew(policy, tz):
    progress = _capture(
        "work_progress", {"AS_OF_UTC": CUT}, receipt={"covered_through_utc": "2026-10-25T14:00:00Z"}
    )
    active = _capture(
        "etracs_active",
        {"LOAD_TIMESTAMP": "2026-10-25T05:45:00"},
        {"LOAD_TIMESTAMP": "2026-10-24T10:00:00"},
        {"LOAD_TIMESTAMP": "bad"},
        at=CUT + timedelta(minutes=31),
    )
    failed = CaptureResult("inspection_holds", "FAILED", captured_at_utc=CUT - timedelta(days=7))
    captures = {c.dataset: c for c in (progress, active, failed)}
    old = dataset_freshness(REGISTRY["work_progress"], progress, CUT, policy, tz)
    assert old.hours == Decimal("20.00") and old.gap.code == "SOURCE_STALE"
    assert old.gap.effect == "BLOCKS_EXECUTABLE" and old.gap.scope == "DATASET"
    assert old.gap.dataset == "work_progress" and "20.00" in old.gap.detail
    ok = dataset_freshness(REGISTRY["etracs_active"], active, CUT, policy, tz)
    assert ok.max_clock_utc == datetime(2026, 10, 25, 9, 45, tzinfo=UTC)
    assert ok.hours == Decimal("24.25") and ok.gap is None
    assert freshness_gaps(captures, CUT, policy, tz) == [old.gap]
    assert capture_skew_minutes(captures) == Decimal("31.00")
    (gap,) = skew_gap(captures, policy)
    assert (gap.code, gap.scope, gap.effect) == ("CAPTURE_SKEW", "RUN", "BLOCKS_EXECUTABLE")
    assert "31.00" in gap.detail


def test_age_and_skew_compare_exactly_before_half_even_display_rounding(tz, policy):
    def age(extra):
        c = _capture(
            "work_progress", {}, receipt={"covered_through_utc": CUT - timedelta(hours=18) - extra}
        )
        return dataset_freshness(REGISTRY[c.dataset], c, CUT, policy, tz)

    with localcontext() as context:
        context.prec = 2
        assert age(timedelta()).gap is None
        beyond = age(timedelta.resolution)
        assert str(beyond.hours) == "18.00" and beyond.gap.code == "SOURCE_STALE"
        assert str(age(timedelta(seconds=18)).hours) == "18.00"
        assert str(age(timedelta(seconds=54)).hours) == "18.02"
        boundary = {"a": _capture("a"), "b": _capture("b", at=CUT + timedelta(minutes=30))}
        assert not skew_gap(boundary, policy)
        boundary["b"] = replace(
            boundary["b"], captured_at_utc=CUT + timedelta(minutes=30) + timedelta.resolution
        )
        assert str(capture_skew_minutes(boundary)) == "30.00"
        assert skew_gap(boundary, policy)[0].code == "CAPTURE_SKEW"
        assert str(capture_skew_minutes({})) == "0.00"


def test_empty_unlimited_and_unreadable_clocks(policy, tz):
    no_clock = _capture("work_progress", {"AS_OF_UTC": CUT}, receipt={"captured_at_utc": CUT})
    no_limit = _capture("cert_eligibility_matrix", {"LOAD_TIMESTAMP": "2009-01-01T00:00:00Z"})
    captures = {
        c.dataset: c
        for c in (
            no_clock,
            no_limit,
            _capture("econ_term", {}),
            _capture("master_task_list"),
            _capture("mechanic_certs", {"SNAPSHOT_TS": None}),
        )
    }
    assert [(g.dataset, g.code) for g in freshness_gaps(captures, CUT, policy, tz)] == [
        ("work_progress", "SOURCE_CLOCK_UNKNOWN"),
        ("mechanic_certs", "SOURCE_CLOCK_UNKNOWN"),
    ]
    assert row_clock(REGISTRY[no_clock.dataset], no_clock, tz) is None


def test_missing_zone_is_not_an_assumed_utc_source(policy):
    zone = TimezonePolicy.from_settings(None, SITE)
    wall = {"LOAD_TIMESTAMP": "2026-10-26T06:00:00"}
    captures = {name: _capture(name, wall) for name in ("master_task_list", "flow_budget")}
    gaps = freshness_gaps(captures, CUT, policy, zone)
    assert {(g.dataset, g.effect) for g in gaps if g.code == "SOURCE_TIMEZONE_POLICY_MISSING"} == {
        ("master_task_list", "BLOCKS_ALL_PLANS"),
        ("flow_budget", "BLOCKS_EXECUTABLE"),
    }
    assert sum(g.code == "SOURCE_CLOCK_UNKNOWN" for g in gaps) == 2
    master = replace(captures["master_task_list"], receipt={"source_timezone": SITE})
    assert source_zone(master, zone) == SITE
    assert row_clock(REGISTRY[master.dataset], master, zone) == CUT
    override = TimezonePolicy.from_settings({"*": "UTC"}, SITE)
    assert source_zone(master, override) == "UTC"
    assert row_clock(REGISTRY[master.dataset], master, override) == CUT - timedelta(hours=4)
    assert not freshness_gaps({master.dataset: master}, CUT, policy, zone)


@pytest.mark.parametrize(
    "kind, local_zone", [("CLASS", "America/Chicago"), ("CLASS", None), ("LEAVE", None)]
)
def test_exception_local_times_do_not_require_dataset_zone(policy, kind, local_zone):
    tz = TimezonePolicy.from_settings(None, SITE)
    row = {
        "KIND": kind,
        "START_LOCAL": "2026-10-26T08:00:00",
        "END_LOCAL": "2026-10-26T09:00:00",
        "LOCAL_TIME_ZONE": local_zone,
        "OBSERVED_AT_UTC": CUT,
    }
    cap = _capture("availability_exceptions", row, receipt={"covered_through_utc": CUT})
    assert not freshness_gaps({cap.dataset: cap}, CUT, policy, tz)
    # The feed still requires its own producer watermark, regardless of local duty times.
    (gap,) = freshness_gaps({cap.dataset: replace(cap, receipt={})}, CUT, policy, tz)
    assert gap.code == "SOURCE_CLOCK_UNKNOWN" and gap.dataset == cap.dataset


def test_freshness_recheck_does_not_duplicate_conversion_counts(policy, tz):
    cap = _capture("master_task_list", {"LOAD_TIMESTAMP": "2026-03-08T02:30:00"})
    cut = datetime(2026, 3, 8, 7, tzinfo=UTC)
    assert dataset_freshness(REGISTRY[cap.dataset], cap, cut, policy, tz).max_clock_utc == cut
    assert not freshness_gaps({cap.dataset: cap}, cut, policy, tz)
    assert tz.counter.snapshot()[cap.dataset]["SHIFT_FORWARD"] == 1


@pytest.fixture
def captures():
    result = {s.name: _capture(s.name) for s in planning_datasets()}
    result["master_task_list"] = _capture(
        "master_task_list", {"LINE_NUMBER": 1301, "SHOP_ORDER_IDENTIFIER": "A"}
    )
    result["cs_windows"] = _capture(
        "cs_windows", {"LINE_NUMBER": 1301, "CONTROL_STATION": 744, "LOAD_ID": 17}
    )
    return result


@pytest.fixture
def stage():
    return {
        "extraction_instant_utc": "2026-10-26T10:00:00Z",
        "loader_version": "fixture",
        "datasets": [
            {
                "dataset": "cs_windows",
                "status": "PUBLISHED",
                "rows": 1,
                "active_loads": {"1301": 17},
                "extraction_instant_utc": "2026-10-26T06:00:00-04:00",
            }
        ],
    }


def test_staged_cutoff_and_malformed_receipts(policy, stage):
    assert stage_rejection(CUT, policy, None, "LIVE").code == "STAGE_RECEIPT_MISSING"
    assert stage_rejection(CUT, policy, None, "fixture") is None
    assert stage_rejection(CUT, policy, stage, "live") is None
    assert stage_entries(stage)["cs_windows"] == stage["datasets"][0]
    assert stage_entries(None) == {}
    assert stage_rejection(CUT + timedelta.resolution, policy, stage, "live").code == "CUTOFF_MISMATCH"
    malformed = dict(stage, datasets=stage["datasets"] * 2)
    assert stage_rejection(CUT, policy, malformed, "live").code == "STAGE_RECEIPT_MISSING"
    malformed = dict(stage, extraction_instant_utc="2026-10-26T10:00:00")
    assert stage_rejection(CUT, policy, malformed, "live").code == "STAGE_RECEIPT_MISSING"
    stage["datasets"][0]["extraction_instant_utc"] = "2026-10-26T06:00:01-04:00"
    assert stage_rejection(CUT, policy, stage, "live").code == "CUTOFF_MISMATCH"


def test_generation_requires_every_active_row_to_match_only_when_staged(captures, policy, tz, stage):
    assert run_rejection(captures, CUT, policy, tz, stage) is None
    row = captures["cs_windows"].rows[0]
    captures["cs_windows"] = _capture("cs_windows", row, dict(row, LOAD_ID=18))
    assert run_rejection(captures, CUT, policy, tz) is None
    assert run_rejection(captures, CUT, policy, tz, stage).code == "CS_GENERATION_MISMATCH"
    captures["cs_windows"] = _capture("cs_windows", dict(row, LOAD_ID="17"))
    bad = run_rejection(captures, CUT, policy, tz, stage)
    assert (bad.code, bad.detail) == ("SOURCE_VALUE_INVALID", "cs_windows: 0: LOAD_ID")


def test_rejection_priority_and_no_optional_rejection(captures, policy, tz):
    def check():
        return run_rejection(captures, CUT, policy, tz)

    captures["econ_term"] = _capture("econ_term", {"DailyRate": "12,5"})
    captures["part_events"] = CaptureResult("part_events", "FAILED", error_code="RECEIPT_MISSING")
    assert check() is None
    captures["cs_windows"] = CaptureResult(
        "cs_windows", "FAILED", error_code="SOURCE_VALUE_INVALID", error_detail="LOAD_ID"
    )
    assert check().code == "SOURCE_VALUE_INVALID"
    captures["part_events"] = replace(captures["part_events"], error_code="DATASET_HASH_MISMATCH")
    assert check().code == "DATASET_HASH_MISMATCH"
    captures["master_task_list"] = CaptureResult("master_task_list", "NOT_PROBED")
    assert check().code == "CENSUS_UNAVAILABLE"
    captures["buyoff_plan"] = CaptureResult("buyoff_plan", "EMPTY_UNCERTIFIED")
    assert check().code == "MANDATORY_DATASET_EMPTY"
    captures["flow_budget"] = CaptureResult(
        "flow_budget", "FAILED", error_code="SOURCE_QUERY_FAILED", error_detail="TIMEOUT"
    )
    assert check().code == "MANDATORY_DATASET_FAILED"
    assert check().detail == "flow_budget: SOURCE_QUERY_FAILED: TIMEOUT"
    captures["econ_term"] = CaptureResult("econ_term", "FAILED", error_code="CAPTURE_RESUME_MISMATCH")
    assert check().code == "CAPTURE_RESUME_MISMATCH"
    assert run_rejection(captures, CUT, policy, tz, mode="live").code == "STAGE_RECEIPT_MISSING"
    captures["cs_windows"] = CaptureResult(
        "cs_windows", "FAILED", error_code="SOURCE_TIMEZONE_POLICY_INVALID"
    )
    assert (
        run_rejection(captures, CUT, policy, tz, mode="live").code == "SOURCE_TIMEZONE_POLICY_INVALID"
    )


def test_registered_datasets_and_required_status_checked_before_completion(captures, policy, tz):
    captures["flow_budget"] = CaptureResult("flow_budget", "NOT_PROBED")
    assert run_rejection(captures, CUT, policy, tz).code == "MANDATORY_DATASET_NOT_CAPTURED"
    del captures["cs_windows"]
    assert run_rejection(captures, CUT, policy, tz).code == "DATASET_READBACK_MISSING"


def test_live_calendar_generation_cannot_silently_mix_loads(captures, policy, tz, stage):
    captures["cday_op_plan"] = _capture(
        "cday_op_plan", {"LINE_NUMBER": 1301, "CALENDAR_DATE": "2026-10-26", "LOAD_ID": 17}
    )
    assert run_rejection(captures, CUT, policy, tz, stage, "live").code == "CS_GENERATION_MISMATCH"
    stage["datasets"].append(
        {"dataset": "cday_op_plan", "active_loads": {"1301": 17}, "extraction_instant_utc": CUT}
    )
    assert run_rejection(captures, CUT, policy, tz, stage, "live") is None
    stage["datasets"][1]["active_loads"]["1301"] = 18
    assert run_rejection(captures, CUT, policy, tz, stage, "live").code == "CS_GENERATION_MISMATCH"


def test_dst_and_per_feed_receipt_overrides_are_independent(policy):
    tz = TimezonePolicy.from_settings(None, SITE, "UTC")
    eastern = _capture(
        "master_task_list", {"LOAD_TIMESTAMP": "2026-10-26T06:00:00"}, receipt={"source_timezone": SITE}
    )
    west = _capture(
        "flow_budget",
        {"LOAD_TIMESTAMP": "2026-10-26T03:00:00"},
        receipt={"source_timezone": "America/Los_Angeles"},
    )
    for capture in (eastern, west):
        assert dataset_freshness(REGISTRY[capture.dataset], capture, CUT, policy, tz).hours == Decimal(
            "0.00"
        )
    assert tz.fixture_zone.key == "UTC"


@pytest.mark.parametrize(
    "stamp, zone, codes",
    [
        ("2026-10-25T03:00:00Z", None, {"SOURCE_STALE"}),
        (None, None, {"SOURCE_CLOCK_UNKNOWN"}),
        ("2026-10-26T06:00:00", None, {"SOURCE_CLOCK_UNKNOWN", "SOURCE_TIMEZONE_POLICY_MISSING"}),
        ("2026-10-26T06:00:00", SITE, set()),
    ],
)
def test_attendance_clock_is_advisory_only_with_roster_planning(
    policy, legacy_policy, stamp, zone, codes
):
    tz = TimezonePolicy.from_settings(None, SITE, zone)
    row = {"LOAD_TIMESTAMP": stamp, "PRESENT": False}
    attendance = _capture("attendance_shift", row)
    assignment = _capture("person_team_map", row)
    captures = {c.dataset: c for c in (attendance, assignment)}
    current = freshness_gaps(captures, CUT, policy, tz)
    previous = freshness_gaps(captures, CUT, legacy_policy, tz)
    assert {g.code for g in current if g.dataset == attendance.dataset} == codes
    assert all(g.effect == "INFO" for g in current if g.dataset == attendance.dataset)
    assert all(g.effect == "BLOCKS_EXECUTABLE" for g in previous)
    assert [
        replace(g, effect="BLOCKS_EXECUTABLE") if g.dataset == attendance.dataset else g
        for g in current
    ] == previous
    # Freshness changes severity only. A supplied known absence must survive.
    assert attendance.rows[0]["PRESENT"] is False
    if "SOURCE_STALE" in codes:
        fresh = dataset_freshness(REGISTRY[attendance.dataset], attendance, CUT, policy, tz)
        assert fresh.hours == Decimal("31.00") and fresh.gap.effect == "INFO"


def test_optional_attendance_capture_failures_keep_integrity_guards(captures, policy, tz):
    name = "attendance_shift"
    for status in ("FAILED", "EMPTY_UNCERTIFIED", "NOT_PROBED", "CERTIFIED_EMPTY"):
        captures[name] = CaptureResult(name, status)
        assert run_rejection(captures, CUT, policy, tz) is None
    captures[name] = CaptureResult(name, "FAILED", error_code="DATASET_HASH_MISMATCH")
    assert run_rejection(captures, CUT, policy, tz).code == "DATASET_HASH_MISMATCH"
    del captures[name]
    assert run_rejection(captures, CUT, policy, tz).code == "DATASET_READBACK_MISSING"


@pytest.mark.parametrize("offset", [-35, 35])
def test_only_attendance_capture_skew_is_advisory(policy, legacy_policy, offset):
    captures = {
        "master_task_list": _capture("master_task_list", at=CUT),
        "person_team_map": _capture("person_team_map", at=CUT),
        "attendance_shift": _capture("attendance_shift", at=CUT + timedelta(minutes=offset)),
    }
    (gap,) = skew_gap(captures, policy)
    assert (gap.code, gap.scope, gap.effect) == ("CAPTURE_SKEW", "RUN", "INFO")
    assert "35.00" in gap.detail and "attendance_shift" in gap.detail
    assert capture_skew_minutes(captures) == Decimal("35.00")
    (previous,) = skew_gap(captures, legacy_policy)
    assert previous.effect == "BLOCKS_EXECUTABLE"
    captures["person_team_map"] = _capture("person_team_map", at=CUT + timedelta(minutes=31))
    assert skew_gap(captures, policy) == skew_gap(captures, legacy_policy)
    assert skew_gap(captures, policy)[0].effect == "BLOCKS_EXECUTABLE"
