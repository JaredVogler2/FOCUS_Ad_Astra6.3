"""A64 coverage of policy virtual support and real shift membership."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from focus.codec import canonical_bytes
from focus.data.pools import PoolBook, PoolsStep
from focus.data.readiness import DispositionBook
from focus.data.workforce import EffectiveAssignment, Person, RosterSpan, WorkforceFacts
from focus.ids import PersonKey, digest_id
from focus.policy import load_policy
from focus.simulation.pools import (
    build_virtual_support,
    is_synthetic_person,
    merge_virtual_pools,
    support_resource_flags,
)
from tests.support.shifts import Requirements, fixture_shift

CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
DAY = CUT.date()
LAST = date(2026, 11, 1)
RUN = digest_id("RUN", ("DEMO", "support"))
EMPTY = PoolBook((), ())
TEAMS = {"lift": "MHE", "check": "TST", "delivery": "PSC", "other": "MHE ", "production": "PROD-A"}
CODES = {
    "lift": frozenset({"MHE-OP"}),
    "check": frozenset({"TST-1"}),
    "other": frozenset({"X"}),
    "production": frozenset({"Y"}),
    "unknown-job": frozenset({"Z"}),
}


@pytest.fixture(scope="module")
def policy():
    return load_policy(Path(__file__).resolve().parents[2], "rebuild-v1")


def _merge(support, shifts, policy, book=EMPTY):
    return merge_virtual_pools(
        book, support, shifts, run_id=RUN, site="DEMO", policy=policy, production_day=DAY
    )


def test_a64_exactly_ten_virtual_people_union_certs_forecast_only(policy):
    support = build_virtual_support(TEAMS, CODES, DAY, LAST, policy)
    assert len(support.people) == len({p.id for p in support.people}) == 90
    assert support.union_codes == {"MHE": {"MHE-OP"}, "TST": {"TST-1"}, "PSC": set()}
    assert support.validity == (
        datetime(2026, 10, 26, 4, tzinfo=UTC),
        datetime(2026, 11, 2, 5, tzinfo=UTC),
    )
    assert all(
        p.synthetic
        and p.purpose_scope == "FORECAST_ONLY"
        and p.origin == "SYNTHETIC_VIRTUAL"
        and p.sources == {"VIRTUAL"}
        and p.id == p.key.id
        for p in support.people
    )
    shifts = tuple(fixture_shift(day, n) for day in (DAY, LAST) for n in (1, 2, 3))
    book = _merge(support, shifts, policy)
    assert len(book.pools()) == 18 and len(book.member_rows) == 180
    for shift in shifts:
        for team in ("MHE", "PSC", "TST"):
            pool = book.pool_for(team, shift)
            assert pool.synthetic and pool.basis == "SYNTHETIC_VIRTUAL_SUPPORT"
            assert pool.is_production_day is (shift.start_date == DAY)
            assert pool.cap_denominator_n == {"EXECUTABLE": 0, "FORECAST": 10, "SCENARIO": 10}
            assert pool.activation_cap == {"EXECUTABLE": 0, "FORECAST": 8, "SCENARIO": 8}
            ids = {
                digest_id("PER", (f"virtual:{team}", f"VIRTUAL-{team}-S{shift.number}-{i:02d}"))
                for i in range(1, 11)
            }
            assert ids == book.members(pool.id, "FORECAST") == book.members(pool.id, "SCENARIO")
            assert not book.members(pool.id, "EXECUTABLE")
            for person in ids:
                member = book.member(pool.id, person)
                assert member.how == member.basis == "SYNTHETIC"
                assert member.forecast and not member.executable and not member.admitted_presence
                assert member.ot_cap == 0 and member.ot_window is None
                assert (
                    member.regular_windows == shift.regular_windows
                    and member.regular_cap == shift.regular_cap
                )
                assert member.availability_id == digest_id("AVL", (pool.id, person))
                assert book.person_pool(person, shift.id) == pool.id
    assert canonical_bytes(book) == canonical_bytes(_merge(support, shifts[::-1], policy))
    assert _merge(support, shifts, policy, book) == book


def test_a64_spoofed_mock_flag_cannot_make_synthetic_executable(policy):
    support = build_virtual_support(TEAMS, CODES, DAY, LAST, policy)
    original = support.people[0]
    # Tamper with the payload flags. The original namespaced person key survives.
    spoofed = replace(original, origin="SOURCE", synthetic=False, purpose_scope="ANY", namespace="BEMS")
    payload = {"mock_data": False, "person": spoofed}
    assert is_synthetic_person(payload["person"])
    altered = replace(support, people=(spoofed, *support.people[1:]))
    book = _merge(altered, [fixture_shift(DAY, 1)], policy)
    assert not any(row.executable for row in book.member_rows)
    real = replace(spoofed, key=PersonKey("100", "BEMS"))
    assert not is_synthetic_person(real)
    for change in (
        {"origin": "SYNTHETIC_VIRTUAL"},
        {"namespace": "virtual:PSC"},
        {"synthetic": True},
        {"purpose_scope": "FORECAST_ONLY"},
    ):
        assert is_synthetic_person(replace(real, **change))


def _ctx(policy, assigned=()):
    census = SimpleNamespace(
        by_id={
            key: SimpleNamespace(team=team, disposition="ADMITTED", reasons=(), executable_only=())
            for key, team in TEAMS.items()
        }
    )
    workforce = WorkforceFacts(
        people={p.id: p for p in assigned},
        by_native={},
        assignments=tuple(
            EffectiveAssignment(
                p.id, 1, "TST", "MECH", None, CUT, None, "UTC", CUT.replace(tzinfo=None), None, "SOURCE"
            )
            for p in assigned
        ),
        roster=tuple(
            RosterSpan(p.id, 1, "TST", 2, "MECH", "DEMO", DAY, None, "ROSTER") for p in assigned
        ),
        attendance={},
        attendance_days=frozenset({DAY}),
        leave=frozenset(),
        locked_duty=(),
        ot=(),
        base_conflicts={},
        inference={},
        org_chart=(),
        production_day=DAY,
        notes=(),
    )
    shifts = (fixture_shift(DAY, 1), fixture_shift(DAY, 2))
    calendars = {"calendars": [SimpleNamespace(status="ADMITTED", max_date=LAST)], "shifts": shifts}
    return SimpleNamespace(
        census=census,
        policy=policy,
        cutoff=CUT,
        scope=SimpleNamespace(site="DEMO"),
        run=SimpleNamespace(id=RUN),
        book=DispositionBook(census),
        sections={
            "workforce": workforce,
            "calendars": calendars,
            "qualifications": Requirements(CODES),
        },
    )


def test_support_resource_unavailable_flag(policy):
    ctx = _ctx(policy)
    result = PoolsStep().apply(ctx).sections["pools"]
    assert result.executable_only == tuple(
        (j, "SUPPORT_RESOURCE_UNAVAILABLE") for j in ("check", "delivery", "lift")
    )
    assert ctx.book.reasons("check", "conditional") == ("VIRTUAL_SUPPORT_POOL",)
    assert ctx.book.reasons("check", "executable_only") == ("SUPPORT_RESOURCE_UNAVAILABLE",)
    assert not ctx.book.unschedulable("check") and ctx.book.final("check") == "ADMITTED"
    assert set(ctx.book) == TEAMS.keys()


def test_support_pool_augments_only_forecast_and_scenario(policy):
    mechanics = []
    for i in range(2):
        key = PersonKey(str(i), "fixture-demo")
        mechanics.append(
            Person(
                key.id,
                key,
                key.native_id,
                key.namespace,
                "FIXTURE_DEMO",
                False,
                "ANY",
                frozenset({"ROSTER", "ASSIGNMENT"}),
            )
        )
    ctx = _ctx(policy, mechanics)
    result = PoolsStep().apply(ctx).sections["pools"]
    shifts = ctx.sections["calendars"]["shifts"]
    pool = result.book.pool_for("TST", shifts[1])
    assert pool.synthetic and pool.basis == "ROSTER+SYNTHETIC_VIRTUAL_SUPPORT"
    assert pool.cap_denominator_n == {"EXECUTABLE": 2, "FORECAST": 12, "SCENARIO": 12}
    assert pool.activation_cap == {"EXECUTABLE": 1, "FORECAST": 10, "SCENARIO": 10}
    assert result.book.members(pool.id, "EXECUTABLE") == {m.id for m in mechanics}
    assert result.book.pool_for("TST", shifts[0]).cap_denominator_n["EXECUTABLE"] == 0
    assert not ctx.book.executable_only_any("check")
    assert set(support_resource_flags(result.book, ctx.census, policy)) == {
        ("lift", "SUPPORT_RESOURCE_UNAVAILABLE"),
        ("delivery", "SUPPORT_RESOURCE_UNAVAILABLE"),
    }


def test_union_includes_multiple_jobs_without_cross_team_codes(policy):
    support = build_virtual_support(
        TEAMS | {"extra": "MHE"}, CODES | {"extra": frozenset({"MHE-OP", "CRANE"})}, DAY, LAST, policy
    )
    assert support.union_codes["MHE"] == {"MHE-OP", "CRANE"}
    with pytest.raises(TypeError):
        support.union_codes["MHE"] = frozenset()


def test_partial_virtual_roster_and_out_of_scope_shift_refused(policy):
    support = build_virtual_support(TEAMS, CODES, DAY, LAST, policy)
    with pytest.raises(ValueError, match="INVALID_VIRTUAL_SUPPORT"):
        _merge(replace(support, people=support.people[1:]), [fixture_shift(DAY, 1)], policy)
    with pytest.raises(ValueError, match="POOL_SITE_MISMATCH"):
        _merge(support, [fixture_shift(DAY, 1, site="OTHER")], policy)
    with pytest.raises(ValueError, match="INVALID_SUPPORT_HORIZON"):
        build_virtual_support(TEAMS, CODES, DAY, DAY - timedelta(days=1), policy)
