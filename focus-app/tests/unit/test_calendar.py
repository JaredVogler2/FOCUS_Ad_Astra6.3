"""Calendar generations, same-line overnight evidence and coverage (A19–A21, A88)."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import permutations
from pathlib import Path
from random import Random

import pytest

from focus.calendar import (
    CalendarService,
    ShiftPolicy,
    admit_line_calendars,
    build_shift,
    coverage_gaps,
    horizon_dates,
    shifts_between,
)
from focus.codec import content_sha256
from focus.data.datasets import FixtureDatasetReader
from focus.data.registry import REGISTRY
from focus.data.snapshot_builder import AdmissionError
from focus.policy import PolicyError, load_policy
from focus.timebase import from_minute, to_minute

ROOT = Path(__file__).resolve().parents[2]
SITE = "DEMO"
LINES = range(1301, 1307)
CUT = datetime(2026, 10, 26, 9, 40, tzinfo=UTC)
FIRST = date(2026, 10, 24)
LAST = date(2026, 11, 15)
DAY = timedelta(days=1)


@pytest.fixture(scope="module")
def policy():
    return load_policy(ROOT, "rebuild-v1")


@pytest.fixture(scope="module")
def shifts(policy):
    return ShiftPolicy.from_policy(policy)


@pytest.fixture(scope="module")
def rows():
    capture = FixtureDatasetReader().capture(
        REGISTRY["cday_op_plan"], ROOT / "fixtures/inputs/manufacturing_demo", CUT
    )
    assert capture.status == "ROWS" and not capture.errors
    return capture.rows


@pytest.fixture(scope="module")
def demo(rows, policy, shifts):
    return CalendarService(admit_line_calendars(rows, policy, LINES), shifts, SITE)


def _row(line=1301, day=FIRST, status="WORKING", **extra):
    return {
        "LINE_NUMBER": line,
        "CALENDAR_DATE": day,
        "LOAD_ID": 7001,
        "IS_ACTIVE": True,
        "DAY_STATUS": status,
        "POSITION": "744",
        "LAST_MODIFIED_DT": FIRST.isoformat(),
        **extra,
    }


def _policy(policy, key, value):
    return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=value)})


def test_line_calendar_wins_over_weekday(demo, shifts):
    for line in LINES:
        cal = demo.calendars[line]
        assert cal.status == "ADMITTED" and cal.load_id == 7001
        assert len(cal.days) == 23 and not cal.holes and not cal.conflict_days
        assert cal.revision == content_sha256([(d.day, d.status, 7001) for d in cal.days])[:16]
        assert cal.days[0].last_modified is not None
        assert demo.bounds(line) == (FIRST, LAST)
        for number in (1, 2):
            assert demo.eligible(line, build_shift(FIRST, number, shifts, SITE)).status == "allowed"
            holiday = build_shift(date(2026, 11, 2), number, shifts, SITE)
            assert demo.eligible(line, holiday).status == "denied"
            assert demo.eligible(line, holiday).code == "NONWORKING_DAY"


def test_hole_and_out_of_bounds_block_never_fallback(rows, policy, shifts):
    day = date(2026, 10, 26)
    source = (
        r for r in rows if not (r["LINE_NUMBER"] == 1302 and r["CALENDAR_DATE"] == day.isoformat())
    )
    cals = admit_line_calendars(source, policy, [1302, 1301, 1301])
    assert list(cals) == [1301, 1302]
    assert cals[1302].holes == (day,) and cals[1302].reasons == ("CALENDAR_HOLES",)
    assert cals[1301].revision != cals[1302].revision
    svc = CalendarService(cals, shifts, SITE)
    assert horizon_dates(cals) == svc.bounds(1302) == (FIRST, LAST)
    for missing in (FIRST - DAY, day, LAST + DAY):
        assert svc.day_status(1302, missing) is None
        for number in (1, 2, 3):
            decision = svc.eligible(1302, build_shift(missing, number, shifts, SITE))
            assert (decision.status, decision.code) == ("unknown", "CALENDAR_DATE_UNKNOWN")
    sunday = build_shift(day - DAY, 3, shifts, SITE)
    assert svc.eligible(1302, sunday).code == "S3_NEXT_DAY_UNKNOWN"
    assert svc.eligible(1301, sunday).code == "S3_EXCEPTION"
    assert svc.day_status(1301, day) == "WORKING"


def test_generation_conflict_and_selector(policy, shifts):
    rows = [_row(day=FIRST + DAY), _row(status="NONWORKING", LOAD_ID=7002), _row(1302)]
    strict = admit_line_calendars(rows, policy, [1301, 1303])
    assert strict[1301].status == "CONFLICT" and strict[1301].reasons == (
        "CALENDAR_GENERATION_CONFLICT",
    )
    assert strict[1303].status == "MISSING" and strict[1303].reasons == ("CALENDAR_MISSING",)
    assert horizon_dates(strict) is horizon_dates({}) is None
    svc = CalendarService(strict, shifts, SITE)
    for line in (1301, 1302, 1303):
        assert svc.bounds(line) is svc.day_status(line, FIRST) is svc.last_eligible_end(line, 0) is None
        assert svc.line_shifts(line, 0) == []
        decision = svc.eligible(line, build_shift(FIRST, 1, shifts, SITE))
        assert decision.code == ("CALENDAR_CONFLICT" if line == 1301 else "CALENDAR_MISSING")
        assert decision.status == "unknown"
    selected = _policy(policy, "calendar.generation_selector", "MAX_LOAD_ID")
    cals = admit_line_calendars(rows, selected, [1301, 1302])
    assert cals[1301].load_id == 7002 and cals[1301].reasons == ("GENERATION_SELECTED_BY_POLICY",)
    assert cals[1302].load_id == 7001 and not cals[1302].reasons
    assert horizon_dates(cals) == (FIRST, FIRST)
    assert (
        CalendarService(cals, shifts, SITE).eligible(1301, build_shift(FIRST, 3, shifts, SITE)).code
        == "S3_NEXT_DAY_UNKNOWN"
    )
    assert cals[1301].revision != cals[1302].revision
    with pytest.raises(PolicyError):
        admit_line_calendars(rows, _policy(policy, "calendar.extend_horizon", True), [1301])
    with pytest.raises(PolicyError):
        admit_line_calendars(rows, _policy(policy, "calendar.generation_selector", "FIRST_ROW"), [1301])


@pytest.mark.parametrize(
    ("day", "number", "status", "code"),
    [
        ("2026-10-24", 1, "allowed", "WORKDAY"),
        ("2026-10-25", 3, "allowed", "S3_EXCEPTION"),
        ("2026-10-25", 1, "denied", "NONWORKING_DAY"),
        ("2026-10-25", 2, "denied", "NONWORKING_DAY"),
        ("2026-11-02", 3, "allowed", "S3_EXCEPTION"),
        ("2026-10-31", 3, "denied", "S3_NONWORKING"),
        ("2026-11-15", 3, "unknown", "S3_NEXT_DAY_UNKNOWN"),
        ("2026-11-16", 3, "unknown", "CALENDAR_DATE_UNKNOWN"),
    ],
)
def test_s3_exception_matrix(demo, shifts, day, number, status, code):
    decision = demo.eligible(1301, build_shift(date.fromisoformat(day), number, shifts, SITE))
    assert (decision.status, decision.code) == (status, code)


def test_working_day_s3_allowed_when_next_day_nonworking(demo, shifts):
    assert demo.day_status(1301, FIRST + DAY) == "NONWORKING"
    decision = demo.eligible(1301, build_shift(FIRST, 3, shifts, SITE))
    assert (decision.status, decision.code) == ("allowed", "WORKDAY")


def test_conflict_days_duplicates_and_raw_evidence_preserved(policy, shifts):
    rows = [_row(), _row(status="WEEKEND", POSITION="744 "), _row(LAST_MODIFIED_DT="2026-10-30")]
    first = admit_line_calendars(rows, policy, [1301])[1301]
    assert first.status == "ADMITTED" and first.reasons == ("CALENDAR_DAY_CONFLICT",)
    assert first.conflict_days == (FIRST,) and first.holes == ()
    (conflict,) = first.days
    assert conflict.status == "UNKNOWN" and conflict.raw_status is None and conflict.position is None
    assert conflict.last_modified == date(2026, 10, 30)
    assert CalendarService({1301: first}, shifts, SITE).day_status(1301, FIRST) is None
    assert all(
        admit_line_calendars(order, policy, [1301])[1301] == first for order in permutations(rows)
    )
    repeats = admit_line_calendars([_row(), _row()], policy, [1301])[1301]
    assert len(repeats.days) == 1 and not repeats.conflict_days and repeats.days[0].position == "744"
    assert first.revision != repeats.revision


@pytest.mark.parametrize("raw_status", [None, "??", "working", "WORKING "])
def test_unrecognized_status_is_unusable_even_before_known_working_day(policy, shifts, raw_status):
    calendars = admit_line_calendars([_row(status=raw_status), _row(day=FIRST + DAY)], policy, [1301])
    row = calendars[1301].days[0]
    assert row.status == "UNKNOWN" and row.raw_status == raw_status
    service = CalendarService(calendars, shifts, SITE)
    assert service.day_status(1301, FIRST) is None
    assert service.eligible(1301, build_shift(FIRST, 3, shifts, SITE)).code == "CALENDAR_DATE_UNKNOWN"


def test_only_boolean_true_activates_a_row(policy):
    inactive = [_row(IS_ACTIVE=value, LOAD_ID=7002) for value in (None, False, "false", "0", "1", 1, 0)]
    assert admit_line_calendars(inactive, policy, [1301])[1301].status == "MISSING"
    assert admit_line_calendars([*inactive, _row()], policy, [1301])[1301].load_id == 7001
    for bad in ({"LOAD_ID": True}, {"LINE_NUMBER": "1301"}, {"CALENDAR_DATE": "2026-13-01"}):
        with pytest.raises(AdmissionError, match="SOURCE_VALUE_INVALID"):
            admit_line_calendars([_row(**bad)], policy, [1301])


def test_calendar_coverage_gaps(policy, shifts):
    rows = [_row(), _row(1302, day=FIRST - DAY), _row(1303, status="NONWORKING"), _row(1305)]
    calendars = admit_line_calendars(rows, policy, LINES)
    svc = CalendarService(calendars, shifts, SITE)
    shift = build_shift(FIRST, 3, shifts, SITE)
    last = shift.ot_windows[-1][1]
    assert svc.last_eligible_end(1301, last - 1) == last
    assert svc.last_eligible_end(1301, last) is None
    due = from_minute(last)

    def coverage(deadline, cutoff):
        return coverage_gaps(
            calendars,
            {1301: deadline, 1305: deadline},
            [1304, 1303, 1302, 1301, 1301],
            cutoff,
            shifts,
            SITE,
        )

    gaps = coverage(due, shift.end)
    assert [(g.line, g.code, g.effect) for g in gaps] == [
        (1301, "CALENDAR_ENDS_BEFORE_DUE", "INFO"),
        (1302, "CALENDAR_NO_DAYS_LEFT", "BLOCKS_ALL_PLANS"),
        (1303, "CALENDAR_NO_DAYS_LEFT", "BLOCKS_ALL_PLANS"),
    ]
    assert all(g.scope == "LINE" and g.dataset == "cday_op_plan" for g in gaps)
    assert [g.line for g in coverage(due - timedelta(minutes=1), shift.end)] == [1302, 1303]
    assert [g.line for g in coverage(None, shift.end)] == [1302, 1303]
    assert coverage(due, last)[0].code == "CALENDAR_NO_DAYS_LEFT"
    assert horizon_dates(calendars) == (FIRST - DAY, FIRST)


def test_line_shift_overlap_includes_carry_in_and_overtime(demo, shifts):
    # The active shift at 05:40 Monday began on a nonworking Sunday.
    cut = to_minute(CUT)
    prior = build_shift(FIRST + DAY, 3, shifts, SITE)
    first = build_shift(FIRST + 2 * DAY, 1, shifts, SITE)
    assert demo.line_shifts(1301, cut, first.start) == [prior]
    assert demo.line_shifts(1301, first.start, first.start + 1) == [prior, first]
    assert demo.line_shifts(1301, prior.ot_windows[-1][1], first.end) == [first]
    assert demo.line_shifts(1301, cut, cut) == []
    assert demo.line_shifts(1301, cut, cut - 1) == []
    without_ot = CalendarService(demo.calendars, replace(shifts, ot_window=("WALL_END", 0)), SITE)
    assert [s.id for s in without_ot.line_shifts(1301, first.start, first.start + 1)] == [first.id]


def test_fifty_lines_scoped_indexes_against_independent_calendar_oracle(policy, shifts):
    rng = Random(10092026)
    raw = []
    status = {}
    lines = range(1301, 1351)
    for line in lines:
        for i in range(35):
            value = rng.choice(("WORKING", "WORKING", "NONWORKING", "WEEKEND", "??", None))
            if value is not None:
                raw.append(_row(line, FIRST + i * DAY, value, LOAD_ID=line))
                status[line, FIRST + i * DAY] = value
    svc = CalendarService(admit_line_calendars(raw, policy, lines), shifts, SITE)
    all_shifts = shifts_between(FIRST, FIRST + 34 * DAY, shifts, SITE)
    for line in lines:
        expected = []
        for s in all_shifts:
            current = status.get((line, s.start_date))
            next_day = status.get((line, s.start_date + DAY))
            allowed = current == "WORKING" or (
                s.number == 3 and current in ("WEEKEND", "NONWORKING") and next_day == "WORKING"
            )
            assert (svc.eligible(line, s).status == "allowed") == allowed
            if allowed:
                expected.append(s)
        assert svc.line_shifts(line, 0) == expected
        assert svc.last_eligible_end(line, 0) == max(s.ot_windows[-1][1] for s in expected)
        for _ in range(20):
            start = rng.randint(all_shifts[0].start, all_shifts[-1].end)
            end = start + rng.randint(1, 1200)
            assert svc.line_shifts(line, start, end) == [
                s for s in expected if s.start < end and s.ot_windows[-1][1] > start
            ]


def test_revision_tracks_only_normalized_day_status_and_generation(policy):
    today = _row()
    changed = dict(today, POSITION="0715", LAST_MODIFIED_DT="2026-11-15")

    def revision(row):
        return admit_line_calendars([row], policy, [1301])[1301].revision

    assert revision(today) == revision(changed)
    assert revision(today) != revision(dict(today, LOAD_ID=7002))
    assert revision(today) != revision(dict(today, DAY_STATUS="WEEKEND"))
    assert revision(today) != revision(dict(today, CALENDAR_DATE=FIRST + DAY))


def test_only_policy_approved_statuses_allow_work(policy, shifts):
    alt = _policy(policy, "calendar.working_statuses", ("OPEN",))
    alt = _policy(alt, "calendar.nonworking_statuses", ("CLOSED",))
    rows = [_row(), _row(day=FIRST + DAY, status="CLOSED"), _row(day=FIRST + 2 * DAY, status="OPEN")]
    cals = admit_line_calendars(rows, alt, [1301])
    assert [(d.raw_status, d.status) for d in cals[1301].days] == [
        ("WORKING", "UNKNOWN"),
        ("CLOSED", "NONWORKING"),
        ("OPEN", "WORKING"),
    ]
    svc = CalendarService(cals, shifts, SITE)
    assert svc.eligible(1301, build_shift(FIRST, 3, shifts, SITE)).code == "CALENDAR_DATE_UNKNOWN"
    assert svc.eligible(1301, build_shift(FIRST + DAY, 3, shifts, SITE)).code == "S3_EXCEPTION"
    with pytest.raises(PolicyError):
        admit_line_calendars(rows, _policy(alt, "calendar.working_statuses", ("CLOSED",)), [1301])


def test_coverage_uses_last_eligible_shift_across_dst(policy, shifts):
    day = date(2026, 10, 31)
    calendars = admit_line_calendars([_row(day=day)], policy, [1301])
    service = CalendarService(calendars, shifts, SITE)
    last = service.last_eligible_end(1301, to_minute(CUT))
    # S3 finishes at 06:00 local after the fall-back. Its physical OT window ends at 07:00 EST.
    assert from_minute(last) == datetime(2026, 11, 1, 12, tzinfo=UTC)
    assert service.line_shifts(1301, last - 1) == [build_shift(day, 3, shifts, SITE)]
    assert service.line_shifts(1301, last) == []


def test_foreign_site_cannot_use_local_line_calendar(demo, shifts):
    local = build_shift(FIRST, 1, shifts, SITE)
    foreign = build_shift(FIRST, 1, shifts, "REMOTE")
    assert demo.eligible(1301, local).code == "WORKDAY"
    blocked = demo.eligible(1301, foreign)
    assert (blocked.status, blocked.code) == ("unknown", "CALENDAR_MISSING")
