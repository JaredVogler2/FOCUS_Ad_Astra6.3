"""Verify archived SQL evidence against the earlier independent file run."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.pipeline_status import step_budgets
from focus.policy import load_policy_set
from focus.simulation import benchmark_pipeline as audit

study = import_module("evidence.30.denser_sql.compare")
HERE = Path(__file__).parent


def receipt():
    return strict_loads((HERE / "receipt.json").read_bytes())


def test_verified_archive_and_inventory():
    doc = receipt()
    assert doc["synthetic"] is doc["seal_observed"] is True
    assert doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert doc["trial"] == study.OPTIONS
    sample = doc["sample"]
    assert sample["sample"] == 0 and sample["recovered"] is False
    study.verify(doc)
    audit._validity(sample["validity"])
    cfg = load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    audit._check_acquisition(sample, step_budgets(load_policy_set(cfg).planning))
    assert doc["release"] == {
        "lifetime_stress_jobs": 20800,
        "station_loaded": 3524,
        "awaiting_station_load": 8064,
        "visible_baseline": 10752,
        "visible_rework": 836,
        "visible_jobs": 11588,
    }
    source = sample["receipts"]["acquire_admit"]
    assert source["census"] == {
        "lines": 50,
        "rows": 11588,
        "duplicate_rows": 0,
        "dispositions": {"ADMITTED": 11588},
    }
    assert source["snapshot_id"] == "SNP-" + source["snapshot_sha"]
    assert source["source_run_id"] == sample["report"]["source_run_id"]
    assert doc["shortages"] == 1646
    assert source["datasets"]["shift_roster"]["rows"] == sample["fleet_counts"]["people"]
    assert source["datasets"]["person_team_map"]["rows"] == 918
    assert source["datasets"]["mechanic_certs"]["rows"] == 1998
    board = sample["executable_board"]
    assert board["checked"] == board["goal_units"] == 44
    assert board["counts"] == {"actions": 44, "dispatchable": 22, "blocked": 22, "unchecked": 0}
    assert board["named_people"] == 8
    assert sample["display"]["rows"] == 50
    signed = sample["receipts"]["sign_accept_executable"]
    assert audit._digest(sample["frozen"]["goals_sha"])
    assert sample["frozen"]["units"] == signed["units"] == 3185
    assert sample["frozen"]["goals"] == signed["goals"] == 93


def test_reproduce_both_file_decisions():
    sample = receipt()["sample"]
    prior = strict_loads((HERE.parent / "collection_next/denser.json").read_bytes())
    assert {item["purpose"] for item in prior["trials"]} == {"EXECUTABLE", "FORECAST"}
    for item in prior["trials"]:
        purpose = item["purpose"]
        previous = item["facts"]
        now = sample["receipts"]["schedule_" + purpose.lower()]
        assert now["global_optimality_proven"] is False
        assert now["objective"]["cost_steering"] == ("partial" if purpose == "EXECUTABLE" else "full")
        for name in ("decision_digest", "assignments", "duties"):
            assert now[name] == previous[name]
        assert now["objective"]["finish_unknown"] == (40 if purpose == "EXECUTABLE" else 0)
        assert sample["validation"][purpose]["candidate"]["checks"] == previous["checks"]
        assert previous["required_skips"] == previous["violations"] == 0
    assert sample["receipts"]["schedule_executable"]["dispositions"] == {
        "SCHEDULED": 8385,
        "BLOCKED": 3203,
    }


@pytest.mark.parametrize("damage", ["wrong_cut", "readback", "coverage", "clock"])
def test_corrupted_receipt_fails(damage):
    doc = receipt()
    sample = doc["sample"]
    if damage == "wrong_cut":
        sample["executable_board"]["source_run_id"] = "wrong"
    elif damage == "readback":
        sample["validation"]["FORECAST"]["readback"]["checks"]["V2"] -= 1
    elif damage == "coverage":
        sample["receipts"]["schedule_forecast"]["dispositions"]["CONDITIONAL"] -= 1
    else:
        sample["engineering"]["elapsed_seconds"] = "1"
    with pytest.raises(ValueError):
        study.verify(doc)
