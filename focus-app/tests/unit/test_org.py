"""Point-in-time team reporting chains for D-25."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from focus.codec import NaiveDatetimeError, canonical_bytes
from focus.data.org import build_org_chart, superintendent_at
from focus.data.workforce import EffectiveAssignment

AT = datetime(2026, 10, 26, 10, tzinfo=UTC)


def _assigned(person, superintendent, *, start=AT, end=None, team="A"):
    return EffectiveAssignment(
        str(person),
        1,
        team,
        "MECH",
        superintendent,
        start,
        end,
        "UTC",
        start.replace(tzinfo=None),
        end.replace(tzinfo=None) if end else None,
        "SOURCE",
    )


def test_org_chart_mixed_and_missing_superintendent():
    assignments = [_assigned(i, "A" if i < 5 else "B") for i in range(7)]
    assignments += [_assigned(7, None, team="B"), _assigned(8, " ", team="B")]
    chart = build_org_chart(assignments)
    mixed, missing = chart
    assert mixed.superintendent == "A"
    assert mixed.status == "MIXED_SUPERINTENDENT"
    assert mixed.detail == "members name A (5), B (2)"
    assert (mixed.members_naming_top, mixed.members_total) == (5, 7)
    assert missing.status == "NO_SUPERINTENDENT"
    assert missing.superintendent is missing.detail is None
    assert (missing.members_naming_top, missing.members_total) == (0, 2)
    assert missing.seq == mixed.seq == 1
    assert superintendent_at(chart, "B", AT) == (None, "NO_SUPERINTENDENT")
    assert canonical_bytes(build_org_chart(assignments[::-1])) == canonical_bytes(chart)


def test_distinct_members_per_interval_and_tie_break():
    t1, t2 = AT + timedelta(hours=1), AT + timedelta(hours=2)
    same = _assigned(1, "X", end=t2)
    chart = build_org_chart(
        [same, same, _assigned(1, "X", start=t1), _assigned(2, "B", start=t1), _assigned(3, None)]
    )
    assert [(r.seq, r.start, r.end) for r in chart] == [(1, AT, t1), (2, t1, t2), (3, t2, None)]
    first, second, last = chart
    assert (first.members_total, first.members_naming_top, first.status) == (2, 1, "OK")
    assert (second.members_total, second.members_naming_top) == (3, 1)
    assert second.detail == last.detail == "members name B (1), X (1)"
    assert superintendent_at(chart, "A", t1 - timedelta(microseconds=1)) == ("X", "OK")
    assert superintendent_at(chart, "A", t1) == ("B", "MIXED_SUPERINTENDENT")
    assert superintendent_at(chart, "A", t2) == ("B", "MIXED_SUPERINTENDENT")


def test_assignment_bounds_are_half_open_and_team_exact():
    end = AT + timedelta(hours=1)
    chart = build_org_chart(
        [
            _assigned(1, "First", end=end),
            _assigned(1, "Second", start=end, end=end + timedelta(hours=1)),
            _assigned(1, "Third", start=end + timedelta(hours=2)),
            _assigned(2, "Other", team="A "),
        ]
    )
    assert superintendent_at(chart, "A", AT) == ("First", "OK")
    assert superintendent_at(chart, "A", end) == ("Second", "OK")
    assert superintendent_at(chart, "A ", end) == ("Other", "OK")
    assert superintendent_at(chart, "A", end + timedelta(hours=2)) == ("Third", "OK")
    for team, instant in [("a", AT), ("A", end + timedelta(hours=1)), ("A", AT - timedelta(seconds=1))]:
        assert superintendent_at(chart, team, instant) == (None, "NO_SUPERINTENDENT")
    assert superintendent_at((), "A", AT) == (None, "NO_SUPERINTENDENT")
    with pytest.raises(NaiveDatetimeError):
        superintendent_at(chart, "A", AT.replace(tzinfo=None))


def test_dst_fall_back_preserves_distinct_assignment_boundaries():
    local = datetime(2026, 11, 1, 1, 30, tzinfo=ZoneInfo("America/New_York"))
    first, second = local.replace(fold=0), local.replace(fold=1)
    chart = build_org_chart(
        [_assigned(1, "First", start=first, end=second), _assigned(2, "Second", start=second)]
    )
    assert chart[1].start - chart[0].start == timedelta(hours=1)
    assert superintendent_at(chart, "A", first) == ("First", "OK")
    assert superintendent_at(chart, "A", second) == ("Second", "OK")


def test_split_details_fit_sql_and_stay_out_of_repr():
    assignments = [_assigned(i, f"Superintendent-{i:02d}-" + ("🌏" * 15)) for i in range(22)]
    (row,) = build_org_chart(assignments)
    assert row.superintendent == assignments[0].superintendent
    assert len(row.detail.encode("utf-16-le")) <= 800
    assert row.detail.endswith("others")
    assert "Superintendent-" not in repr(row)
    assert row.members_total == 22 and row.members_naming_top == 1
