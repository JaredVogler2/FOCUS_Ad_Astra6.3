"""Exercise a real archived control and mutations of copies only."""

from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.simulation.benchmark_pipeline import display_engineering

observer = import_module("evidence.30.pull_to_display.timeline")
HERE = Path(__file__).resolve().parent.parent


def read(name="double_sql/receipt"):
    return strict_loads((HERE / (name + ".json")).read_bytes())


def observe(d):
    return observer.inspect_bytes(canonical_bytes(d), pair="archive", arm="control", attempt=1)


def test_disjoint_intervals_and_idle_time():
    result = observer.sweep([("A", 2, 9), ("B", 4, 6), ("C", 7, 12)], 10)
    assert result["uncovered_us"] == 2
    assert result["covered_us"] == 8
    assert result["overlap_us"] == 4
    assert result["worker_us"] == 12
    assert result["spans"][-1]["end_us"] == 10


def test_two_endpoints_and_retry():
    d = read()
    original = canonical_bytes(d)
    report = observe(d)["samples"][0]
    assert original == canonical_bytes(d)
    assert report["lead"]["elapsed_us"] == 379640758
    assert report["manager"]["elapsed_us"] == 630346744
    assert not report["default_control"]
    retry = observe(read("double_sql/recovery"))["samples"][0]
    assert report["input_profile_sha"] == retry["input_profile_sha"]
    assert report["decision_sha"] == retry["decision_sha"]
    assert retry["recovered"]
    assert any("interrupted_signer" in t["name"] for t in retry["lead"]["spans"])
    assert all("replay" not in t["name"] for t in retry["manager"]["spans"])


def test_early_pull_is_included_once():
    d = read()
    s = d["sample"]
    source = s["receipts"]["acquire_admit"]
    source["first_pull_utc"] = (
        datetime.fromisoformat(source["cutoff"]) - timedelta(seconds=5)
    ).isoformat()
    for rows, field in (("steps", "name"), ("outbox", "step")):
        item = next(row for row in s["report"][rows] if row[field] == "acquire_admit")
        item["output_sha"] = content_sha256(source)
    for key, target in (("executable_board", s["executable_board"]), ("display", s)):
        target["engineering"] = display_engineering(s["report"], s["receipts"], s[key]["observed_utc"])
    s["report"]["engineering"].update(
        first_pull_utc=s["engineering"]["first_pull_utc"],
        earlier_pull_or_cut_utc=s["engineering"]["earlier_pull_or_cut_utc"],
    )
    report = observe(d)["samples"][0]
    assert report["manager"]["elapsed_us"] == 635346744
    assert report["lead"]["elapsed_us"] == 384640758


@pytest.mark.parametrize(
    "case", ["first", "mixed", "board", "actions", "manager", "forecast", "source", "late", "rows"]
)
def test_reject_unverifiable(case):
    d = read()
    s = d["sample"]
    if case == "first":
        del s["receipts"]["acquire_admit"]["first_pull_utc"]
    if case == "mixed":
        s["receipts"]["acquire_admit"]["cutoff"] = "2026-10-25T09:40:00Z"
    if case == "board":
        s["executable_board"]["plan_id"] = s["report"]["forecast_plan_id"]
    if case == "actions":
        s["executable_board"]["checked"] = 0
    if case == "manager":
        del s["display"]["observed_utc"]
    if case == "forecast":
        s["receipts"]["project_forecast"]["verified"] = False
    if case == "source":
        s["receipts"]["schedule_forecast"]["source_run_id"] = "other"
    if case == "late":
        s["display"]["observed_utc"] = "2026-10-26T11:40:00Z"
        s["engineering"] = display_engineering(s["report"], s["receipts"], s["display"]["observed_utc"])
    if case == "rows":
        s["display"]["rows"] -= 1
    result = observe(d)
    assert result["status"] == "unverified" and not result["samples"]
    assert result["receipt_sha"]


def test_navigation_and_pipeline_adapters():
    trial = observe(read("board_time/receipt"))["samples"][0]
    assert trial["lead"]["navigation_us"] == 1423900
    assert round(trial["manager"]["navigation_us"] / 1000) == 3241
    doc = read("board_next/control/native")
    assert len(observe(doc)["samples"]) == 3
    doc["samples"][2]["executable_board"]["checked"] = 0
    assert observe(doc)["status"] == "unverified"


def test_failure_is_no_control():
    failure = observe(read("released_fleet/primary.failure"))
    assert not failure["samples"] and failure["status"] == "failed"
    assert failure["elapsed_lower_bound_us"] == 900148000 and failure["stage"]


def test_wrong_observer_and_impossible_observation():
    for change in ("driver", "timing", "report"):
        d = read("board_time/receipt")
        if change == "driver":
            d["display_sha"]["compare.py"] = "0" * 64
        if change == "timing":
            d["sample"]["display"]["navigation"]["visible_us"] = -1
        if change == "report":
            d["sample"]["report"]["engineering"]["first_pull_utc"] = d["sample"]["window"][
                "data_cut_utc"
            ]
        assert observe(d)["status"] == "unverified"


def test_clean_sql_browser_control():
    raw = (HERE / "pull_to_display/board-a50a079.json").read_bytes()
    result = observer.inspect_bytes(raw, pair="board-01", arm="control", attempt=1)
    assert result["dirty"] is False and result["revision"].startswith("a50a079")
    trial = result["samples"][0]
    assert trial["fleet_counts"]["open_jobs"] == 11588
    assert trial["lead"]["elapsed_us"] == 229424616
    assert trial["manager"]["elapsed_us"] == 366665733
    assert trial["decision_sha"] == observe(read("board_time/receipt"))["samples"][0]["decision_sha"]
    assert trial["operational_window"] and not trial["default_control"]


def test_clean_rerun_matches_archived_diagnostic_decisions():
    sample = read("pull_to_display/fresh-a50a079")
    assert not sample["dirty"] and sample["commit"].startswith("a50a079")
    observed = observe(sample)["samples"][0]
    old = observe(read())["samples"][0]
    for key in ("input_profile_sha", "decision_sha", "decision_digest", "fleet_counts"):
        assert observed[key] == old[key]
    assert not observed["default_control"]
    assert observed["lead"]["elapsed_us"] == 337872531
    assert observed["manager"]["elapsed_us"] == 596961664


def test_clean_signer_recovery_preserves_decisions_and_charges_interruption():
    fresh = observe(read("pull_to_display/fresh-a50a079"))["samples"][0]
    receipt = read("pull_to_display/recovery-a50a079")
    assert receipt["commit"].startswith("a50a079") and not receipt["dirty"]
    retry = observe(receipt)["samples"][0]
    assert retry["recovered"] and not retry["default_control"]
    for key in ("input_profile_sha", "decision_sha", "decision_digest", "fleet_counts"):
        assert retry[key] == fresh[key]
    assert retry["lead"]["elapsed_us"] == 374214294
    assert retry["manager"]["elapsed_us"] == 645077187
    assert any("interrupted_signer" in span["name"] for span in retry["lead"]["spans"])
    assert all("replay" not in span["name"] for span in retry["manager"]["spans"])
