"""Reject incomplete or misclassified synthetic deadline evidence."""

import json
from importlib import import_module

import pytest

deadline = import_module("evidence.30.dated.deadline")


def test_two_incomplete_measurements():
    first, second = deadline.trials()
    assert first["commit"] != second["commit"]
    assert second["progress"]["replica_released_jobs"] == 214697
    assert "last_completed_acquisition_stage" not in first["progress"]


@pytest.mark.parametrize("change", ["passed", "date_only", "skipped", "digest", "timing", "input"])
def test_no_credit_for_an_interrupted_run(tmp_path, change):
    doc = deadline.trials()[1]
    progress = doc["progress"]
    if change == "passed":
        doc["passed"] = True
    if change == "date_only":
        doc["workload"] = "dated-demo"
    if change == "skipped":
        progress["acquisition_stages_ms"].pop("capture")
    if change == "digest":
        doc["decision_digest"] = "0" * 64
    if change == "timing":
        progress["acquisition_stages_ms"]["readback"] = 900_000
    if change == "input":
        progress["replica_released_jobs"] -= 1
    path = tmp_path / "altered.failure.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        deadline.inspect(path, detailed=True)


@pytest.mark.parametrize(
    "change", ["partial_job", "stage", "storage", "engine", "counter", "timing", "moves", "failure"]
)
def test_native_stops_before_any_schedule(tmp_path, change):
    doc = deadline.native_trial()
    progress = doc["progress"]
    storage = progress["snapshot_storage"]
    if change == "partial_job":
        storage["acknowledged"]["focus.SnapshotJob"]["rows"] -= 1
    if change == "stage":
        storage["phase"] = "stored"
    if change == "storage":
        storage["completed_ms"]["upload"] = 900_000
    if change == "engine":
        doc["engine"]["used"] = "native"
    if change == "counter":
        progress["source_frame_calls"]["encode"] = True
    if change == "timing":
        storage["acknowledged"]["focus.SnapshotJob"]["driver_ms"] = 900_000
    if change == "failure":
        progress["sample_failure"] = "SQL_UNAVAILABLE"
    if change == "moves":
        doc["config"]["max_moves"] = 1
    path = tmp_path / "altered.failure.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        deadline.native_trial(path)
