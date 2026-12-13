"""The stage 05 census is produced by the same source files used by the SQL replica."""

from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256

import pytest

from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.datasets import FixtureDatasetReader
from focus.data.registry import planning_datasets
from focus.data.scope import build_census, read_scope_receipt
from focus.policy import load_policy
from tools.generate_census_fixture import CUT, DEFAULT_DIR, ROOT, generate


@pytest.fixture(scope="module")
def captures():
    reader = FixtureDatasetReader()
    return {
        spec.name: reader.capture(spec, DEFAULT_DIR, datetime.fromisoformat(CUT))
        for spec in planning_datasets()
        if spec.layer != "DERIVED"
    }


def test_generation_repeats_exact_bytes_and_check_never_writes(tmp_path):
    target = tmp_path / "demo"
    assert generate(target, check=True)
    assert not target.exists()
    assert generate(target) == ()
    assert generate(DEFAULT_DIR, check=True) == ()
    files = {p.name: p.read_bytes() for p in target.glob("*.json")}
    assert len(files) == 45
    assert files == {p.name: p.read_bytes() for p in DEFAULT_DIR.glob("*.json")}
    assert generate(target) == ()
    assert files == {p.name: p.read_bytes() for p in target.glob("*.json")}
    (target / "flow_budget.json").write_bytes(b"changed")
    (target / "other.json").write_bytes(b"{}")
    assert generate(target, check=True) == ("flow_budget.json", "other.json")
    assert (target / "flow_budget.json").read_bytes() == b"changed"


def test_registry_projection_receipts_and_types(captures):
    for spec in planning_datasets():
        if spec.layer == "DERIVED":
            assert spec.name not in captures
            continue
        doc = strict_loads((DEFAULT_DIR / (spec.name + ".json")).read_bytes())
        result = captures[spec.name]
        assert doc["columns"] == list(spec.projection)
        assert result.columns == spec.projection
        assert not result.errors
        assert result.status == ("ROWS" if doc["rows"] else "CERTIFIED_EMPTY")
        assert len(result.rows) == len(doc["rows"])
        if spec.required:
            assert result.rows
        receipt = doc["receipt"]
        assert receipt["certified_empty"] is (not doc["rows"])
        assert receipt["dataset"] == spec.name
        assert receipt["source_timezone"] == "America/New_York"
        assert receipt["captured_at_utc"] == "2026-10-26T10:00:00Z"
        assert receipt["row_clock_column"] == spec.row_clock_column
        if spec.feed_kind == "EVENT":
            assert receipt["covered_through_utc"] == CUT


def test_complete_anchor_in_progress_and_full_scope(captures):
    scope, gaps = read_scope_receipt(captures["scope_receipt"], load_settings({}))
    assert not gaps and not scope.excluded
    assert (scope.site, scope.program, scope.basis) == ("DEMO", "787", "ALL_WIP")
    census = build_census(captures["master_task_list"], scope, load_policy(ROOT, "rebuild-v1"))
    assert census.lines == tuple(range(1301, 1307))
    assert scope.receipt_lines == frozenset(census.lines)
    assert census.rows == len(census.jobs) == 19
    assert census.duplicate_rows == 0
    assert len(census.verified_complete) == 1
    assert census.status_counts == {
        1301: {"AVAILABLE": 3, "COMPLETE": 1},
        1302: {"AVAILABLE": 3},
        1303: {"AVAILABLE": 3},
        1304: {"IN WORK": 1, "AVAILABLE": 1},
        1305: {"AVAILABLE": 3},
        1306: {"AVAILABLE": 4},
    }
    rows = {r["SHOP_ORDER_IDENTIFIER"]: r for r in captures["master_task_list"].rows}
    assert all(key.startswith(f"DEMO-{row['LINE_NUMBER']}-") for key, row in rows.items())
    assert rows["DEMO-1301-DONE1"]["SHOP_ORDER_STATUS"] == "COMPLETE"
    assert {key for key, row in rows.items() if row["IS_REWORK"]} == {"DEMO-1303-NC3", "DEMO-1303-PU3"}
    assert rows["DEMO-1305-CHILD5"]["PARENT_SOI"] == "DEMO-1305-ROOT5"
    (progress,) = captures["work_progress"].rows
    assert progress["SOI"] == "DEMO-1304-ROOT4"
    assert progress["PERFORMED_ELAPSED_MINUTES"] == 40
    assert progress["REMAINING_ELAPSED_MINUTES"] == 60


def test_workforce_and_certification_evidence(captures):
    roster = captures["shift_roster"].rows
    assert Counter((r["TEAM"], r["SHIFT_NUMBER"]) for r in roster) == {
        ("PROD-A", 1): 8,
        ("PROD-A", 2): 8,
        ("PROD-A", 3): 3,
        ("PROD-B", 1): 4,
        ("PROD-B", 2): 4,
        ("PROD-B", 3): 4,
        ("QA", 1): 4,
        ("QA", 2): 4,
        ("QA", 3): 2,
    }
    people = {r["PERSON_KEY"] for r in roster}
    assert len(people) == len(roster) == 41
    for name in ("mechanic_certs", "person_team_map", "attendance_shift"):
        assert people == {r["BEMS_ID"] for r in captures[name].rows}
    assert [r["BEMS_ID"] for r in captures["attendance_shift"].rows if not r["PRESENT"]] == [
        "DEMO-A1-03"
    ]
    (leave,) = captures["availability_exceptions"].rows
    assert (leave["PERSON_KEY"], leave["KIND"], leave["PRODUCTION_DAY"]) == (
        "DEMO-A1-06",
        "LEAVE",
        "2026-10-28",
    )
    jobs = {r["SHOP_ORDER_IDENTIFIER"] for r in captures["master_task_list"].rows}
    positive = {r["SOI_ID"] for r in captures["soi_cert_requirements"].rows}
    empty = {
        r["SOI_ID"] for r in captures["requirement_census"].rows if r["STATUS"] == "AFFIRMATIVELY_NONE"
    }
    assert positive.isdisjoint(empty)
    assert jobs - (positive | empty) == {"DEMO-1306-TST6B"}
    assert "DEMO-1306-PSC6" in empty
    assert {
        r["CERT_CODE"]
        for r in captures["requirement_alternatives"].rows
        if r["SOI_ID"] == "DEMO-1305-ROOT5"
    } == {"B", "C"}


def test_dense_calendar_and_unload_evidence(captures):
    start = date(2026, 10, 24)
    dates = {(start + timedelta(days=i)).isoformat() for i in range(23)}
    for line in range(1301, 1307):
        calendar = {
            r["CALENDAR_DATE"]: r["DAY_STATUS"]
            for r in captures["cday_op_plan"].rows
            if r["LINE_NUMBER"] == line
        }
        assert calendar.keys() == dates
        assert calendar["2026-10-24"] == "WORKING"
        assert calendar["2026-11-02"] == "NONWORKING"
    windows = captures["cs_windows"].rows
    assert all(r["CONTROL_STATION"] == 744 and r["LOAD_ID"] == 7001 for r in windows)
    assert {r["LINE_NUMBER"]: r["CS_OP_UNLOAD"] for r in windows} == {
        1301: "2026-10-28",
        1302: "2026-10-28",
        1303: "2026-10-29",
        1304: "2026-10-29",
        1305: "2026-10-30",
        1306: "2026-10-30",
    }


def test_owner_tables_have_seed_revision_and_exact_rates(captures):
    rates = captures["econ_rate_table"].rows
    mappings = captures["econ_customer_operator"].rows
    assert len(rates) == 94 and len(mappings) == 12
    assert len({r["RateTableId"] for r in rates + mappings}) == 1
    digest = sha256(
        (ROOT / "fixtures" / "economics" / "airline_economic_proxy.csv").read_bytes()
    ).hexdigest()
    assert all(
        r["FileSha"] == digest and Decimal(r["DailyRateText"]) == Decimal(r["DailyRate"]) for r in rates
    )
    assert (
        next(
            r["DailyRateText"]
            for r in rates
            if r["OperatorName"] == "British Airways" and r["MinorModel"] == 10
        )
        == "84372.07"
    )


def test_source_relationships_and_controls_remain_line_specific(captures):
    jobs = {
        row["SHOP_ORDER_IDENTIFIER"]: row["LINE_NUMBER"] for row in captures["master_task_list"].rows
    }
    for link in captures["pnet_dag"].rows:
        assert jobs[link["PREDECESSOR_SOI"]] == jobs[link["SUCCESSOR_SOI"]]
        assert link["IS_HARD"] == "Y"
    rework = captures["neo_graph_rework"].rows
    assert {r["CHILD_SOI"] for r in rework} == {"DEMO-1303-NC3", "DEMO-1303-PU3"}
    assert all(r["PARENT_SOI"] == "DEMO-1303-ROOT3" for r in rework)
    holds = captures["inspection_holds"].rows
    assert [(r["AFTER_WORK_MINUTES"], r["INSPECTOR_MINUTES"]) for r in holds] == [(40, 20), (80, 25)]
    flows = {r["JOB_NUMBER"]: r for r in captures["flow_budget"].rows}
    assert flows["DEMO-1301-FGI"]["CRITICAL_FLOW_MINUTES"] == 30
    assert flows["DEMO-1302-FGI"]["CRITICAL_FLOW_MINUTES"] == 40
    assert flows["DEMO-1305-ROOT5"]["TOTAL_MECHANICS"] == 3
    assert flows["DEMO-1306-TST6B"]["TOTAL_MECHANICS"] == 0
    (shortage,) = captures["etracs_active"].rows
    assert (shortage["RECORD_ID"], shortage["USED_ON"], shortage["ETRAC_ECD"]) == (
        50501,
        "DEMO-1305-CHILD5",
        "2026-10-27",
    )
