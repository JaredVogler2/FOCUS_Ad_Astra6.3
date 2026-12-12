"""Synthetic clock boundaries. No plan or schedule is generated."""

import importlib.util
import json
from pathlib import Path

import pytest

from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "shift_timing", ROOT / "evidence/01/check_shift_timing.py"
)
timing = importlib.util.module_from_spec(spec)
spec.loader.exec_module(timing)


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


@pytest.fixture
def trace(policy):
    return {
        "schema_version": 1,
        "policy_id": policy.policy_id,
        "pull_started_utc": "2026-12-12T04:00:00Z",
        "data_cut_utc": "2026-12-12T04:01:00+00:00",
        "sources_published_utc": "2026-12-12T04:02:00Z",
        "admitted_utc": "2026-12-12T04:05:00Z",
        "scheduled_utc": "2026-12-12T04:10:00Z",
        "validated_utc": "2026-12-12T04:11:00Z",
        "readback_utc": "2026-12-12T04:13:00Z",
        "finalized_at_utc": "2026-12-12T04:14:00Z",
        "usable_display_utc": "2026-12-12T04:15:00Z",
        "target_shift_start_utc": "2026-12-12T04:15:00Z",
        "open_aircraft": 50,
        "accounted_aircraft": 50,
        "inventory_reconciled": True,
        "independent_validation_complete": True,
        "violations": 0,
        "skipped_required_checks": 0,
    }


def test_policy_only_is_unknown(capsys):
    assert timing.main(["--policy", "rebuild-v1", "--target-minutes", "15"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "unknown"
    assert report["observed"] is None
    totals = report["configured_seconds"]
    assert totals["through_validation"] == 900
    assert totals["through_acceptance"] == 1080
    assert totals["target_margin_before_extra_waits_and_display"] == -180
    assert totals["d28_margin_before_extra_waits"] == 120


@pytest.mark.parametrize("cut_first", [True, False])
@pytest.mark.parametrize(
    "clock,meets", [("14:59.999999", True), ("15:00", True), ("15:00.000001", False)]
)
def test_engineering_clock_and_shift_start(policy, trace, cut_first, clock, meets):
    if cut_first:
        trace["data_cut_utc"], trace["pull_started_utc"] = (
            trace["pull_started_utc"],
            trace["data_cut_utc"],
        )
    trace["usable_display_utc"] = f"2026-12-12T04:{clock}Z"
    result = timing.compare(policy, 15, trace)
    measured = result["observed"]
    assert (result["status"] == "meets") is meets
    assert measured["checks"]["within_engineering_target"] is meets
    assert measured["checks"]["display_ready_by_shift_start"] is meets
    assert measured["checks"]["within_d28"]
    assert (
        sum(measured["milestone_spans_including_waits_us"].values())
        == measured["earlier_of_pull_or_cut_to_display_us"]
    )


@pytest.mark.parametrize(
    "clock,meets", [("20:59.999999", True), ("21:00", True), ("21:00.000001", False)]
)
def test_d28_uses_cut_and_commit_only(policy, trace, clock, meets):
    trace.update(
        finalized_at_utc=f"2026-12-12T04:{clock}Z",
        usable_display_utc="2026-12-12T04:22:00Z",
        target_shift_start_utc="2026-12-12T04:23:00Z",
    )
    result = timing.compare(policy, 25, trace)
    assert result["observed"]["checks"]["within_d28"] is meets
    assert (result["status"] == "meets") is meets


@pytest.mark.parametrize("key", [*timing.TIMES, *timing.COUNTS, *timing.FLAGS])
def test_incomplete_trace_cannot_pass(policy, trace, key):
    del trace[key]
    result = timing.compare(policy, 15, trace)
    assert result["status"] == "unknown"
    assert result["missing"] == [key]


@pytest.mark.parametrize(
    "changes",
    [
        {"violations": 1},
        {"skipped_required_checks": 1},
        {"inventory_reconciled": False},
        {"independent_validation_complete": False},
        {"accounted_aircraft": 49},
        {"accounted_aircraft": 0, "open_aircraft": 0},
        {"target_shift_start_utc": "2026-12-12T04:14:59Z"},
    ],
)
def test_fast_invalid_or_late_trace_does_not_meet_target(policy, trace, changes):
    result = timing.compare(policy, 15, trace | changes)
    assert result["observed"]["checks"]["within_engineering_target"]
    assert result["status"] == "missed"


@pytest.mark.parametrize(
    "changes",
    [
        {"admitted_utc": "2026-12-12T04:05:00"},
        {"admitted_utc": "2026-12-12T04:05:00-05:00"},
        {"scheduled_utc": "2026-12-12T04:10:00.1234567Z"},
        {"admitted_utc": "2026-12-12T04:00:00Z"},
        {"usable_display_utc": "2026-12-12T04:13:00Z"},
        {"pull_started_utc": "2026-12-12T04:04:00Z"},
        {"admitted_utc": "2026-12-32T04:05:00Z"},
        {"violations": False},
        {"policy_id": "other"},
        {"unknown": True},
        {"inventory_reconciled": 1},
    ],
)
def test_invalid_trace_rejected(policy, trace, changes):
    with pytest.raises(ValueError):
        timing.compare(policy, 15, trace | changes)


def test_local_trace_exit_codes(tmp_path, trace, capsys):
    path = tmp_path / "trace.json"
    argv = ["--policy", "rebuild-v1", "--target-minutes", "15", "--receipt", str(path)]
    for payload, code, status in [
        (json.dumps(trace), 0, "meets"),
        (json.dumps(trace | {"violations": 1}), 1, "missed"),
        (json.dumps(trace | {"readback_utc": None}), 1, "unknown"),
        ('{"wrong":1,"wrong":2}', 2, "invalid"),
        ("null", 2, "invalid"),
    ]:
        path.write_text(payload)
        assert timing.main(argv) == code
        assert json.loads(capsys.readouterr().out)["status"] == status
