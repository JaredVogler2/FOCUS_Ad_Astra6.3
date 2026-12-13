"""Source contract examples from §2.4, §2.5 and prompt 05 §6.6–6.7."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, localcontext
from hashlib import sha256
from uuid import UUID

import pytest

from focus.data.registry import REGISTRY
from focus.data.source_values import RowHasher, SourceValueError, canonical_row, canonical_value
from focus.data.sourcetime import (
    SourceTimeError,
    SourceTimezonePolicyInvalid,
    TimezonePolicy,
    parse_datetime,
)

SITE = "America/New_York"
MASTER = "master_task_list"


def test_timezone_map_invalid_name():
    with pytest.raises(SourceTimezonePolicyInvalid) as bad:
        TimezonePolicy.from_settings('{"*":"UTC","unread":"Mars/Olympus"}', SITE)
    assert bad.value.code == "SOURCE_TIMEZONE_POLICY_INVALID"
    assert bad.value.entry == "unread"
    # Every entry is checked, even when overridden by the explicit dataset rule.
    for site, fixture in (("UTC", "Mars/Olympus"), ("../zone", "UTC")):
        with pytest.raises(SourceTimezonePolicyInvalid):
            TimezonePolicy.from_settings({"*": "UTC"}, site, fixture)


@pytest.mark.parametrize(
    "bad", ["[]", "null", '{" ":"UTC"}', '{"*":0}', '{"*":"UTC","*":"UTC"}', '{"*":']
)
def test_malformed_map(bad):
    with pytest.raises(SourceTimezonePolicyInvalid):
        TimezonePolicy.from_settings(bad, SITE)


def test_utc_by_name_explicit_offset_and_dataset_overrides():
    naive = datetime(2026, 10, 26, 6)
    expected = datetime(2026, 10, 26, 6, tzinfo=UTC)
    receipt = TimezonePolicy.from_settings(None, SITE, SITE)
    assert receipt.instant(MASTER, "FIRST_AVAILABLE", naive) == expected + timedelta(hours=4)
    live = TimezonePolicy.from_settings({"*": "UTC", "labor_shift": "America/Chicago"}, SITE, SITE)
    assert live.instant(MASTER, "FIRST_AVAILABLE", "2026-10-26 06:00:00") == expected
    assert live.instant("labor_shift", "LOAD_TS", naive) == expected + timedelta(hours=5)
    missing = TimezonePolicy.from_settings(None, SITE)
    assert missing.zone_for(MASTER) is None
    with pytest.raises(SourceTimeError, match="SOURCE_TIMEZONE_POLICY_MISSING"):
        missing.instant(MASTER, "LOAD_TIMESTAMP", naive)
    for name in ("AS_OF_UTC", "ObservedAtUtc"):
        assert missing.instant(MASTER, name, naive) == expected
        assert receipt.instant(MASTER, name, naive) == expected
        assert live.instant(MASTER, name, "2026-10-26T08:00:00+02:00") == expected
    assert missing.instant(MASTER, "FIRST_AVAILABLE", "2026-10-26T06:00:00Z") == expected


def test_date_only_columns_are_site_local():
    clocks = TimezonePolicy.from_settings('{"*":"UTC"}', SITE)
    assert clocks.site_midnight(date(2026, 10, 26)) == datetime(2026, 10, 26, 4, tzinfo=UTC)
    assert clocks.site_end_of_date(date(2026, 10, 27)) == datetime(2026, 10, 28, 4, tzinfo=UTC)
    unload = date(2026, 10, 28)
    assert clocks.site_end_of_date(unload + timedelta(days=2)) == datetime(2026, 10, 31, 4, tzinfo=UTC)
    for day, hours in ((date(2026, 3, 8), 23), (date(2026, 11, 1), 25)):
        assert clocks.site_end_of_date(day) - clocks.site_midnight(day) == timedelta(hours=hours)
    with pytest.raises(SourceTimeError):
        clocks.site_midnight(datetime(2026, 10, 26))


def test_dst_counters():
    policy = TimezonePolicy.from_settings(None, SITE, SITE)
    assert policy.instant(MASTER, "FIRST_AVAILABLE", "2026-03-08T02:30:57.901") == datetime(
        2026, 3, 8, 7, tzinfo=UTC
    )
    first = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    assert policy.instant(MASTER, "ACT_START", "2026-11-01T01:30:00") == first
    assert policy.instant(MASTER, "ACT_START", "2026-11-01T01:30:00-05:00") == first + timedelta(
        hours=1
    )
    before = policy.counter.snapshot()
    assert before == {MASTER: {"SHIFT_FORWARD": 1, "FIRST_OCCURRENCE": 1}}
    policy.instant("labor_shift", "LOAD_TS", datetime(2026, 3, 8, 2))
    assert "labor_shift" not in before
    assert policy.counter.snapshot()["labor_shift"] == {"SHIFT_FORWARD": 1, "FIRST_OCCURRENCE": 0}
    apia = TimezonePolicy.from_settings({"*": "Pacific/Apia"}, SITE)
    with pytest.raises(SourceTimeError, match="DST_GAP_UNRESOLVED"):
        apia.instant(MASTER, "LOAD_TS", "2011-12-30T10:00:00")


@pytest.mark.parametrize(
    "bad",
    [
        "2026-01-02",
        "2026-02-29T10:00:00",
        "2026-03-02T01:00:01.1234567",
        "2026-01-01T06:00:00+06:60",
        "20260101T060000",
        "2026-01-01T06:00:00Z ",
        date(2026, 1, 2),
    ],
)
def test_datetime_parser_never_truncates_or_guesses(bad):
    with pytest.raises(SourceTimeError, match="BAD_SOURCE_DATETIME"):
        parse_datetime(bad)


def _master():
    row = dict.fromkeys(REGISTRY[MASTER].projection)
    row.update(
        SHOP_ORDER_IDENTIFIER="A2 ",
        LINE_NUMBER=1301,
        SHOP_ORDER_STATUS="COMPLETE ",
        LOAD_TIMESTAMP="2026-10-26T06:00:00",
    )
    return row


def test_strict_boolean():
    spec = REGISTRY[MASTER]
    row, issues = canonical_row(spec, dict(_master(), IS_REWORK="0"), ordinal=17)
    assert row["IS_REWORK"] == "0" and row["SHOP_ORDER_STATUS"] == "COMPLETE "
    (issue,) = issues
    assert (issue.dataset, issue.ordinal, issue.column, issue.code, issue.reason) == (
        MASTER,
        17,
        "IS_REWORK",
        "BAD_BOOLEAN",
        "SOURCE_ROW_INVALID",
    )
    calendar = REGISTRY["cday_op_plan"]
    raw = (1301, None, "2026-10-26", None, None, "2026-10-25", 1, "2026-10-26T06:00:00", "false")
    _, (issue,) = canonical_row(calendar, raw)
    assert (issue.column, issue.code, issue.fatal) == ("IS_ACTIVE", "BAD_BOOLEAN", False)
    assert canonical_value("bit", False) is False
    assert canonical_value("bit", True) is True


def test_bad_key_of_required_dataset_only_is_fatal():
    row, issues = canonical_row(
        REGISTRY[MASTER], dict(_master(), LINE_NUMBER="1301", FIRST_AVAILABLE="bad")
    )
    assert row["SHOP_ORDER_IDENTIFIER"] == "A2 "
    assert [(i.column, i.code, i.reason) for i in issues] == [
        ("LINE_NUMBER", "BAD_INTEGER", "SOURCE_VALUE_INVALID"),
        ("FIRST_AVAILABLE", "BAD_SOURCE_DATETIME", "SOURCE_ROW_INVALID"),
    ]
    _, (issue,) = canonical_row(
        REGISTRY["work_progress"], ("1301", "A2", 12, 58, "2026-10-26T08:00:00Z", None)
    )
    assert issue.code == "BAD_INTEGER" and not issue.fatal


@pytest.mark.parametrize(
    ("sql_type", "value", "code"),
    [
        ("tinyint", -1, "BAD_INTEGER"),
        ("smallint", 32768, "BAD_INTEGER"),
        ("int", True, "BAD_INTEGER"),
        ("bigint", 2**63, "BAD_INTEGER"),
        ("bit", 1, "BAD_BOOLEAN"),
        ("date", "20261026", "BAD_SOURCE_DATE"),
        ("date", "2026-02-29", "BAD_SOURCE_DATE"),
        ("datetime2(3)", "2026-10-26T10:00:00.1234", "BAD_SOURCE_DATETIME"),
        ("datetimeoffset(6)", "2026-10-26T10:00:00", "BAD_SOURCE_DATETIME"),
        ("decimal(19,4)", "12,5", "BAD_DECIMAL"),
        ("decimal(19,4)", 0.1, "BAD_DECIMAL"),
        ("decimal(19,4)", Decimal("NaN"), "BAD_DECIMAL"),
        ("decimal(5,2)", "1000.00", "BAD_DECIMAL"),
        ("decimal(5,2)", "99.001", "BAD_DECIMAL"),
        ("nvarchar(1)", "🛩", "BAD_TEXT"),
        ("uniqueidentifier", "no", "BAD_UUID"),
        ("int", None, "NULL_NOT_ALLOWED"),
    ],
)
def test_invalid_source_values(sql_type, value, code):
    with pytest.raises(SourceValueError, match=code):
        canonical_value(sql_type, value, False)


def test_exact_projection_types():
    with localcontext() as ctx:
        ctx.prec = 3
        assert canonical_value("decimal(19,4)", Decimal("84372.0700")) == "84372.0700"
        assert canonical_value("decimal(19,4)", "84372.0700") == "84372.0700"
    assert canonical_value("nvarchar(2)", "é ") == "é "
    assert canonical_value("date", date(2026, 10, 26)) == "2026-10-26"
    assert canonical_value("int", None) is None
    assert canonical_value("varbinary(max)", b"\xff\x00") == "/wA="
    key = UUID("b013a478-c394-4b79-8cb2-b39d87ffdd87")
    assert (
        canonical_value("uniqueidentifier", str(key).upper())
        == canonical_value("uniqueidentifier", key)
        == str(key)
    )
    source = "2026-10-26T06:00:00.123456-04:00"
    assert canonical_value("datetimeoffset(6)", source) == source
    assert canonical_value("datetime2(3)", datetime(2026, 10, 26, 6)) == "2026-10-26T06:00:00.000"


def test_capture_preserves_source_times_and_utc_cutoff_precision():
    spec = REGISTRY["work_progress"]
    driver = (1301, "A2 ", 12, 58, datetime(2026, 10, 26, 10, 0, 0, 100), "é")
    fixture = dict(zip(spec.projection, driver, strict=True))
    fixture["AS_OF_UTC"] = "2026-10-26T06:00:00.000100-04:00"
    row, errors = canonical_row(spec, driver)
    assert not errors
    assert canonical_row(spec, fixture) == (row, ())
    assert tuple(row) == spec.projection
    assert row["AS_OF_UTC"] == "2026-10-26T10:00:00.000100"
    assert row["SOI"] == "A2 "
    wall, errors = canonical_row(REGISTRY[MASTER], _master())
    assert not errors and wall["LOAD_TIMESTAMP"] == "2026-10-26T06:00:00.000"
    with pytest.raises(SourceValueError, match="SCHEMA_DRIFT"):
        canonical_row(spec, driver[:-1])


def test_row_hasher_streams_sorted_object_keys_and_preserves_order_and_duplicates():
    h = RowHasher(("z", "a"))
    assert h.hexdigest() == sha256(b"").hexdigest()
    row = {"z": "é ", "a": 1}
    assert h.add(row) is row
    h.add({"a": 1, "z": "é "})
    h.add({"a": 0, "z": None})
    expected = ('{"a":1,"z":"é "}\n' * 2 + '{"a":0,"z":null}\n').encode()
    assert h.hexdigest() == sha256(expected).hexdigest()
    with pytest.raises(SourceValueError, match="SCHEMA_DRIFT"):
        h.add({"a": None})


def test_driver_subclass_does_not_escape_to_domain_records():
    class DriverTimestamp(datetime):
        pass

    data = DriverTimestamp(2026, 10, 26, 10, 0, 0, 123456)
    utc = TimezonePolicy.from_settings(None, SITE).instant("work_progress", "AS_OF_UTC", data)
    assert type(utc) is datetime and utc == datetime(2026, 10, 26, 10, 0, 0, 123456, tzinfo=UTC)


def test_invalid_economic_rate_preserves_original_text_for_quarantine():
    spec = REGISTRY["econ_term"]
    row = dict.fromkeys(spec.projection)
    row.update(DailyRate="12,5")
    stored, issues = canonical_row(spec, row, 9)
    (issue,) = [i for i in issues if i.column == "DailyRate"]
    assert (issue.code, issue.reason, issue.ordinal) == ("BAD_DECIMAL", "SOURCE_ROW_INVALID", 9)
    assert stored["DailyRate"] == "12,5"
