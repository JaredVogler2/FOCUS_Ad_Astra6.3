"""Reconcile rendered rows, frozen goals, proofs and minute-level economics."""

from hashlib import sha256
from importlib import import_module
from pathlib import Path

from focus.codec import strict_loads

HERE = Path(__file__).resolve().parent
driver = import_module("evidence.30.board_time.compare")
audit = import_module("evidence.30.repeat_sql.audit")


def test_bound_displays_and_forecast():
    doc = strict_loads((HERE / "receipt.json").read_bytes())
    for name in ("compare.py", "run.sh"):
        assert doc["display_sha"][name] == sha256((HERE / name).read_bytes()).hexdigest()
    assert doc["synthetic"] and doc["trial"] == driver.stage.OPTIONS
    driver.stage.base.verify(doc)
    sample = doc["sample"]
    assert sample["window"]["data_cut_utc"] == audit.CUT
    audit.checks._validity(sample["validity"])
    cfg = audit.load_settings({"FOCUS_MODE": "fixture", "FOCUS_ROLE": "app"})
    audit.checks._check_acquisition(sample, audit.step_budgets(audit.load_policy_set(cfg).planning))
    previous = strict_loads((HERE.parent / "stage_sql/receipt.json").read_bytes())["sample"]
    assert sample["decision_digest"] == previous["decision_digest"]
    assert sample["frozen"]["goals"] == 93 and sample["frozen"]["units"] == 3185
    assert sample["executable_board"]["counts"] == previous["executable_board"]["counts"]
    for key, table, step, count in (
        ("executable_board", "ranked-actions", "board_display", 44),
        ("display", "fleet", "display", 50),
    ):
        view = sample[key]["navigation"]
        assert view["table"] == table and view["rows"] == count
        assert 0 < view["visible_us"] < sample["timings"][step]["wall_ms"] * 1000
        assert view["body_bytes"] > 0 and view["reader_connections"] > 0
        assert len(view["calls"]) == view["requests"]
        paths = {path for path, ms in view["calls"] if ms > 0}
        assert "/api/v1/context" in paths
        assert ("/api/v1/team-lead" if key == "executable_board" else "/api/v1/fleet") in paths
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
