"""Dry-run against archived SQL evidence. Altered copies exercise rejection only."""

from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import content_sha256, strict_loads

study = import_module("evidence.30.double_sql.audit")
HERE = Path(__file__).resolve().parent


def read(relative):
    return strict_loads((HERE.parent / relative).read_bytes())


@pytest.fixture
def control():
    return read("stage_sql/receipt.json")


def test_stage_profile_against_independent_summary_and_file_reference(control):
    ref = read("collection_next/denser.json")
    result = study.audit(control, profile="stage", reference=ref)
    assert result["plans"] == read("repeat_sql/summary.json")["cycles"][0]["plans"]
    assert result["reference_matched"] and result["distinct_proofs"] == 8
    assert result["release"]["visible_jobs"] == result["plans"]["FORECAST"]["placed"]
    assert result["plans"]["EXECUTABLE"]["unknown_finish"] > 0
    assert result["frozen"] == control["sample"]["frozen"]
    assert result["recovery"] is False and result["replay_ms"] is None


def test_recovery_clocks_and_evidence_use_the_stored_interrupted_attempt():
    # This older recovery run predates stage reuse. Verify only the common checks.
    s = read("repeat_sql/receipt-1.json")["sample"]
    study.checks._check_steps(s)
    study._timeline(s)
    s["same_key_replay"]["ms"] = 1
    with pytest.raises(ValueError, match="replay"):
        study._timeline(s)
    s["frozen"]["goals_sha"] = "a" * 64
    with pytest.raises(ValueError):
        study.checks._check_steps(s)


def test_late_observation_retains_real_flags_instead_of_failing_validation(control):
    # Synthetic timing perturbation. Preserve the measured browser duration.
    s = control["sample"]
    observed = datetime.fromisoformat(s["display"]["observed_utc"]) + timedelta(seconds=500)
    s["display"]["observed_utc"] = observed.isoformat()
    s["timings"]["display"]["cumulative_ms"] += 500000
    s["wall_through_browser_shutdown_ms"] += 500000
    s["total_ms"] += 500000
    s["engineering"] = study.checks.display_engineering(
        s["report"], s["receipts"], observed.isoformat()
    )
    result = study.audit(control, profile="stage")
    assert result["manager"]["within_target"] is False
    assert result["manager"]["display_by_shift_start"] is True
    assert result["lead"]["within_target"] is True
    s["engineering"]["within_target"] = True
    with pytest.raises(ValueError):
        study.audit(control, profile="stage")


@pytest.mark.parametrize(
    ("path", "bad"),
    [
        ("trial.sample", False),
        ("sample.sample", False),
        ("release.visible_jobs", 23176),
        ("sample.recovered", True),
        ("sample.frozen.goals_sha", None),
        ("sample.frozen.units", 0),
        ("sample.display.rows", 49),
        ("sample.executable_board.required_skips", 1),
        ("sample.stage_reuse.stage_readback_forecast.bytes", 1),
        ("sample.stage_reuse.stage_readback_forecast.reused", 1),
        ("sample.timings.sign_accept_executable.wall_ms", 1),
        ("sample.validation.EXECUTABLE.candidate.checks.V2", 0),
        ("sample.validation.FORECAST.serialized.violations", 1),
        ("sample.validation.FORECAST.readback.required_skips", False),
        ("sample.validation.EXECUTABLE.detached.checks.E_ARTIFACT", 0),
        ("external_readback.EXECUTABLE.crew_errors", 1),
        ("external_readback.FORECAST.crews.0.0", 1),
        ("external_readback.EXECUTABLE.crews.0.1", 1),
        ("external_readback.EXECUTABLE.crews.0.2", True),
        ("external_readback.FORECAST.crews.0.2", 1000000),
        ("external_readback.FORECAST.crews.0.3", 49),
        ("external_readback.FORECAST.crews.0.4", 1),
        ("external_readback.FORECAST.lines.0.OperatorName", "other"),
        ("external_readback.FORECAST.lines.0.MinorModel", "9"),
        ("external_readback.FORECAST.lines.0.DailyRateCentsDisplay", "0"),
        ("external_readback.FORECAST.lines.0.Cs744UnloadDate", "2026-10-30"),
        ("external_readback.FORECAST.lines.0.MinutesLate", "5981"),
        ("external_readback.FORECAST.lines.0.ControllableCostCentsDisplay", "0.00"),
        ("external_readback.FORECAST.lines.0.N", "367"),
        ("external_readback.EXECUTABLE.lines.0.LineNumber", "1202"),
        ("external_readback.EXECUTABLE.lines.0.FinishUtc", "2026-11-04 12:00:00"),
        ("external_readback.EXECUTABLE.lines.0.UnavoidableCostCentsDisplay", "0.00"),
    ],
)
def test_reject_archive_damage(control, path, bad):
    parts = path.split(".")
    row = control
    for key in parts[:-1]:
        row = row[int(key) if key.isdigit() else key]
    column = int(parts[-1]) if parts[-1].isdigit() else parts[-1]
    assert type(bad) is not type(row[column]) or bad != row[column]
    row[column] = bad
    with pytest.raises(ValueError):
        study.audit(control, profile="stage")


def test_source_reconciliation_survives_rehashing_a_bad_receipt(control):
    s = control["sample"]
    src = s["receipts"]["acquire_admit"]
    src["datasets"]["master_task_list"]["rows"] -= 1
    s["report"]["steps"][0]["output_sha"] = content_sha256(src)
    s["report"]["outbox"][0]["output_sha"] = content_sha256(src)
    with pytest.raises(ValueError, match="missing source"):
        study.audit(control, profile="stage")


@pytest.mark.parametrize(
    "field", ("known_cents", "checks", "assignments", "decision_digest", "unpriced")
)
def test_reject_mismatched_file_decisions(control, field):
    ref = read("collection_next/denser.json")
    ref["trials"][1]["facts"][field] = False
    with pytest.raises(ValueError, match="reference decisions"):
        study.audit(control, profile="stage", reference=ref)


def test_cold_double_profile_matches_file_and_stored_readback():
    doc = read("double_sql/receipt.json")
    sample = doc["sample"]
    result = study.audit(doc, reference=read("double_sql/reference.json"))
    assert result == read("double_sql/summary.json")
    assert result["distinct_proofs"] == 8
    assert result["lead"]["within_target"] is result["manager"]["within_target"] is True
    assert result["plans"]["FORECAST"]["placed"] == 23176
    assert result["frozen"]["units"] == 4139 and result["frozen"]["goals"] == 93
    assert content_sha256(doc["harness"]) == study.HARNESS
    assert sample["executable_board"]["counts"] == {
        "actions": 42,
        "dispatchable": 28,
        "blocked": 14,
        "unchecked": 0,
    }
    assert sample["executable_board"]["named_people"] == 8
    assert doc["shortages"] == 3292
    assert result["plans"]["FORECAST"]["named_people"] == 899
    assert result["plans"]["FORECAST"]["priced_subset_cents"] == {"num": 36410193187, "den": 48}
    assert result["plans"]["FORECAST"]["late_minutes"] == 158805
    assert result["plans"]["FORECAST"]["late"] == 29
    assert result["plans"]["EXECUTABLE"]["placed"] == 14452
    assert result["plans"]["EXECUTABLE"]["unknown_finish"] == 40
    doc["harness"]["tools/benchmark_session.py"] = "a" * 64
    with pytest.raises(ValueError, match="measured harness"):
        study.audit(doc)


def test_double_recovery_replays_once_and_preserves_fleet_results():
    cold = read("double_sql/receipt.json")
    doc = read("double_sql/recovery.json")
    recovered = study.audit(doc, reference=read("double_sql/reference.json"))
    assert recovered == read("double_sql/recovery-summary.json")
    assert recovered["plans"] == read("double_sql/summary.json")["plans"]
    assert recovered["recovery"] is True
    assert recovered["lead"]["within_target"] and recovered["manager"]["within_target"]
    for purpose, before in cold["external_readback"].items():
        after = doc["external_readback"][purpose]
        assert before["plan"] != after["plan"]
        assert before == dict(after, plan=before["plan"])
    one, two = cold["sample"], doc["sample"]
    assert one["decision_digest"] == two["decision_digest"]
    assert one["report"]["scope"] != two["report"]["scope"]
    assert one["pipeline_id"] != two["pipeline_id"]
    for field in ("goals", "units"):
        assert one["frozen"][field] == two["frozen"][field]
    proofs = set()
    study._proofs(one, proofs)
    study._proofs(two, proofs)
    assert len(proofs) == 16
    assert two["same_key_replay"]["unchanged"] is True
    signed = two["receipts"]["sign_accept_executable"]
    assert signed["recovered_from"] == "READ_MODEL" and signed["head_version"] == 1
    assert signed["plan_id"] == two["interruption"]["plan_id"]
    for step in two["report"]["steps"]:
        assert step["attempts"] == (2 if step["name"] == "sign_accept_executable" else 1)
    doc["recovery_driver_sha"] = "a" * 64
    with pytest.raises(ValueError, match="recovery driver"):
        study.audit(doc)
