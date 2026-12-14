"""Reconcile the paired stager with the earlier independent cold and recovery cycles."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent
driver = import_module("evidence.30.stage_sql.compare")
audit = import_module("evidence.30.repeat_sql.audit")


def test_one_cut_two_reads_same_accepted_decisions():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    previous = strict_loads((HERE.parent / "repeat_sql/receipt-0.json").read_bytes())
    sample = doc["sample"]
    assert doc["driver_sha"] == sha256((HERE / "compare.py").read_bytes()).hexdigest()
    assert doc["synthetic"] is doc["seal_observed"] is True
    assert doc["trial"] == driver.OPTIONS
    assert doc["release"] == previous["release"] and doc["shortages"] == 1646
    assert sample["recovered"] is False and sample["window"]["data_cut_utc"] == audit.CUT
    assert sample["decision_digest"] == previous["sample"]["decision_digest"]
    driver.base.verify(doc)
    audit.checks._validity(sample["validity"])
    cfg = audit.load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    audit.checks._check_acquisition(sample, audit.step_budgets(audit.load_policy_set(cfg).planning))
    seen = set()
    audit._proofs(sample, seen)
    assert len(seen) == 8
    source = sample["receipts"]["acquire_admit"]
    assert source["census"] == previous["sample"]["receipts"]["acquire_admit"]["census"]
    assert source["snapshot_id"] == "SNP-" + source["snapshot_sha"]
    steps = ("stage_readback_executable", "stage_readback_forecast")
    assert set(sample["stage_reuse"]) == set(steps)
    for i, step in enumerate(steps):
        read = sample["stage_reuse"][step]
        assert read["snapshot"] == source["snapshot_id"] and read["bytes"] == 229344942
        assert read["reused"] is bool(i)
        assert min(read["read_ns"], read["verify_ns"]) > 0
        assert read["read_ns"] + read["verify_ns"] <= (sample["timings"][step]["wall_ms"] + 1) * 10**6

    signed = sample["receipts"]["sign_accept_executable"]
    assert sample["frozen"]["units"] == signed["units"] == 3185
    assert sample["frozen"]["goals"] == signed["goals"] == 93
    board = sample["executable_board"]
    assert board["checked"] == board["goal_units"] == 44 and board["named_people"] == 8
    assert board["counts"] == {"actions": 44, "dispatchable": 22, "blocked": 22, "unchecked": 0}
    assert sample["display"]["rows"] == 50
    for timing in (board["engineering"], sample["engineering"]):
        assert timing["display_by_shift_start"] is timing["within_target"] is True
    fixture = audit.expected(50, dated=True, demo=True, cs722=True)
    stations = {item["line"]: item["stations"] for item in fixture["lines"]}
    prices = audit._prices(audit.SEED, stations)
    file_run = strict_loads((HERE.parent / "collection_next/denser.json").read_bytes())
    prior = {item["purpose"]: item["facts"] for item in file_run["trials"]}
    plans = {
        purpose: audit._plan(
            sample, doc["external_readback"][purpose], purpose, stations, prices, prior[purpose]
        )
        for purpose in ("EXECUTABLE", "FORECAST")
    }
    pair = strict_loads((HERE.parent / "repeat_sql/summary.json").read_bytes())["cycles"]
    assert pair[0]["plans"] == plans == pair[1]["plans"]
