"""S07 economics projection. Reconcile typed rows with every aircraft, including unknowns."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from focus.data import projections
from focus.data.sql import SqlError
from focus.economics.projection import (
    economics_projection,
    project_economics,
    register_economics_projections,
)
from focus.economics.types import AircraftEconomics
from focus.ids import digest_id
from focus.timebase import to_minute
from tools.schema_tool import _flatten_yaml_scalar

_ROOT = Path(__file__).resolve().parents[2]
_CUT = datetime(2026, 11, 2, 5, tzinfo=UTC)
_MINUTE = to_minute(_CUT)
_TABLE = digest_id("RTB", ("owner-file", "listing"))
_FILE_SHA = "f" * 64
_LINE_TABLE = "SnapshotAircraftEconomics"
_SUMMARY_TABLE = "SnapshotEconomicsSummary"


def _known(line=1301):
    return AircraftEconomics(
        line=line,
        status="KNOWN",
        authority="ASSUMED",
        customer_code="BA",
        minor_model=10,
        selector="CUSTOMER_MODEL",
        term_id="510ca63d-3487-49e0-87d9-399894fee6b5",
        term_version=7,
        contract_key=None,
        daily_rate_text="84372.0700",
        daily_rate_cents=Fraction(8437207),
        curve="LINEAR_DAILY",
        cap_cents=None,
        accrued_floor_cents=Fraction(123456, 100),
        cs744_unload=date(2026, 10, 30),
        due_proxy_date=date(2026, 11, 1),
        due_minute=_MINUTE,
        reasons=("ASSUMED_PLANNING_TERM", "CAP_FIELD_NOT_APPLIED"),
        mapping_revision_id="ca184897-35a0-4736-a753-28074129afa4",
        scenario_revision_id="fd858d29-d18d-44fd-ab95-19c707175b5c",
        currency="USD",
        original_sale_cents=Fraction(98765432100),
        rate_source_reference="airline_economic_proxy.csv sha256=" + _FILE_SHA,
        rate_table_id=_TABLE,
        operator_name="British Airways",
        rate_table_rate_text="84372.07",
        rate_table_sha=_FILE_SHA,
        cap_policy="EXPLICIT_ONLY",
        due_basis="CS_PLANNING_PROXY",
        cutoff_minute=_MINUTE,
        active_rate_table_id=_TABLE,
    )


def _fleet():
    known = _known()
    zero = replace(
        known,
        line=1302,
        status="ZERO",
        authority="ACTUAL",
        selector="CONTRACT",
        assignment_id="7f9ab860-1d04-4f82-803a-dfc1296809f8",
        contract_key="C-7",
        daily_rate_text="0.0000",
        daily_rate_cents=Fraction(0),
        rate_table_id=None,
        operator_name=None,
        rate_table_rate_text=None,
        accrued_floor_cents=None,
        reasons=(),
        cs744_unload=date(2026, 10, 31),
        due_proxy_date=date(2026, 11, 2),
        due_minute=_MINUTE + 1440,
    )
    no_due = replace(
        known,
        line=1303,
        status="UNKNOWN",
        due_minute=None,
        due_proxy_date=None,
        cs744_unload=None,
        daily_rate_cents=None,
        reasons=("DUE_UNKNOWN", "ASSUMED_PLANNING_TERM"),
    )
    mismatch = replace(
        known,
        line=1304,
        status="UNKNOWN",
        daily_rate_text="84372.0800",
        daily_rate_cents=None,
        reasons=("RATE_TABLE_MISMATCH",),
    )
    mismatch_no_due = replace(
        mismatch,
        line=1305,
        due_minute=None,
        due_proxy_date=None,
        cs744_unload=None,
    )
    unsupported = replace(
        zero,
        line=1306,
        status="UNSUPPORTED",
        daily_rate_text="1.0000",
        currency="CAD",
        daily_rate_cents=None,
        reasons=("UNSUPPORTED_CURRENCY",),
    )
    all_lines = (known, zero, no_due, mismatch, mismatch_no_due, unsupported)
    return {e.line: e for e in reversed(all_lines)}


def _snapshot(economics, *, cutoff=_CUT):
    return SimpleNamespace(
        id=digest_id("SNP", "synthetic"),
        cutoff=cutoff,
        census=SimpleNamespace(lines=tuple(economics)),
        sections={"economics": economics},
    )


def test_every_census_line_has_one_s07_row():
    fleet = _fleet()
    rows, summary = economics_projection(fleet)
    assert [row["LineNumber"] for row in rows] == list(range(1301, 1307))
    assert summary == {
        "AircraftTotal": 6,
        "RateKnown": 3,
        "DueKnown": 4,
        "PricedKnown": 2,
        "PastDueAtCutoff": 2,
        "AircraftWithoutRateJson": "[1304,1305,1306]",
        "AircraftWithoutDueJson": "[1303,1305]",
        "UnknownByReasonJson": '{"RATE_TABLE_MISMATCH":2,"DUE_UNKNOWN":1,"UNSUPPORTED_CURRENCY":1}',
        "RateTableId": _TABLE,
        "RateTableSha": _FILE_SHA,
    }
    assert (rows, summary) == economics_projection(dict(reversed(fleet.items())))
    assert summary["PricedKnown"] <= min(summary["RateKnown"], summary["DueKnown"])


def test_exact_term_text_and_first_economics_reason_survive_projection():
    known, zero, no_due, mismatch, _, unsupported = economics_projection(_fleet())[0]
    assert known["FirstUnknownReason"] is None
    assert known["ReasonCodes"] == "ASSUMED_PLANNING_TERM;CAP_FIELD_NOT_APPLIED"
    assert known["DailyRateText"] == "84372.0700"
    assert known["RateTableRateText"] == "84372.07"
    assert known["RateTableId"] == _TABLE
    assert known["OperatorName"] == "British Airways"
    assert known["DailyRateCentsDisplay"] == Decimal("8437207.00")
    assert known["AccruedFloorCentsDisplay"] == Decimal("1234.56")
    assert known["OriginalSaleCentsDisplay"] == Decimal("98765432100.00")
    assert known["CapCentsDisplay"] is None
    assert known["DueUtc"] == _CUT
    assert zero["FirstUnknownReason"] is None and zero["ReasonCodes"] is None
    assert zero["DailyRateCentsDisplay"] == Decimal("0.00")
    assert zero["RateTableId"] is None and zero["ContractKey"] == "C-7"
    assert no_due["DueUtc"] is None and no_due["FirstUnknownReason"] == "DUE_UNKNOWN"
    assert no_due["ReasonCodes"] == "DUE_UNKNOWN;ASSUMED_PLANNING_TERM"
    assert mismatch["FirstUnknownReason"] == "RATE_TABLE_MISMATCH"
    assert mismatch["DailyRateText"] == "84372.0800" and mismatch["RateTableRateText"] == "84372.07"
    assert unsupported["Status"] == "UNSUPPORTED" and unsupported["Currency"] == "CAD"
    assert all(row["DailyRateCentsDisplay"] is None for row in (no_due, mismatch, unsupported))


def test_display_cents_exact_and_independent_of_decimal_context():
    term = replace(
        _known(),
        daily_rate_text="84372.0715",
        rate_table_rate_text="84372.0715",
        daily_rate_cents=Fraction(843720715, 100),
        cap_cents=Fraction(201, 200),
        accrued_floor_cents=Fraction(203, 200),
    )
    with localcontext() as ctx:
        ctx.prec = 3
        (row,), _ = economics_projection({term.line: term})
    assert row["DailyRateCentsDisplay"] == Decimal("8437207.15")
    assert row["CapCentsDisplay"] == Decimal("1.00")
    assert row["AccruedFloorCentsDisplay"] == Decimal("1.02")
    assert term.cap_cents == Fraction(201, 200)


def test_s07_typed_fixture_and_registered_writers_match_seal():
    snapshot = _snapshot(_fleet())
    direct = project_economics(snapshot)
    assert direct.keys() == {_LINE_TABLE, _SUMMARY_TABLE}
    assert direct[_SUMMARY_TABLE][0]["BuiltAtUtc"] == snapshot.cutoff
    assert all(r["SnapshotId"] == snapshot.id for rows in direct.values() for r in rows)
    schema = yaml.safe_load((_ROOT / "schema/tables/07_focus_snapshot_economics.yaml").read_text())
    with projections._scoped_writers() as writers:
        register_economics_projections()
        register_economics_projections()
        raw = {}
        for table in schema["tables"]:
            if table["kind"] != "snapshot":
                continue
            name = table["name"]
            columns = [_flatten_yaml_scalar(column).split()[0] for column in table["columns"]]
            rows = projections._compose(writers[name], snapshot)
            assert rows == direct[name.removeprefix("focus.")]
            assert all(list(row) == columns for row in rows)
            raw[name] = rows
    wire = projections.projection_fixture_rows(raw)
    assert projections.projection_manifest(raw) == projections.projection_manifest(wire)
    assert wire["focus." + _LINE_TABLE][0]["DailyRateCentsDisplay"] == "8437207.00"


def test_summary_honors_cutoff_to_the_microsecond():
    fleet = _fleet()
    earlier = _snapshot(fleet, cutoff=_CUT - timedelta(microseconds=1))
    assert project_economics(earlier)[_SUMMARY_TABLE][0]["PastDueAtCutoff"] == 0
    assert project_economics(_snapshot(fleet))[_SUMMARY_TABLE][0]["PastDueAtCutoff"] == 2


def test_no_active_revision_and_no_matching_term_remain_visible():
    missing = replace(
        _known(),
        status="UNKNOWN",
        reasons=("NO_EFFECTIVE_TERM",),
        term_id=None,
        selector=None,
        term_version=None,
        daily_rate_text=None,
        daily_rate_cents=None,
        rate_table_id=None,
        operator_name=None,
        rate_table_rate_text=None,
    )
    (_,), summary = economics_projection({missing.line: missing})
    assert summary["RateTableId"] == _TABLE
    assert summary["RateTableSha"] == _FILE_SHA
    assert summary["RateKnown"] == 0
    unavailable = replace(missing, active_rate_table_id=None, rate_table_sha=None)
    (_,), summary = economics_projection({missing.line: unavailable})
    assert summary["RateTableId"] is None and summary["RateTableSha"] is None


def test_mixed_cut_revision_wrong_line_or_missing_reason_cannot_be_sealed():
    fleet = _fleet()
    snapshot = _snapshot(fleet)
    del fleet[1301]
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        project_economics(snapshot)
    for invalid in (
        replace(_known(), line=1302),
        replace(_known(), cutoff_minute=_MINUTE + 1),
        replace(_known(), active_rate_table_id=None, rate_table_sha=None),
        replace(_known(), rate_table_sha="e" * 64),
    ):
        with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
            economics_projection({**fleet, 1301: invalid})
    with pytest.raises(SqlError, match="PROJECTION_REASON_MISSING"):
        economics_projection({1301: replace(_known(), status="UNKNOWN", reasons=())})
