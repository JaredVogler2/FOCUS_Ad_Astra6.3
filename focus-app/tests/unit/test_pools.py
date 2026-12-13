"""Pool-side acceptance using policy-generated shifts."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.data.datasets import CaptureResult
from focus.data.pools import (
    PoolBook,
    PoolsStep,
    activation_cap,
    build_pools,
    inference_is_stale,
    team_authority,
)
from focus.data.readiness import DispositionBook
from focus.data.scope import ScopeConfig, build_census
from focus.data.team_inference import ALGORITHM_VERSION, InferenceRow
from focus.data.workforce import (
    AttendanceMark,
    EffectiveAssignment,
    LeaveMark,
    OtAuthorization,
    Person,
    RosterSpan,
    WorkforceConflict,
    WorkforceFacts,
)
from focus.ids import PersonKey, PoolKey, digest_id
from focus.policy import load_policy
from focus.timebase import from_minute
from tests.support.shifts import Requirements, fixture_shift
from tests.unit.test_workforce import _admit, _assignment, _mark, _roster, demo_workforce

CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
DAY = CUT.date()
YESTERDAY = DAY - timedelta(days=1)
TOMORROW = DAY + timedelta(days=1)
RUN = digest_id("RUN", ("pools",))
TEAM = "PROD-A"


@pytest.fixture(scope="module")
def policy():
    return load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")


@pytest.fixture(scope="module")
def historical_policy(policy):
    key = "workforce.assignment_attendance_feeds"
    old = replace(policy.raw(key), value="PERSON_TEAM_MAP_AND_ATTENDANCE_SHIFT")
    return replace(policy, values={**policy.values, key: old})


def _facts(n=1, *, team=TEAM):
    people, assignments, roster, marks = {}, [], [], {}
    for i in range(n):
        key = PersonKey(f"DEMO-A1-{i + 1:02}", "fixture-demo")
        person = key.id
        people[person] = Person(
            person,
            key,
            key.native_id,
            key.namespace,
            "FIXTURE_DEMO",
            False,
            "ANY",
            frozenset({"ROSTER", "ASSIGNMENT", "ATTENDANCE"}),
        )
        start = CUT - timedelta(days=7)
        assignments.append(
            EffectiveAssignment(
                person,
                1,
                team,
                "MECHANIC",
                None,
                start,
                None,
                "UTC",
                start.replace(tzinfo=None),
                None,
                "DEMO",
            )
        )
        roster.append(RosterSpan(person, 1, team, 1, "MECHANIC", "DEMO", YESTERDAY, None, "fixture"))
        marks[DAY, 1, person] = AttendanceMark(person, DAY, 1, True, None, "DEMO", CUT)
    assignments.sort(key=lambda a: a.person)
    return WorkforceFacts(
        people,
        {(p.namespace, p.bems_id): p.id for p in people.values()},
        tuple(assignments),
        tuple(roster),
        marks,
        frozenset({DAY}) if n else frozenset(),
        frozenset(),
        (),
        (),
        {},
        {},
        (),
        DAY,
        (),
    )


def _inferred(native, team=TEAM, *, through=CUT):
    start = CUT - timedelta(days=30)
    return InferenceRow(
        native,
        team,
        "LABOR_PLURALITY",
        2,
        2,
        0,
        Decimal(80),
        Decimal(1),
        False,
        None,
        0,
        start,
        CUT,
        start,
        start,
        None,
        through,
        None,
        None,
        ALGORITHM_VERSION,
        "0" * 64,
    )


def _pools(facts, policy, *shifts, horizon=TOMORROW, cut=CUT):
    return build_pools(
        facts,
        shifts or (fixture_shift(DAY, 1),),
        horizon,
        Requirements(),
        SimpleNamespace(by_id={}),
        policy,
        cutoff=cut,
        run_id=RUN,
        site="DEMO",
    )


def _member(result, person, shift=None):
    shift = shift or fixture_shift(DAY, 1)
    book = result.book
    pool_id = book.person_pool(person, shift.id)
    assert pool_id
    return book.member(pool_id, person)


def test_a09_assignment_overrides_inference_at_exact_instant(policy):
    facts = _facts(team="PROD-B")
    (p,) = facts.people.values()
    inference = {p.bems_id: _inferred(p.bems_id)}
    shift = fixture_shift(DAY, 1)
    start = from_minute(shift.start)
    (a,) = facts.assignments
    for effective, expected in (
        (replace(a, start=start), "ASSIGNED"),
        (replace(a, start=start + timedelta(minutes=1)), "ROSTER_ONLY"),
        (replace(a, end=start), "ROSTER_ONLY"),
    ):
        result = _pools(replace(facts, inference=inference, assignments=(effective,)), policy, shift)
        pool = result.book.pool_for("PROD-B", shift)
        member = _member(result, p.id)
        assert member.how == expected
        assert member.executable is (expected == "ASSIGNED")
        assert member.admitted_presence is member.executable
        assert member.pool_id == pool.id
        if member.executable:
            assert member.basis == "ATTENDANCE_CONFIRMED"
            assert result.authority[p.id].review_reason == "ASSIGNMENT_DISAGREES_WITH_INFERENCE"


def test_a09_inference_never_asserts_presence(policy):
    facts = _facts(3)
    p, absent, no_roster = facts.people.values()
    marks = dict(facts.attendance)
    marks[DAY, 1, absent.id] = replace(marks[DAY, 1, absent.id], present=False)
    facts = replace(
        facts,
        assignments=tuple(a for a in facts.assignments if a.person != p.id),
        roster=facts.roster[:2],
        attendance=marks,
        inference={x.bems_id: _inferred(x.bems_id) for x in facts.people.values()},
    )
    result = _pools(facts, policy)
    pool = result.book.pool_for(TEAM, fixture_shift(DAY, 1))
    member = _member(result, p.id)
    assert (member.how, member.basis) == ("INFERRED", "INFERRED_NOMINAL")
    assert member.forecast and not member.executable and not member.admitted_presence
    assert pool.excluded == ((absent.id, "ABSENT", "DEMO"),)
    assert pool.members == (p.id,) and no_roster.id not in pool.members
    assert not result.book.members(pool.id, "EXECUTABLE")
    assert (
        result.book.members(pool.id, "SCENARIO") == result.book.members(pool.id, "FORECAST") == {p.id}
    )


def test_authority_staleness_and_review_priority(policy):
    facts = _facts(4)
    fresh, stale, tied, unknown = facts.people.values()
    last = CUT - timedelta(days=7)
    rows = {
        fresh.bems_id: _inferred(fresh.bems_id, through=last),
        stale.bems_id: _inferred(stale.bems_id, through=last - timedelta(microseconds=1)),
        tied.bems_id: replace(_inferred(tied.bems_id, through=None), is_tie=True),
    }
    facts = replace(facts, inference=rows, assignments=())
    assert not inference_is_stale(None, CUT, policy)
    result = _pools(facts, policy)
    assert [g.code for g in result.gaps] == ["TEAM_INFERENCE_STALE"]
    assert result.authority[fresh.id].effective_basis == "INFERRED_NOMINAL"
    assert result.authority[stale.id].review_reason == "STALE"
    assert result.authority[tied.id].review_reason == "TIE"
    assert result.authority[unknown.id].review_reason == "NO_EFFECTIVE_TEAM"
    assert _member(result, fresh.id).how == "INFERRED"
    assert _member(result, stale.id).how == "ROSTER_ONLY"
    conflict = WorkforceConflict(tied.id, 1, "ASSIGNMENT_CONFLICT", None, None, "assignment")
    assert (
        team_authority(facts, {tied.id: (conflict,)}, policy, CUT)[tied.id].review_reason
        == "CONFLICTED"
    )


def test_roster_assignment_mismatch_at_shift_start(policy):
    facts = _facts()
    (p,) = facts.people
    s1, next_s1 = fixture_shift(DAY, 1), fixture_shift(TOMORROW, 1)
    start = from_minute(next_s1.start)
    (original,) = facts.assignments
    assignments = (replace(original, end=start), replace(original, seq=2, team="PROD-B", start=start))
    conflicting = replace(facts, assignments=assignments)
    result = _pools(conflicting, policy, s1, next_s1)
    assert result.conflicts[p] == (
        WorkforceConflict(
            p,
            1,
            "ROSTER_ASSIGNMENT_MISMATCH",
            TOMORROW,
            1,
            f"roster PROD-A vs assignment PROD-B at {TOMORROW} S1",
        ),
    )
    for shift in (s1, next_s1):
        assert not result.book.pool_for(TEAM, shift).members
        assert result.book.person_pool(p, shift.id) is None
    assert result.authority[p].effective_basis == "CONFLICTED"
    assert not _pools(conflicting, policy, s1, next_s1, horizon=DAY).conflicts
    assert not _pools(
        replace(conflicting, roster=(replace(facts.roster[0], to_date=TOMORROW),)), policy, s1, next_s1
    ).conflicts


def test_a10_true_repeats_deduplicated_conflicts_excluded(policy):
    facts = _facts(2)
    a, _ = facts.assignments
    conflict = WorkforceConflict(
        a.person, 1, "ASSIGNMENT_CONFLICT", None, None, "overlapping PROD-A/MECHANIC and QA/MECHANIC"
    )
    facts = replace(
        facts,
        roster=facts.roster * 2,
        assignments=(a, replace(a, seq=2, team="QA"), facts.assignments[1]),
        base_conflicts={a.person: (conflict,)},
    )
    result = _pools(facts, policy, fixture_shift(DAY, 1), fixture_shift(TOMORROW, 1))
    assert [item.seq for item in result.conflicts[a.person]] == [1, 2, 3]
    assert [g.code for g in result.gaps] == ["WORKFORCE_CONFLICT"]
    (gap,) = result.gaps
    assert gap.entity_key == a.person and gap.effect == "BLOCKS_EXECUTABLE"
    assert gap.detail == "ASSIGNMENT_CONFLICT, ROSTER_ASSIGNMENT_MISMATCH"
    assert all(
        pool.members == (facts.assignments[-1].person,)
        for pool in result.book.pools()
        if pool.team == TEAM
    )


@pytest.mark.parametrize(
    ("n", "cap"), [(0, 0), (1, 0), (2, 1), (3, 2), (4, 3), (7, 5), (8, 6), (10, 8), (20, 17)]
)
def test_a37_caps_on_deduplicated_admitted_denominator(policy, n, cap):
    facts = _facts(n + 1)
    mark = next(iter(facts.attendance.values()))
    marks = dict(facts.attendance)
    marks[DAY, 1, mark.person] = replace(mark, present=False)
    # Two repeats cannot add capacity. There is still a pool when everybody is excluded.
    facts = replace(facts, attendance=marks, roster=(*facts.roster, facts.roster[-1]))
    result = _pools(facts, policy)
    pool = result.book.pool_for(TEAM, fixture_shift(DAY, 1))
    assert len(pool.members) == n and len(pool.excluded) == 1
    assert activation_cap(n, 85, 100) == cap
    for purpose in ("EXECUTABLE", "FORECAST", "SCENARIO"):
        assert pool.cap_denominator_n[purpose] == n and pool.activation_cap[purpose] == cap


def test_bad_cap_denominator_or_negative_size_rejected():
    with pytest.raises(ValueError):
        activation_cap(-1, 85, 100)
    with pytest.raises(ValueError):
        activation_cap(1, 85, 0)


@pytest.mark.parametrize("status", [None, "NOT_PROBED", "FAILED", "CERTIFIED_EMPTY"])
def test_real_assigned_roster_plans_before_attendance_is_available(policy, status):
    # Eight scheduled mechanics, one person without an assignment and one without a roster.
    # Only the jointly rostered and assigned mechanics can work on an executable plan.
    people = [str(800 + i) for i in range(10)]
    attendance = (
        {} if status is None else {"attendance_shift": CaptureResult("attendance_shift", status)}
    )
    facts, _ = _admit(
        person_team_map=[_assignment(key) for key in (*people[:8], people[9])],
        shift_roster=[_roster(key) for key in people[:9]],
        **attendance,
    )
    assert not facts.attendance_days
    shifts = (fixture_shift(DAY, 1), fixture_shift(TOMORROW, 1))
    result = _pools(facts, policy, *shifts, cut=CUT - timedelta(minutes=20))
    assert not result.gaps
    for shift in shifts:
        pool = result.book.pool_for("ASSY", shift)
        assert pool.basis == "ROSTER" and not pool.unknown_availability
        assert pool.cap_denominator_n == {"EXECUTABLE": 8, "FORECAST": 9, "SCENARIO": 9}
        assert pool.activation_cap == {"EXECUTABLE": 6, "FORECAST": 7, "SCENARIO": 7}
        executable = result.book.members(pool.id, "EXECUTABLE")
        assert {facts.people[person].bems_id for person in executable} == set(people[:8])
        for person in executable:
            member = _member(result, person, shift)
            assert member.how == "ASSIGNED" and member.basis == "SCHEDULED_ROSTER"
            assert not member.admitted_presence
            assert member.regular_cap == shift.regular_cap


def test_partial_marks_do_not_claim_presence_for_other_roster_members(policy):
    people = [str(810 + i) for i in range(6)]
    facts, _ = _admit(
        person_team_map=[_assignment(key) for key in people],
        shift_roster=[_roster(key) for key in people],
        attendance_shift=[
            _mark(people[0]),
            _mark(people[1], PRESENT=False),
            _mark(people[2], PRESENT=False, LOAD_TIMESTAMP="2026-10-26T06:00:01"),
            _mark(people[3], SHIFT_NUMBER=2),
        ],
    )
    ids = [facts.by_native["fixture-demo", key] for key in people]
    facts = replace(facts, leave=frozenset({(ids[4], DAY, 1)}))
    result = _pools(facts, policy)
    pool = result.book.pool_for("ASSY", fixture_shift(DAY, 1))
    assert pool.basis == "ROSTER+ATTENDANCE" and not pool.unknown_availability
    assert {p: reason for p, reason, _ in pool.excluded} == {ids[1]: "ABSENT", ids[4]: "LEAVE"}
    assert pool.cap_denominator_n["EXECUTABLE"] == 4 and pool.activation_cap["EXECUTABLE"] == 3
    assert _member(result, ids[0]).basis == "ATTENDANCE_CONFIRMED"
    assert _member(result, ids[0]).admitted_presence
    for person in (ids[2], ids[3], ids[5]):
        row = _member(result, person)
        assert row.executable and row.basis == "SCHEDULED_ROSTER" and not row.admitted_presence
    assert not result.gaps


def test_pool_basis_is_specific_to_the_rostered_shift_and_team(policy):
    facts, _ = _admit(
        person_team_map=[_assignment("1"), _assignment("2", TEAM="QA")],
        shift_roster=[_roster("1"), _roster("2", TEAM="QA")],
        attendance_shift=[_mark("1", PRESENT=False), _mark("2", SHIFT_NUMBER=2)],
    )
    result = _pools(facts, policy)
    shift = fixture_shift(DAY, 1)
    absent = result.book.pool_for("ASSY", shift)
    assert absent.basis == "ROSTER+ATTENDANCE" and not absent.members
    untouched = result.book.pool_for("QA", shift)
    assert untouched.basis == "ROSTER" and untouched.cap_denominator_n["EXECUTABLE"] == 1


def test_future_known_absence_applies_only_on_covered_date(policy):
    facts, _ = _admit(
        person_team_map=[_assignment("1")],
        shift_roster=[_roster("1")],
        attendance_shift=[_mark("1", PRESENT=False, PRODUCTION_DAY=TOMORROW.isoformat())],
    )
    shift, future = fixture_shift(DAY, 1), fixture_shift(TOMORROW, 1)
    result = _pools(facts, policy, shift, future)
    today = result.book.pool_for("ASSY", shift)
    assert today.basis == "ROSTER" and today.cap_denominator_n["EXECUTABLE"] == 1
    assert not _member(result, today.members[0]).admitted_presence
    tomorrow = result.book.pool_for("ASSY", future)
    assert tomorrow.basis == "ROSTER+ATTENDANCE" and not tomorrow.members
    assert tomorrow.excluded == ((today.members[0], "ABSENT", "BADGE"),)


def test_historical_empty_attendance_day_makes_nobody_executable(historical_policy):
    facts = replace(_facts(4), attendance_days=frozenset(), attendance={})
    s1, next_s1 = fixture_shift(DAY, 1), fixture_shift(TOMORROW, 1)
    result = _pools(facts, historical_policy, s1, next_s1)
    today = result.book.pool_for(TEAM, s1)
    tomorrow = result.book.pool_for(TEAM, next_s1)
    assert today.cap_denominator_n == {"EXECUTABLE": 0, "FORECAST": 4, "SCENARIO": 4}
    assert today.unknown_availability == 4 and not today.excluded
    assert today.basis == "ROSTER+ATTENDANCE" and tomorrow.basis == "ROSTER"
    assert tomorrow.cap_denominator_n["EXECUTABLE"] == 4
    assert tomorrow.unknown_availability == 0
    assert _member(result, facts.roster[0].person).basis == "SCHEDULED_ROSTER"
    (gap,) = result.gaps
    assert (gap.code, gap.entity_key, gap.scope, gap.effect) == (
        "ATTENDANCE_FEED_EMPTY",
        TEAM,
        "TEAM",
        "BLOCKS_EXECUTABLE",
    )
    assert str(DAY) in gap.detail


@pytest.mark.parametrize("present", [True, False])
def test_leave_checked_before_attendance(policy, present):
    facts = _facts()
    (person,) = facts.people
    mark = replace(facts.attendance[DAY, 1, person], present=present)
    facts = replace(
        facts,
        leave=frozenset({(person, DAY, 1)}),
        leave_marks=(LeaveMark(person, DAY, 1, "leave"),),
        attendance={(DAY, 1, person): mark},
    )
    pool = _pools(facts, policy).book.pool_for(TEAM, fixture_shift(DAY, 1))
    assert pool.excluded == ((person, "LEAVE", "leave"),) and not pool.members


def test_a250_pools_only_for_shifts_ending_after_cut(policy, historical_policy):
    facts = _facts()
    shifts = tuple(fixture_shift(YESTERDAY, n) for n in (1, 2, 3))
    open_shift = shifts[-1]
    facts = replace(facts, roster=(replace(facts.roster[0], shift_number=3),))
    cut = CUT - timedelta(minutes=20)
    result = _pools(facts, policy, *shifts, cut=cut)
    assert result.shift_starts == {open_shift.id: open_shift.start}
    pool = result.book.pool_for(TEAM, open_shift)
    assert not pool.unknown_availability and not result.gaps
    assert pool.basis == "ROSTER" and pool.cap_denominator_n["EXECUTABLE"] == 1
    member = _member(result, facts.roster[0].person, open_shift)
    assert member.basis == "SCHEDULED_ROSTER" and not member.admitted_presence
    historical = _pools(facts, historical_policy, *shifts, cut=cut)
    assert historical.book.pool_for(TEAM, open_shift).unknown_availability == 1
    assert str(YESTERDAY) in historical.gaps[0].detail
    row = AttendanceMark(member.person, YESTERDAY, 3, False, None, "DEMO", cut)
    marked = replace(
        facts, attendance={(YESTERDAY, 3, member.person): row}, attendance_days=frozenset({YESTERDAY})
    )
    previous = _pools(marked, policy, *shifts, cut=cut).book.pool_for(TEAM, open_shift)
    assert previous.basis == "ROSTER+ATTENDANCE" and not previous.members
    assert previous.excluded == ((member.person, "ABSENT", "DEMO"),)
    old = _pools(marked, historical_policy, *shifts, cut=cut).book.pool_for(TEAM, open_shift)
    assert old.basis == "ROSTER" and old.excluded == previous.excluded
    end = from_minute(open_shift.ot_windows[0][1])
    assert _pools(facts, policy, *shifts, cut=end - timedelta(seconds=1)).book.pools()
    assert not _pools(facts, policy, *shifts, cut=end).book.pools()


def test_ot_is_max_of_covering_rows_capped_at_60(policy):
    facts = _facts()
    (person,) = facts.people
    s1 = fixture_shift(DAY, 1)
    a = OtAuthorization(TEAM, 1, YESTERDAY, DAY, 30, None, None)
    for authorizations, shift, cap in (
        ((), s1, 0),
        ((a, replace(a, minutes=90)), s1, 60),
        ((a, replace(a, minutes=40)), s1, 40),
        ((a,), fixture_shift(DAY, 1, ot_minutes=0), 0),
        ((replace(a, to_date=YESTERDAY), replace(a, team="QA"), replace(a, shift_number=3)), s1, 0),
    ):
        result = _pools(replace(facts, ot=authorizations), policy, shift)
        member = _member(result, person, shift)
        assert member.ot_cap == cap
        assert member.ot_window == ((shift.end, shift.end + cap) if cap else None)
        assert (
            member.regular_windows == shift.regular_windows and member.regular_cap == shift.regular_cap
        )
        assert [n.code for n in result.notes] == (["OT_MINUTES_CAPPED"] if cap == 60 else [])


def test_no_borrowing_pool_lookup_is_exact(policy):
    shift = fixture_shift(DAY, 1)
    book = _pools(_facts(), policy, shift).book
    pool = book.pool_for(TEAM, shift)
    assert pool.id == PoolKey("DEMO", TEAM, DAY, 1, RUN).id
    for name in ("PROD-A ", "prod-a", "PROD-B"):
        assert book.pool_for(name, shift) is None
    for other in (
        fixture_shift(TOMORROW, 1),
        fixture_shift(DAY, 2),
        fixture_shift(DAY, 1, site="OTHER"),
    ):
        assert book.pool_for(TEAM, other) is None
    row = book.member(pool.id, pool.members[0])
    assert row.availability_id == digest_id("AVL", (pool.id, row.person))
    with pytest.raises(ValueError, match="POOL_DOUBLE_MEMBERSHIP"):
        PoolBook(book.pools(), (*book.member_rows, row))


def test_determinism_of_sections_and_ids(policy):
    facts = demo_workforce()
    shifts = tuple(fixture_shift(day, n) for day in (DAY, DAY + timedelta(days=2)) for n in (1, 2, 3))
    result = _pools(facts, policy, *shifts, horizon=shifts[-1].start_date)
    other = _pools(facts, policy, *reversed(shifts), horizon=shifts[-1].start_date)
    assert canonical_bytes(result) == canonical_bytes(other)
    assert (result.activation_numerator, result.activation_denominator) == (85, 100)
    assert result.eligibility_end == CUT + timedelta(days=3)
    for shift in shifts:
        for team, n, cap in (("PROD-B", 4, 3), ("MHE", 10, 8), ("PSC", 10, 8), ("TST", 10, 8)):
            pool = result.book.pool_for(team, shift)
            assert (len(pool.members), pool.activation_cap["FORECAST"]) == (n, cap)
            assert pool.activation_cap["EXECUTABLE"] == (3 if team == "PROD-B" else 0)
        if shift.number == 1:
            pool = result.book.pool_for(TEAM, shift)
            assert len(pool.members) == 7 and set(pool.activation_cap.values()) == {5}
            person, reason, _ = pool.excluded[0]
            expected = ("DEMO-A1-03", "ABSENT") if shift.start_date == DAY else ("DEMO-A1-06", "LEAVE")
            assert (facts.people[person].bems_id, reason) == expected
        if shift.number == 3:
            for team, n, cap in ((TEAM, 3, 2), ("QA", 2, 1)):
                pool = result.book.pool_for(team, shift)
                assert len(pool.members) == n and set(pool.activation_cap.values()) == {cap}


def test_no_horizon_and_deferred_step(policy):
    assert PoolsStep().apply(SimpleNamespace(sections={})).sections == {}
    result = _pools(_facts(), policy, horizon=None)
    assert not result.book.pools() and not result.support.people
    (gap,) = result.gaps
    assert (gap.code, gap.scope, gap.effect) == ("HORIZON_UNKNOWN", "RUN", "BLOCKS_ALL_PLANS")


def test_step_uses_admitted_horizon_and_preserves_support_inventory(policy):
    row = {
        "LINE_NUMBER": 1305,
        "SHOP_ORDER_IDENTIFIER": "DEMO-1305-JOB",
        "SHOP_ORDER_STATUS": "AVAILABLE",
        "TEAM": "MHE",
    }
    scope = ScopeConfig("DEMO", "787")
    census = build_census(CaptureResult("master_task_list", "ROWS", (row,)), scope, policy)
    (job,) = census.by_id
    calendars = {
        1305: SimpleNamespace(status="ADMITTED", max_date=DAY),
        1306: SimpleNamespace(status="CONFLICT", max_date=TOMORROW),
    }
    ctx = SimpleNamespace(
        sections={
            "workforce": _facts(),
            "qualifications": Requirements({job: frozenset({"MHE-OP"})}),
            "calendars": {
                "calendars": calendars,
                "shifts": (fixture_shift(DAY, 1), fixture_shift(TOMORROW, 1)),
            },
        },
        census=census,
        policy=policy,
        scope=scope,
        run=SimpleNamespace(id=RUN),
        cutoff=CUT,
        book=DispositionBook(census),
    )
    result = PoolsStep().apply(ctx).sections["pools"]
    assert result.book.pool_for("MHE", fixture_shift(TOMORROW, 1)) is None
    assert result.support.union_codes["MHE"] == {"MHE-OP"}
    assert ctx.book.final(job) == census.by_id[job].disposition
    assert ctx.book.reasons(job, "executable_only") == ("SUPPORT_RESOURCE_UNAVAILABLE",)
    assert ctx.book.reasons(job, "conditional") == ("VIRTUAL_SUPPORT_POOL",)


def test_pool_windows_use_physical_clock_and_cap_repeated_night(policy):
    # New York clocks change inside S3 on the local start dates below.
    for day, physical, cap in (
        (DAY.replace(month=3, day=7), 300, 300),
        (DAY.replace(day=31), 400, 340),
    ):
        shift = fixture_shift(day, 3)
        assert shift.dst_adjusted
        result = _pools(demo_workforce(), policy, shift, horizon=day, cut=from_minute(shift.start))
        assert result.book.pools()
        for member in result.book.member_rows:
            assert member.regular_windows == shift.regular_windows
            assert sum(end - start for start, end in member.regular_windows) == physical
            assert member.regular_cap == cap
            assert member.ot_cap == 0 and member.ot_window is None
