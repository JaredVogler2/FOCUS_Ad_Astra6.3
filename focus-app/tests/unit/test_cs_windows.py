"""C12/C41. A station's earliest, its recognition gate and the aircraft due are independent."""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from focus.calendar import site_timezone
from focus.data.cs_windows import build_cs_facts, due_instant, needed_pairs
from focus.data.datasets import CaptureResult
from focus.data.scope import build_census
from focus.data.snapshot_builder import AdmissionError
from focus.ids import digest_id
from tests.unit.test_workforce import _context

DUE = (1301, "744")
DATASET = digest_id("DS", ("test", "cs_windows"))
ZONE = "America/New_York"


@pytest.fixture(scope="module")
def policy():
    return _context({}).policy


def _override(policy, **changes):
    values = dict(policy.values)
    for key, value in changes.items():
        values[key] = replace(values[key], value=value)
    return replace(policy, values=values)


def _row(**extra):
    return {
        "LINE_NUMBER": 1301,
        "CONTROL_STATION": 744,
        "IS_ACTIVE": True,
        "LOAD_ID": 7001,
        "LOAD_REF_POS": "E",
        "UNLOAD_REF_POS": "F",
        "LOAD_OFFSET": -1,
        "UNLOAD_OFFSET": 2,
        "CS_OP_LOAD": "2026-10-26",
        "CS_OP_UNLOAD": "2026-10-28",
        "MBU": "Wing",
        "LAST_MODIFIED_DT": "2026-10-23",
        "LOAD_TS": "2026-10-26T05:55:00",
        **extra,
    }


def _facts(policy, rows, *, needed=None, stage=None, site=ZONE, calendars=None):
    return build_cs_facts(rows, needed or {DUE}, stage, policy, site, calendars or {}, DATASET)


def _one(policy, *rows, **kw):
    return _facts(policy, rows, **kw)[DUE]


def test_needed_pairs_preserves_every_unfinished_station_and_line():
    def job(soi, line, station, status="AVAILABLE"):
        return {
            "LINE_NUMBER": line,
            "SHOP_ORDER_IDENTIFIER": soi,
            "CURRENT_CONTROL_STATION": station,
            "SHOP_ORDER_STATUS": status,
            "TEAM": "Wing",
        }

    capture = CaptureResult(
        "master_task_list",
        "ROWS",
        (
            job("abc", 1301, "0744"),
            job("def", 1301, "700", "COMPLETE"),
            job("ghi", 1301, " 744", "ON HOLD"),
            job("jkl", 1302, None),
            job("mno", 1302, "ABC", "unknown"),
            job("pqr", 1303, "700", "COMPLETE"),
        ),
    )
    ctx = _context({"master_task_list": capture})
    census = build_census(capture, ctx.scope, ctx.policy)
    assert needed_pairs(census) == {
        DUE,
        (1301, "0744"),
        (1301, " 744"),
        (1302, "744"),
        (1302, ""),
        (1302, "ABC"),
    }


def test_cs_three_dates_distinct(policy):
    other = (1301, "713")
    facts = _facts(
        policy,
        [_row(), _row(CONTROL_STATION=713, CS_OP_LOAD="2026-10-22", CS_OP_UNLOAD="2026-10-23")],
        needed={DUE, other},
    )
    station = facts[other]
    assert station.earliest_at == datetime(2026, 10, 22, 4, tzinfo=UTC)
    assert station.gate_date == date(2026, 10, 23)
    assert station.hard_latest_at is None
    assert station.due_at is station.due_proxy is None
    assert station.status == "ADMITTED" and not station.is_due_station
    assert facts[DUE].due_at == datetime(2026, 10, 31, 4, tzinfo=UTC)
    assert facts[DUE].date_semantics == "UNCONFIRMED"


def test_cs_conflicts_and_signed_offsets(policy):
    rows = [
        _row(IS_ACTIVE=False),
        _row(UNLOAD_OFFSET=-4),
        _row(UNLOAD_OFFSET=-4, LAST_MODIFIED_DT="2026-10-25"),
    ]
    fact = _one(policy, *rows)
    assert (fact.load_offset, fact.unload_offset) == (-1, -4)
    assert (fact.load_ref_pos, fact.unload_ref_pos) == ("E", "F")
    assert fact.source_dataset_id == DATASET and fact.source_row_ordinals == (1, 2)
    assert fact.last_modified == date(2026, 10, 25)
    assert fact.cs_op_load == date(2026, 10, 26) and fact.cs_op_unload == date(2026, 10, 28)
    assert fact.active_load_ids == (7001,) and fact.load_id == 7001
    conflict = _one(policy, *rows, _row(LOAD_ID=6400))
    assert conflict.status == "CONFLICT" and conflict.reason == "CS_LOAD_CONFLICT"
    assert conflict.active_load_ids == (6400, 7001) and conflict.load_id is None
    assert conflict.source_row_ordinals == (1, 2, 3)
    assert conflict.earliest_at is conflict.gate_date is conflict.due_at is None


@pytest.mark.parametrize(
    "column",
    [
        "CS_OP_LOAD",
        "CS_OP_UNLOAD",
        "LOAD_OFFSET",
        "UNLOAD_OFFSET",
        "LOAD_REF_POS",
        "UNLOAD_REF_POS",
        "MBU",
    ],
)
def test_every_signature_difference_is_a_conflict(policy, column):
    fact = _one(policy, _row(), _row(**{column: None}))
    assert (fact.status, fact.reason) == ("CONFLICT", "CS_ROW_CONFLICT")
    assert fact.load_id is None and fact.active_load_ids == (7001,)
    assert fact.source_row_ordinals == (0, 1)
    assert fact.due_at is None


def test_stage_generation_mismatch_is_run_level(policy):
    rows = [_row(), _row(LOAD_ID=7002)]
    for receipt in (None, {}):
        assert _one(policy, *rows, stage=receipt).reason == "CS_LOAD_CONFLICT"
    with pytest.raises(AdmissionError, match="CS_GENERATION_MISMATCH"):
        _one(policy, *rows, stage={"1301": 7001})
    with pytest.raises(AdmissionError, match="CS_GENERATION_MISMATCH"):
        _one(policy, _row(), _row(LINE_NUMBER=1302), stage={"1301": 7001})
    assert _one(policy, _row(), stage={"1301": 7001}).status == "ADMITTED"


def test_cs_missing_policy_blocks(policy):
    needed = {DUE, (1301, "unparsed"), (1302, "742")}
    for unsupported in (
        {"cs.date_mode": "unknown"},
        {"cs.date_mode": "OFFSET_FROM_REFERENCE"},
        {"cs.date_instant": "UTC"},
        {"cs.generation_selector": "MAX_LOAD_ID"},
    ):
        facts = _facts(
            _override(policy, **unsupported), [_row(), _row(LOAD_ID=42)], needed=needed, site=None
        )
        assert set(facts) == needed
        for fact in facts.values():
            assert (fact.status, fact.reason) == ("POLICY_MISSING", "CS_CONVERSION_POLICY_MISSING")
        assert due_instant(facts[DUE], policy) == (None, "CS_CONVERSION_POLICY_MISSING")
    fact = _one(policy, _row(), site=None)
    assert due_instant(fact, policy) == (None, "CS_SOURCE_TIMEZONE_MISSING")
    bad = _override(policy, **{"shift.timezone": "Missing/Zone"})
    assert _one(bad, _row(), site="Missing/Zone").reason == "CS_SOURCE_TIMEZONE_MISSING"


def test_numeric_station_matching_and_strict_active_bits(policy):
    bad = ["", " 744", "744 ", "+744", "７４４", "X", "2147483648"]
    facts = _facts(
        policy,
        [_row()],
        needed={DUE, (1301, "0744"), (1302, "744"), (1301, "743"), *((1301, text) for text in bad)},
    )
    for text in bad:
        assert facts[1301, text].reason == "CS_STATION_UNPARSEABLE"
    for key in ((1302, "744"), (1301, "743")):
        assert facts[key].reason == "CS_WINDOW_GAP"
    alias = facts[1301, "0744"]
    assert alias.station_text == "0744" and alias.station == 744
    assert alias.earliest_at == facts[DUE].earliest_at and alias.due_at is None
    assert alias.source_row_ordinals == facts[DUE].source_row_ordinals
    for value in ("0", "false", False, None):
        assert _one(policy, _row(IS_ACTIVE=value)).reason == "CS_WINDOW_GAP"


@pytest.mark.parametrize(
    ("unload", "proxy", "due"),
    [
        ("2026-10-28", "2026-10-30", "2026-10-31T04:00:00Z"),
        ("2026-03-08", "2026-03-10", "2026-03-11T04:00:00Z"),
        ("2026-10-30", "2026-11-01", "2026-11-02T05:00:00Z"),
    ],
)
def test_due_instant_vectors(policy, unload, proxy, due):
    fact = _one(policy, _row(CS_OP_UNLOAD=unload))
    assert fact.due_proxy == date.fromisoformat(proxy)
    assert fact.due_at == datetime.fromisoformat(due)
    assert due_instant(fact, policy) == (fact.due_at, None)


def test_due_grace_does_not_reuse_recognition_grace(policy):
    custom = _override(policy, **{"due.grace_days": 1})
    fact = _one(custom, _row())
    assert fact.due_proxy == date(2026, 10, 29)
    assert fact.due_at == datetime(2026, 10, 30, 4, tzinfo=UTC)


def test_due_unknown_paths(policy):
    assert due_instant(None, policy) == (None, "CS_WINDOW_GAP")
    for rows, cause in (
        ([], "CS_WINDOW_GAP"),
        ([_row(), _row(LOAD_ID=7002)], "CS_LOAD_CONFLICT"),
        ([_row(), _row(MBU="other")], "CS_ROW_CONFLICT"),
        ([_row(CS_OP_UNLOAD=None)], "CS_UNLOAD_MISSING"),
    ):
        fact = _one(policy, *rows)
        assert due_instant(fact, policy) == (None, cause)
        assert fact.due_at is fact.due_proxy is None
    fact = _one(policy, _row(CS_OP_LOAD=None))
    assert fact.status == "GAP" and fact.reason == "CS_EARLIEST_MISSING"
    assert fact.earliest_at is None and fact.gate_date == date(2026, 10, 28)
    assert due_instant(fact, policy) == (datetime(2026, 10, 31, 4, tzinfo=UTC), None)
    assert fact.due_at == datetime(2026, 10, 31, 4, tzinfo=UTC)


def test_cs_dates_use_site_zone(policy):
    ctx = _context({}, zone="UTC")
    assert ctx.tz.zone_for("cs_windows").key == "UTC"
    fact = _one(policy, _row(), site=site_timezone(policy))
    assert fact.earliest_at == datetime(2026, 10, 26, 4, tzinfo=UTC)
    assert fact.earliest_at != ctx.tz.instant("cs_windows", "LOAD_TS", "2026-10-26T00:00:00")


def _calendar(policy, *, missing=()):
    from focus.calendar import admit_line_calendars

    rows = [
        {
            "LINE_NUMBER": 1301,
            "LOAD_ID": 7001,
            "IS_ACTIVE": True,
            "CALENDAR_DATE": f"2026-10-{day}",
            "POSITION": pos,
            "DAY_STATUS": status,
        }
        for day, pos, status in (
            (23, None, "WORKING"),
            (24, None, "WEEKEND"),
            (25, None, "NONWORKING"),
            (26, "E", "WORKING"),
            (27, "F", "WORKING"),
            (28, "F", "WORKING"),
            (29, None, "NONWORKING"),
            (30, None, "WORKING"),
        )
        if day not in missing
    ]
    return admit_line_calendars(rows, policy, [1301])


@pytest.mark.parametrize(
    ("basis", "load", "unload"),
    [
        ("CALENDAR_DAY", "2026-10-25", "2026-10-29"),
        ("WORKDAY", "2026-10-23", "2026-10-30"),
    ],
)
def test_anchor_offsets_use_first_position_and_keep_source_dates(policy, basis, load, unload):
    adjusted = _override(
        policy, **{"cs.date_mode": "OFFSET_FROM_REFERENCE", "cs.offset_day_basis": basis}
    )
    calendars = _calendar(policy)
    fact = _one(adjusted, _row(), calendars=calendars)
    assert fact.status == "ADMITTED"
    assert fact.earliest_at == datetime.fromisoformat(load + "T04:00:00Z")
    assert fact.gate_date == date.fromisoformat(unload)
    assert fact.cs_op_load == date(2026, 10, 26) and fact.cs_op_unload == date(2026, 10, 28)
    assert fact.load_offset == -1 and fact.unload_offset == 2
    assert fact.due_at == due_instant(fact, adjusted)[0]


def test_offset_resolution_never_crosses_a_workday_hole(policy):
    adjusted = _override(
        policy, **{"cs.date_mode": "OFFSET_FROM_REFERENCE", "cs.offset_day_basis": "WORKDAY"}
    )
    no_earliest = _one(adjusted, _row(), calendars=_calendar(policy, missing={25}))
    assert no_earliest.reason == "CS_ANCHOR_UNRESOLVED"
    assert no_earliest.earliest_at is None
    assert no_earliest.due_at == datetime(2026, 11, 2, 5, tzinfo=UTC)
    no_unload = _one(adjusted, _row(), calendars=_calendar(policy, missing={29}))
    assert no_unload.status == "ADMITTED"
    assert no_unload.due_at is None
    assert due_instant(no_unload, adjusted) == (None, "CS_ANCHOR_UNRESOLVED")
    missing_ref = _one(adjusted, _row(LOAD_REF_POS="NO"), calendars=_calendar(policy))
    assert missing_ref.reason == "CS_ANCHOR_UNRESOLVED"
    assert missing_ref.due_at == no_earliest.due_at


def test_malformed_capture_fields_cannot_supply_typed_facts(policy):
    with pytest.raises(AdmissionError, match="SOURCE_VALUE_INVALID"):
        _one(policy, _row(LOAD_ID=True))
    fact = _one(
        policy,
        _row(
            CS_OP_LOAD="2026-02-30",
            CS_OP_UNLOAD="not a day",
            LOAD_OFFSET="2",
            LAST_MODIFIED_DT=False,
            MBU=["Wing"],
        ),
    )
    assert fact.reason == "CS_EARLIEST_MISSING"
    assert fact.due_at is fact.load_offset is fact.last_modified is fact.mbu is None
