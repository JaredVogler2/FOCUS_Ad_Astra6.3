"""Receipt-only controls. Run from focus-app with pytest evidence/30/dated/test_audit.py."""

import json
from datetime import date
from fractions import Fraction
from importlib import import_module
from pathlib import Path

import pytest

audit = import_module("evidence.30.dated.audit")
HERE = Path(__file__).resolve().parent
CONTROL = HERE / "1/python.json"
INCOMPLETE = HERE.parent / "staggered/50/native.json"


def test_control_dated_coverage_and_worker_accounting():
    result = audit.audit(CONTROL, aircraft=1, expect_engine="python")
    assert result["jobs"] == 4688
    assert result["executable"] == {"SCHEDULED": 442, "BLOCKED": 4246}
    assert result["forecast"] == {"CONDITIONAL": 4688}
    assert result["forecast_named_crew"] == 99
    assert result["late_aircraft"] == result["estimated_rates"] == 1
    assert result["late_minutes"] == 7355
    assert result["penalty_cents"] == Fraction(70874150, 11) * 7355 / 1440
    assert result["timing"] == {
        "fixture_ms": 661,
        "input_ms": 50856,
        "through_executable_ms": 54260,
        "forecast_ms": 13732,
        "through_both_ms": 67992,
        "other_ms": 175,
        "worker_ms": 68828,
    }


def test_scale_and_engine_must_be_explicit():
    for path in (CONTROL, INCOMPLETE):
        with pytest.raises(ValueError, match="wrong dated fleet size or suite"):
            audit.audit(path)
    with pytest.raises(ValueError, match="unexpected scheduling engine"):
        audit.audit(CONTROL, aircraft=1, expect_engine="native")


def test_legacy_forecast_known_cost_subset_only():
    # Negative control for full coverage. Only 45 aircraft had a forecast finish.
    doc = json.loads(INCOMPLETE.read_bytes())
    stations = {r["line"]: r["stations"] for r in doc["release_window"]["lines"]}
    prices = audit._prices(doc["seed"], stations)
    assert sum(v[3] for v in prices.values()) == 10
    amounts = [
        audit._delivery(r, stations[r["line"]], prices, True, 0)
        for r in doc["purposes"]["FORECAST"]["deliveries"]
        if r["state"] == "CONDITIONAL"
    ]
    assert len(amounts) == 45
    assert sum(delay > 0 for delay, _ in amounts) == 29
    assert sum(delay for delay, _ in amounts) == 226750
    assert sum(cost for _, cost in amounts) == Fraction(3417645705041, 3168)


def test_local_calendar_days_across_daylight_saving_change():
    start = audit._midnight(date(2026, 11, 1))
    assert start == 29891760
    assert audit._midnight(date(2026, 11, 2)) - start == 25 * 60


def reject(tmp_path, doc, message):
    path = tmp_path / "altered.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match=message):
        audit.audit(path, aircraft=1)


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("operator", "Unknown", "rate mismatch"),
        ("minor_model", 9, "rate mismatch"),
        ("model_estimate", False, "rate mismatch"),
        ("daily_rate_cents", {"num": 70874151, "den": 11}, "rate mismatch"),
        ("cs744_unload", "2026-11-17", "CS744 unload"),
        ("due_minute", 29917741, "due minute"),
        ("finish_minute", 1, "finish before cut or load"),
        ("delay_minutes", 7354, "late minutes"),
        ("penalty_cents", {"num": 52127937326, "den": 1584}, "penalty on line"),
        ("penalty_cents", {"num": 52127937325, "den": 0}, "invalid denominator"),
    ],
)
def test_independent_delivery_recomputation(tmp_path, field, value, message):
    doc = json.loads(CONTROL.read_bytes())
    doc["purposes"]["FORECAST"]["deliveries"][0][field] = value
    reject(tmp_path, doc, message)


@pytest.mark.parametrize(
    "alter,message",
    [
        (lambda d, e, f: f.update(required_skips=1), "BENCHMARK_INVALID"),
        (lambda d, e, f: e.update(violations=1), "BENCHMARK_INVALID"),
        (lambda d, e, f: d["release_window"].update(visible_jobs=4687), "BENCHMARK_INVALID"),
        (
            lambda d, e, f: f.update(disposition_counts={"CONDITIONAL": 4687, "BLOCKED": 1}),
            "BENCHMARK_INVALID",
        ),
        (lambda d, e, f: d["readiness_gaps"].update(PART_RELEASE_UNKNOWN=1), "source admission"),
        (lambda d, e, f: d["admission"].update(AdmittedJobs=4687), "source admission"),
        (lambda d, e, f: f.update(validation_id=e["validation_id"]), "duplicate purpose identity"),
        (lambda d, e, f: e["objective"].update(unplanned_open_jobs=1), "blocked jobs"),
        (lambda d, e, f: e["deliveries"][0].update(delay_minutes=0), "unsupported executable finish"),
        (lambda d, e, f: e["completion_states"].update(KNOWN=1), "completion counts"),
        (lambda d, e, f: f["objective"].update(finish_conditional=0), "objective finish counts"),
        (lambda d, e, f: f["phases_assigned"].update(WORK=1), "phase or duty counts"),
        (lambda d, e, f: f.update(assignments=1), "assignment counts"),
        (lambda d, e, f: f.update(named_crew=103), "crew counts"),
        (lambda d, e, f: d.update(peak_rss_kib=1), "peak memory"),
        (lambda d, e, f: d.update(acquire_ms=1), "input timing"),
        (lambda d, e, f: f["stages_ms"].update(schedule=1), "planning timing"),
        (lambda d, e, f: d.update(elapsed_ms=68828 - 176), "worker timing"),
    ],
)
def test_receipt_reconciliation(tmp_path, alter, message):
    doc = json.loads(CONTROL.read_bytes())
    alter(doc, doc["purposes"]["EXECUTABLE"], doc["purposes"]["FORECAST"])
    reject(tmp_path, doc, message)


@pytest.mark.parametrize(
    "purpose,check,items,message",
    [
        ("FORECAST", "E_INVENTORY", 4687, "inventory validation counts"),
        ("FORECAST", "E_CS", 3, "station validation counts"),
        ("EXECUTABLE", "E_CS", 5, "station validation counts"),
        ("FORECAST", "V8", 2526, "pool validation counts"),
    ],
)
def test_coverage_counts_must_agree_with_the_cut(tmp_path, purpose, check, items, message):
    doc = json.loads(CONTROL.read_bytes())
    plan = doc["purposes"][purpose]
    plan["checks"][check] = plan["coverage"][check]["items"] = items
    reject(tmp_path, doc, message)


def test_all_released_jobs_priced_against_full_native_archive():
    result = audit.audit(HERE / "50/native.json", expect_engine="native")
    assert result["forecast"] == {"CONDITIONAL": 214697}
    assert result["executable"] == {"SCHEDULED": 70143, "BLOCKED": 144554}
    assert result["blocked_by"] == {
        "PART_NOT_RECEIVED": 35427,
        "PREDECESSOR_NOT_EXECUTABLE": 109127,
    }
    assert result["forecast_named_crew"] == 2852 and not result["forecast_virtual_crew"]
    assert result["late_aircraft"] == 33 and result["late_minutes"] == 264590
    assert result["estimated_rates"] == 10
    assert result["penalty_cents"] == Fraction(3970534455469, 3168)
    assert result["timing"] == {
        "fixture_ms": 19814,
        "input_ms": 1881247,
        "through_executable_ms": 2752662,
        "forecast_ms": 2404488,
        "through_both_ms": 5157150,
        "other_ms": 22597,
        "worker_ms": 5199561,
    }
