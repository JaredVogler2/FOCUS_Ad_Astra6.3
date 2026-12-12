"""Clock and money vectors for stage 02, including P02-01 and P02-29."""

from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import ROUND_UP, Decimal, localcontext
from fractions import Fraction
from zoneinfo import ZoneInfo

import pytest

from focus.codec import (
    FloatNotAllowed,
    NaiveDatetimeError,
    NonfiniteNumber,
    canonical_bytes,
    decode_canonical,
)
from focus.money import (
    MoneyError,
    cents_from_decimal_string,
    display_cents,
    display_decimal,
    format_usd,
)
from focus.timebase import (
    EPOCH,
    Interval,
    TimebaseError,
    as_utc,
    ceil_minute,
    from_minute,
    local_to_utc,
    next_local_midnight,
    resolve_local,
    start_of_local_day,
    to_minute,
)

SITE_ZONE = "America/New_York"
SPRING = date(2026, 3, 8)
FALL = date(2026, 11, 1)


def test_naive_datetime_rejected():
    naive = datetime(2026, 1, 1)
    for function in (as_utc, to_minute, ceil_minute, canonical_bytes):
        with pytest.raises(NaiveDatetimeError) as exc:
            function(naive)
        assert exc.value.code == "NAIVE_DATETIME"
    with pytest.raises(NaiveDatetimeError):
        Interval(EPOCH, naive)
    with pytest.raises(NaiveDatetimeError):
        Interval(naive, EPOCH)


def test_interval_half_open():
    window = Interval(EPOCH, from_minute(60))
    adjacent = Interval(window.end, from_minute(90))
    assert EPOCH in window
    assert window.end - timedelta.resolution in window
    assert window.end not in window
    assert window.end in adjacent
    assert not window.overlaps(adjacent)
    assert not adjacent.overlaps(window)
    assert window.overlaps(Interval(from_minute(59), from_minute(61)))
    with pytest.raises(FrozenInstanceError):
        window.end = from_minute(1)
    for end in (EPOCH, from_minute(-1)):
        with pytest.raises(TimebaseError) as exc:
            Interval(EPOCH, end)
        assert exc.value.code == "INTERVAL_EMPTY_OR_REVERSED"


def test_interval_preserves_both_sides_of_a_fold():
    first = datetime(2026, 11, 1, 1, 30, tzinfo=ZoneInfo(SITE_ZONE), fold=0)
    second = first.replace(fold=1)
    window = Interval(first, second)
    assert window.start.tzinfo is window.end.tzinfo is UTC
    assert decode_canonical(canonical_bytes(window), Interval) == window
    assert window.end - window.start == timedelta(hours=1)
    assert first in window and second not in window
    assert ceil_minute(first) == to_minute(first)
    assert ceil_minute(second) - ceil_minute(first) == 60


def test_dst_shift_boundaries():
    spring_s1 = local_to_utc(SPRING, "06:00", SITE_ZONE)
    fall_s1 = local_to_utc(FALL, "06:00", SITE_ZONE)
    assert spring_s1 == datetime(2026, 3, 8, 10, tzinfo=UTC)
    assert fall_s1 == datetime(2026, 11, 1, 11, tzinfo=UTC)
    spring_s3 = local_to_utc(date(2026, 3, 7), "23:00", SITE_ZONE)
    fall_s3 = local_to_utc(date(2026, 10, 31), "23:00", SITE_ZONE)
    assert spring_s1 - spring_s3 == timedelta(hours=6)
    assert fall_s1 - fall_s3 == timedelta(hours=8)
    for day, hours in ((SPRING, 23), (FALL, 25)):
        assert next_local_midnight(day, SITE_ZONE) - start_of_local_day(day, SITE_ZONE) == timedelta(
            hours=hours
        )


def test_clock_gap_and_overlap_return_manifest_rules():
    gap_end = datetime(2026, 3, 8, 7, tzinfo=UTC)
    assert resolve_local(datetime(2026, 3, 8, 2, 30, 42, 123456), SITE_ZONE) == (
        gap_end,
        "SHIFT_FORWARD",
    )
    # The entire local break lies inside the gap and disappears.
    for clock in ("02:00", "02:20", "02:30", "02:59", "03:00"):
        assert local_to_utc(SPRING, clock, SITE_ZONE) == gap_end
    assert resolve_local(datetime(2026, 3, 8, 3), SITE_ZONE) == (gap_end, None)
    assert resolve_local(datetime(2026, 11, 1, 1, 30), SITE_ZONE) == (
        datetime(2026, 11, 1, 5, 30, tzinfo=UTC),
        "FIRST_OCCURRENCE",
    )
    with pytest.raises(TypeError):
        resolve_local(EPOCH, SITE_ZONE)
    with pytest.raises(TypeError):
        resolve_local(datetime(2026, 11, 1), None)


def test_dst_gap_has_no_assumed_hour_length_and_a_bounded_search():
    # Australia's Lord Howe Island moves forward half an hour.
    assert local_to_utc(date(2026, 10, 4), "02:15", "Australia/Lord_Howe") == datetime(
        2026, 10, 3, 15, 30, tzinfo=UTC
    )
    # Samoa skipped a calendar day. Only its last four hours are within the probe limit.
    skipped = date(2011, 12, 30)
    with pytest.raises(TimebaseError, match="DST_GAP_UNRESOLVED"):
        local_to_utc(skipped, "19:59", "Pacific/Apia")
    assert local_to_utc(skipped, "20:00", "Pacific/Apia") == datetime(2011, 12, 30, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    ("unload", "expected"),
    [
        (date(2026, 3, 8), datetime(2026, 3, 11, 4, tzinfo=UTC)),
        (date(2026, 10, 28), datetime(2026, 10, 31, 4, tzinfo=UTC)),
        (date(2026, 10, 30), datetime(2026, 11, 2, 5, tzinfo=UTC)),
    ],
)
def test_due_instant_end_of_local_day(unload, expected):
    assert next_local_midnight(unload + timedelta(days=2), SITE_ZONE) == expected


def test_ceil_minute_floors():
    ten = EPOCH + timedelta(hours=10)
    assert to_minute(ten) == ceil_minute(ten) == 600
    assert from_minute(600) == ten
    for instant in (ten + timedelta(seconds=1), ten + timedelta.resolution):
        assert to_minute(instant) == 600
        assert ceil_minute(instant) == 601
    before = EPOCH - timedelta.resolution
    assert to_minute(before) == -1 and ceil_minute(before) == 0
    for minute in (-123456, -1, 0, 1, 123456):
        instant = from_minute(minute).astimezone(timezone(timedelta(hours=5, minutes=45)))
        assert to_minute(instant) == ceil_minute(instant) == minute
    for value in (True, "1", 0.5):
        with pytest.raises(TypeError):
            from_minute(value)


def test_money_from_decimal_string_is_exact():
    cents = cents_from_decimal_string("58282.43")
    assert type(cents) is Fraction
    assert cents == Fraction(5828243, 1)
    assert cents_from_decimal_string("58282.4300") == cents
    assert cents_from_decimal_string("0.0001") == Fraction(1, 100)
    assert cents_from_decimal_string("0") == 0
    one_minute = cents / 1440
    assert one_minute == Fraction(5828243, 1440)
    assert display_cents(one_minute) == Decimal("4047.39")
    assert format_usd(one_minute) == "$40.47"
    assert format_usd(cents) == "$58,282.43"
    assert format_usd(-cents) == "-$58,282.43"
    assert one_minute * 1440 == cents


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("NaN", "NONFINITE_NUMBER"),
        ("-Infinity", "NONFINITE_NUMBER"),
        ("1.00001", "INVALID_MONEY"),
        ("1,000", "INVALID_MONEY"),
        (" 1.00 ", "INVALID_MONEY"),
        ("1e3", "INVALID_MONEY"),
        ("", "INVALID_MONEY"),
        ("1000000000000000.00", "MONEY_OUT_OF_RANGE"),
        (0.1, "FLOAT_NOT_ALLOWED"),
    ],
)
def test_invalid_money_is_never_a_known_zero(raw, code):
    with pytest.raises((MoneyError, FloatNotAllowed, NonfiniteNumber)) as exc:
        cents_from_decimal_string(raw)
    assert exc.value.code == code


def test_exact_helpers_do_not_accept_floats_or_treat_missing_as_zero():
    for function in (display_cents, display_decimal, format_usd):
        with pytest.raises(FloatNotAllowed, match="FLOAT_NOT_ALLOWED"):
            function(0.25)
        for value in (None, True, "0"):
            with pytest.raises(TypeError):
                function(value)
    with pytest.raises(MoneyError, match="DISPLAY_OUT_OF_RANGE"):
        display_cents(10**17)


def test_display_is_half_even_and_independent_of_decimal_context():
    with localcontext() as ctx:
        ctx.prec = 3
        ctx.rounding = ROUND_UP
        assert display_cents(Fraction(1, 8)) == Decimal("0.12")
        assert display_cents(Fraction(-3, 8)) == Decimal("-0.38")
        assert display_decimal(Fraction(1, 128)) == Decimal("0.007812")
        assert display_cents(1).as_tuple().exponent == -2
        assert display_decimal(1).as_tuple().exponent == -6
        assert format_usd(Fraction(201, 2)) == "$1.00"
        assert format_usd(Fraction(203, 2)) == "$1.02"
        assert format_usd(250, whole_dollars=True) == "$2"
        assert format_usd(-350, whole_dollars=True) == "-$4"
        # Avoid double rounding a number just above the halfway mark.
        almost = Fraction(201, 2) + Fraction(1, 10**50)
        assert display_cents(almost) == Decimal("100.50")
        assert format_usd(almost) == "$1.01"
        largest = cents_from_decimal_string("999999999999999.9999")
        assert display_cents(largest) == Decimal("99999999999999999.99")
