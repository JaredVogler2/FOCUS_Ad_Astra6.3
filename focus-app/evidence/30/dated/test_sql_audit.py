"""Offline controls for the reduced synthetic SQL cycles."""

import json
from decimal import Decimal
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import content_sha256

audit = import_module("evidence.30.dated.sql_audit")
HERE = Path(__file__).resolve().parent
BASELINE = HERE / "pipeline/50/python.json"


def test_size_and_suite_are_explicit():
    for path in (HERE / "pipeline/1/python.json", HERE / "1/python.json"):
        with pytest.raises(ValueError, match="expected a dated-demo_50 SQL pipeline"):
            audit.audit(path)


def test_three_distinct_display_cycles():
    result = audit.audit(BASELINE)
    assert result["fleet"]["all_jobs"] == 3040
    assert result["fleet"]["people"] == 912
    assert result["plans"]["EXECUTABLE"]["file_named_crew"] == 571
    assert result["plans"]["FORECAST"]["file_named_crew"] == 660
    assert result["goals"] == 92 and result["units"] == 1074
    assert result["part_links"] == 496
    assert result["blocked"] == {"PART_NOT_RECEIVED": 492, "PREDECESSOR_NOT_EXECUTABLE": 249}
    (run,) = result["runs"]
    assert [s["recovered"] for s in run["samples"]] == [False, True, False]
    assert [s["rows"] for s in run["samples"]] == [50] * 3
    assert [s["display_seconds"] for s in run["samples"]] == [
        Decimal("288.216702"),
        Decimal("343.076653"),
        Decimal("307.939710"),
    ]
    assert run["on_time"]
    assert run["samples"][1]["flags"] == ["FIRST_PASS_OVER_BUDGET:EXECUTABLE"]
    for sample in run["samples"]:
        assert isinstance(sample["display_seconds"], Decimal)
        assert sample["within_target"] == (sample["display_seconds"] <= 900)
        assert "ACQUISITION_CLOCK_MISMATCH" in sample["window_flags"]


def test_compare_after_changes():
    before, after = audit.audit(BASELINE, HERE / "pipeline-repeat/50/python.json")["runs"]
    assert before["commit"] != after["commit"]
    assert not before["dirty"] and not after["dirty"]
    assert after["on_time"]
    assert [s["display_seconds"] for s in after["samples"]] == [
        Decimal("316.949240"),
        Decimal("262.424954"),
        Decimal("265.120392"),
    ]
    assert [s["recovered"] for s in after["samples"]] == [False, True, False]
    for s in after["samples"]:
        assert s["rows"] == 50 and not s["flags"]
        assert s["window_flags"] == ["ACQUISITION_CLOCK_MISMATCH"]


def test_copies_are_not_independent_trials():
    with pytest.raises(ValueError, match="same trial"):
        audit.audit(BASELINE, BASELINE)


def _changed_step(sample, name):
    # Exercise checks beyond basic step and outbox integrity on a cold sample.
    digest = content_sha256(sample["receipts"][name])
    report = sample["report"]
    next(s for s in report["steps"] if s["name"] == name)["output_sha"] = digest
    next(s for s in report["outbox"] if s["step"] == name)["output_sha"] = digest


@pytest.mark.parametrize(
    "change,message",
    [
        ("recovery", "BENCHMARK_INVALID"),
        ("display", "BENCHMARK_INVALID"),
        ("clock", "BENCHMARK_INVALID"),
        ("flags", "window flags"),
        ("skip", "BENCHMARK_INVALID"),
        ("scope", "reused scope evidence"),
        ("roster", "roster or qualification inventory"),
        ("proof", "FORECAST detached proof counts"),
        ("exposure", "forecast daily cost exposure"),
    ],
)
def test_rejection(tmp_path, change, message):
    doc = json.loads(BASELINE.read_bytes())
    cold, recovery, repeat = doc["samples"]
    if change == "recovery":
        recovery["same_key_replay"]["unchanged"] = False
    elif change == "display":
        repeat["display"]["rows"] = 49
    elif change == "clock":
        repeat["engineering"]["elapsed_seconds"] = "0.01"
    elif change == "flags":
        repeat["window"]["flags"] = repeat["report"]["window"]["flags"] = []
    elif change == "skip":
        repeat["validation"]["EXECUTABLE"]["candidate"]["required_skips"] = 1
    elif change == "scope":
        repeat["frozen"]["goals_sha"] = cold["frozen"]["goals_sha"]
    elif change == "roster":
        cold["receipts"]["acquire_admit"]["datasets"]["shift_roster"]["rows"] -= 1
        _changed_step(cold, "acquire_admit")
    elif change == "proof":
        cold["validation"]["FORECAST"]["detached"]["checks"]["V2"] -= 1
    elif change == "exposure":
        altered = cold["receipts"]["schedule_forecast"]["criticality"]
        altered["lines"][0]["weight"]["num"] += 1
        cold["report"]["criticality"]["FORECAST"] = altered
        _changed_step(cold, "schedule_forecast")
    path = tmp_path / "corrupt.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match=message):
        audit.audit(path)


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_sql_decisions_must_match_the_file_study(purpose):
    study = audit._reference()
    sample = json.loads(BASELINE.read_bytes())["samples"][0]
    sample["receipts"]["schedule_" + purpose.lower()]["decision_digest"] = "a" * 64
    with pytest.raises(ValueError, match=f"{purpose} decision digest"):
        audit._plan(sample, study, purpose)


def test_optional_trial_must_also_be_read_and_validated(tmp_path):
    doc = json.loads(BASELINE.read_bytes())
    doc["samples"][-1]["display"]["manifest_sha"] = "a" * 64
    path = tmp_path / "second.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="BENCHMARK_INVALID"):
        audit.audit(BASELINE, path)
