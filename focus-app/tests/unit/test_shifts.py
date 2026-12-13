"""Physical-time shift geometry, placement and calendar authority (A21–22, A227–228)."""

import ast
from dataclasses import replace
from datetime import date, datetime
from itertools import pairwise
from pathlib import Path

import pytest

from focus.calendar import (
    Shift,
    ShiftPolicy,
    build_shift,
    local_date_of,
    parse_shift_id,
    shift_containing,
    shift_local_minute,
    shifts_between,
)
from focus.codec import canonical_bytes, decode_canonical
from focus.config import load_settings
from focus.policy import PolicyError, load_policy_set
from focus.timebase import to_minute

DAY = date(2026, 10, 26)
FALL = date(2026, 10, 31)
SPRING = date(2026, 3, 7)


@pytest.fixture(scope="module")
def policy():
    return ShiftPolicy.from_policy(load_policy_set(load_settings({})).planning)


def utc(day, wall):
    return to_minute(datetime.fromisoformat(f"2026-{day}T{wall}Z"))


@pytest.mark.parametrize(
    "day,number,start,end,wall,cap,cutoff",
    [
        (DAY, 1, ("10-26", "10:00"), ("10-26", "18:30"), 510, 430, ("10-26", "17:45")),
        (DAY, 2, ("10-26", "18:30"), ("10-27", "03:00"), 510, 430, ("10-27", "02:15")),
        (DAY, 3, ("10-27", "03:00"), ("10-27", "10:00"), 420, 340, ("10-27", "09:15")),
        (date(2026, 11, 1), 1, ("11-01", "11:00"), ("11-01", "19:30"), 510, 430, ("11-01", "18:45")),
    ],
)
def test_shift_vectors_normal_day(policy, day, number, start, end, wall, cap, cutoff):
    shift = build_shift(day, number, policy, "DEMO")
    assert (shift.start, shift.end) == (utc(*start), utc(*end))
    assert shift.end - shift.start == wall
    assert shift.nominal_regular == shift.open_minutes == shift.regular_cap == cap
    assert shift.cutoff_coord == cap - 30
    assert shift.latest_start() == shift.cutoff_instant == utc(*cutoff)
    assert not shift.dst_adjusted
    assert shift.ot_windows == ((shift.end, shift.end + 60),)
    assert shift.maximum_ot_minutes == 60
    assert decode_canonical(canonical_bytes(shift), Shift) == shift
    assert build_shift(day, number, policy, "DEMO") is shift


def test_protected_windows_and_coordinates(policy):
    shift = build_shift(DAY, 1, policy, "DEMO")
    assert shift.protected_windows == tuple(
        (utc("10-26", a), utc("10-26", b), kind)
        for a, b, kind in (
            ("10:00", "10:15", "PRE"),
            ("13:00", "13:20", "BREAK"),
            ("15:00", "15:30", "LUNCH"),
            ("18:15", "18:30", "POST"),
        )
    )
    assert shift.next_open(shift.start - 5) == shift.start + 15
    assert shift.next_open(shift.end - 15) is None
    for t in range(shift.start - 1, shift.end + 61):
        opened = shift.start <= t < shift.end and not any(
            a <= t < b for a, b, _ in shift.protected_windows
        )
        assert shift.in_regular_window(t) == opened
        assert shift.coord(t + 1) - shift.coord(t) == int(opened)
        assert shift.valid_start(t) == (opened and t <= shift.latest_start())
    assert shift.coord(shift.start - 10) == 0
    assert shift.coord(shift.end + 60) == shift.open_minutes


def test_dst_fall_back_and_spring_forward(policy):
    fall = build_shift(FALL, 3, policy, "DEMO")
    spring = build_shift(SPRING, 3, policy, "DEMO")
    assert (fall.start, fall.end) == (utc("11-01", "03:00"), utc("11-01", "11:00"))
    assert (spring.start, spring.end) == (utc("03-08", "04:00"), utc("03-08", "10:00"))
    for shift, elapsed, opened, cap, local, utc_day in (
        (fall, 480, 400, 340, "04:15", "11-01"),
        (spring, 360, 300, 300, "05:15", "03-08"),
    ):
        assert shift.dst_adjusted
        assert (shift.end - shift.start, shift.open_minutes, shift.regular_cap) == (
            elapsed,
            opened,
            cap,
        )
        assert shift.cutoff_coord == cap - 30
        assert shift.latest_start() == utc(utc_day, "09:15")
        assert shift.latest_start() == shift_local_minute(shift.start_date, 3, local, policy, "DEMO")
        assert shift.valid_start(shift.latest_start()) and not shift.valid_start(
            shift.latest_start() + 1
        )
        assert shift.advance(shift.start + 15, cap + 1) is None
        assert shift.advance(shift.start + 15, cap) is not None
    assert "BREAK" not in {kind for _, _, kind in spring.protected_windows}
    assert shift_local_minute(SPRING, 3, "02:15", policy, "DEMO") == utc("03-08", "07:00")
    assert shift_local_minute(FALL, 3, "01:15", policy, "DEMO") == utc("11-01", "05:15")
    assert shift_containing(utc("11-01", "06:15"), policy, "DEMO") is fall


def test_cutoff_equality_allowed_plus_one_rejected(policy):
    for ot_minutes in (0, 60):
        variant = replace(policy, ot_window=("WALL_END", ot_minutes))
        shift = build_shift(DAY, 1, variant, "DEMO")
        for clock, coord, allowed in (
            ("13:44", 399, True),
            ("13:45", 400, True),
            ("13:46", 401, False),
        ):
            minute = shift_local_minute(DAY, 1, clock, variant, "DEMO")
            assert shift.coord(minute) == coord
            assert shift.valid_start(minute) is allowed
        assert not shift.valid_start(utc("10-26", "13:00"))
        assert not shift.valid_start(shift.end)


def test_cutoff_exactly_at_break_maps_to_reopening(policy):
    # The first 165 minutes of work end just as the break begins.
    variant = replace(policy, no_start_buffer=430 - 165)
    shift = build_shift(DAY, 1, variant, "DEMO")
    assert shift.coord(utc("10-26", "13:00")) == shift.cutoff_coord == 165
    assert shift.latest_start() == utc("10-26", "13:20")
    assert shift.valid_start(shift.latest_start())


def test_advance_respects_breaks_and_ot(policy):
    shift = build_shift(DAY, 1, policy, "DEMO")
    start = shift_local_minute(DAY, 1, "08:20", policy, "DEMO")
    end = shift_local_minute(DAY, 1, "10:40", policy, "DEMO")
    assert shift.advance(start, 120) == (
        end,
        ((start, utc("10-26", "13:00"), False), (utc("10-26", "13:20"), end, False)),
    )
    late = shift_local_minute(DAY, 1, "14:00", policy, "DEMO")
    assert not shift.valid_start(late)
    assert shift.advance(late, 40) is None
    assert shift.advance(late, 40, ot_allowed=24) is None
    assert shift.advance(late, 40, ot_allowed=30) == (
        shift.end + 25,
        ((late, shift.end - 15, False), (shift.end, shift.end + 25, True)),
    )
    assert shift.advance(late, 76, ot_allowed=100) is None
    assert shift.advance(shift.start, 20) is None
    assert shift.advance(shift.start + 15, 490, ot_allowed=60)[0] == shift.end + 60
    assert shift.advance(shift.start + 15, 491, ot_allowed=60) is None


def test_contiguous_free_never_bridges_protected_time(policy):
    shift = build_shift(DAY, 1, policy, "DEMO")
    t = utc("10-26", "12:45")
    assert shift.contiguous_free(t, 15, False) == t
    assert shift.contiguous_free(t, 16, False) == utc("10-26", "13:20")
    assert shift.contiguous_free(shift.end - 25, 11, False) is None
    assert shift.contiguous_free(shift.end - 25, 11, True) == shift.end
    assert shift.contiguous_free(shift.end, 61, True) is None


def test_shift_id_and_label(policy):
    shift = build_shift(DAY, 3, policy, "DEMO")
    assert shift.id == "DEMO:2026-10-26:S3"
    assert parse_shift_id(shift.id) == ("DEMO", DAY, 3)
    after_midnight = shift_local_minute(DAY, 3, "02:00", policy, "DEMO")
    assert local_date_of(after_midnight, policy) == date(2026, 10, 27)
    assert shift_containing(after_midnight, policy, "DEMO") is shift
    assert shift_containing(shift.start, policy, "DEMO") is shift
    assert shift_containing(shift.end, policy, "DEMO").id == "DEMO:2026-10-27:S1"
    for invalid in ("DEMO:2026-10-26:S4", ":2026-10-26:S3", "DEMO:20261026:S3", "DEMO"):
        with pytest.raises(ValueError):
            parse_shift_id(invalid)
    with pytest.raises(ValueError):
        build_shift(DAY, True, policy, "DEMO")


def test_shifts_between_includes_both_dates_and_handles_dst(policy):
    shifts = shifts_between(FALL, date(2026, 11, 1), policy, "DEMO")
    assert [s.number for s in shifts] == [1, 2, 3, 1, 2, 3]
    assert all(a.end == b.start for a, b in pairwise(shifts))
    assert shifts[-1].end - shifts[0].start == 49 * 60
    assert shifts_between(FALL, SPRING, policy, "DEMO") == []


def test_policy_cache_isolated_and_unsupported_rules_rejected(policy):
    normal = build_shift(DAY, 1, policy, "DEMO")
    changed = replace(policy, regular_minutes={**policy.regular_minutes, 1: 425})
    assert build_shift(DAY, 1, changed, "DEMO").regular_cap == 425
    assert normal.regular_cap == 430
    with pytest.raises(TypeError):
        policy.start_local[1] = None
    with pytest.raises(PolicyError):
        replace(policy, ambiguous_local_time="SECOND_OCCURRENCE")
    with pytest.raises(PolicyError):
        replace(policy, ot_window=("SHIFT_START", 60))


def test_one_calendar_authority():
    root = Path(__file__).resolve().parents[2] / "focus"
    for path in root.rglob("*.py"):
        if path == root / "calendar.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                assert node.name not in {"build_shift", "_instant_of_coord", "admit_line_calendars"}, (
                    path
                )
            if isinstance(node, ast.Call):
                name = getattr(node.func, "id", getattr(node.func, "attr", ""))
                assert name != "Shift", path
                if name == "timedelta" and path.relative_to(root).parts[0] in {"engine", "validation"}:
                    assert "minutes" not in {kw.arg for kw in node.keywords}, path
