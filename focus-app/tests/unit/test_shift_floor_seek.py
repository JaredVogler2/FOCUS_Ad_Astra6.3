"""A staggered CS load skips only shifts with no legal start at the release minute."""

from dataclasses import replace
from datetime import timedelta
from random import Random
from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.contracts.runs import RoleDemand
from focus.engine.duty_types import PersonWindow
from focus.engine.ledger import DutyLedger
from focus.engine.max.optimizer.greedy import DecodeResult
from focus.engine.max.optimizer.slots import Bounds, SlotSearch
from focus.engine.travel import TravelPolicy
from focus.policy import load_policy_set
from tests.support.shifts import fixture_shift
from tests.unit.test_crew_selection import _cut
from tests.unit.test_eligibility import bundle
from tests.unit.test_shifts import DAY, FALL, SPRING


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _calendar(days):
    return tuple(
        fixture_shift(DAY + timedelta(days=offset), n) for offset in range(days) for n in (1, 2, 3)
    )


def _search(policy, calendars, *, exhaustive=False, missing=(), retained=None):
    ctx, _ = _cut(policy, ("alex",))
    phase = SimpleNamespace(
        id="phase",
        line=1201,
        kind="WORK",
        elapsed_minutes=10,
        role_demands=(RoleDemand("T1", "MECHANIC", 1, bundle()),),
        retained_crew_from="prev" if retained else None,
    )
    ctx.phases[phase.id] = phase
    ctx.line_shifts = lambda line: list(calendars[line])
    shifts = {s.id: s for rows in calendars.values() for s in rows}
    pools = {k: SimpleNamespace(id=k) for k in shifts if k not in missing}
    ctx.pool_for = lambda team, s: pools.get(s if isinstance(s, str) else s.id)
    ctx.pool_members = lambda pool: ctx.members
    windows = {
        ("alex", s.id): PersonWindow(
            "alex", s.id, s.id, s.regular_windows, s.ot_windows, s.regular_cap, s.maximum_ot_minutes
        )
        for s in shifts.values()
    }
    ledger = DutyLedger(
        windows, TravelPolicy.from_policy(policy), {k: 1 for k in pools}, ("WORK", "TRAVEL")
    )
    result = DecodeResult(ledger)
    if retained and retained != "unknown":
        result.placements["prev"] = SimpleNamespace(shift_id=retained)
    return SlotSearch(ctx, result, exhaustive), phase


def _compare(policy, shifts, bounds, *, before=None, **kwargs):
    outcomes = []
    for exhaustive in (True, False):
        search, phase = _search(policy, {1201: shifts}, exhaustive=exhaustive, **kwargs)
        placement = search.find(phase, bounds, "assign", before=before)
        outcomes.append(
            (placement, search.result.paths_used, search.ledger.all_items(), search.ledger.bookings())
        )
        if exhaustive:
            assert not search._cutoffs
    assert outcomes[0] == outcomes[1]
    return outcomes[0][0]


def test_seek_matches_linear_on_arbitrary_cutoff_order_and_non_monotone_queries(policy):
    rng = Random(7690)
    search, _ = _search(policy, {})
    for n in (0, 1, 2, 15, 97, 2000):
        values = [rng.randint(-500, 500) for _ in range(n)]
        shifts = tuple(SimpleNamespace(cutoff_instant=v) for v in values)
        for floor in [-(10**12), 10**12, *values[:20], *(rng.randint(-510, 510) for _ in range(200))]:
            expected = next((i for i, v in enumerate(values) if v >= floor), len(shifts))
            assert search._first_shift(1201, shifts, floor) == expected


def test_lazy_per_line_seek_reuses_only_the_current_cut(policy):
    shifts = _calendar(120)
    calendars = {1201: shifts, 1202: shifts[::3]}
    search, p = _search(policy, calendars)
    assert not search._cutoffs and not search.result.paths_used
    rows = search.shifts(1201)
    assert search._first_shift(1201, rows, shifts[0].cutoff_instant) == 0
    assert not search._cutoffs
    assert search.result.paths_used == {"calendar"}
    last = shifts[-1]
    floor = last.cutoff_instant
    # No artificial lookahead truncates the last eligible day.
    booking, reason = search.find(p, Bounds(floor, floor, None, None), "late")
    assert reason == "" and booking.segments[0][0] == floor and booking.shift_id == last.id
    entry = search._cutoffs[1201]
    assert search._first_shift(1201, rows, floor + 1) == len(rows)
    assert search._first_shift(1201, rows, shifts[17].cutoff_instant) == 17
    assert search._cutoffs[1201] is entry and 1202 not in search._cutoffs
    other = search.shifts(1202)
    assert search._first_shift(1202, other, floor) == len(other)
    # Replacing a calendar must invalidate its prefix even if its length matches.
    replacement = rows[:1] + rows[:0:-1]
    assert search._first_shift(1201, replacement, floor) == 1
    assert search._cutoffs[1201] is not entry


@pytest.mark.parametrize("day", [DAY, SPRING, FALL])
def test_equal_cutoff_before_latest_and_concurrency_retain_exact_reasons(policy, day):
    shifts = tuple(fixture_shift(day, n) for n in (1, 2, 3))
    t = shifts[-1].cutoff_instant
    bounds = Bounds(t, t, None, None)
    booking, reason = _compare(policy, shifts, bounds, before=t + 1)
    assert reason == "" and booking.segments[0][0] == t
    assert _compare(policy, shifts, bounds, before=t) == (None, "NO_ELIGIBLE_SHIFT")
    assert _compare(policy, shifts, replace(bounds, start=t + 1)) == (None, "NO_ELIGIBLE_SHIFT")
    assert _compare(policy, shifts, replace(bounds, last=t - 1)) == (None, "CONCURRENCY_UNMET")
    assert _compare(policy, shifts, replace(bounds, latest=t + 9)) == (None, "AFTER_CS_HARD_LATEST")
    assert _compare(policy, shifts, bounds, missing={shifts[-1].id}) == (None, "POOL_MISSING")
    assert _compare(policy, (), bounds) == (None, "NO_ELIGIBLE_SHIFT")
    for retained in ("unknown", shifts[0].id):
        assert _compare(policy, shifts, bounds, retained=retained) == (
            None,
            "NO_FEASIBLE_PLACEMENT: WAIT_DUTY_INFEASIBLE",
        )


def test_overlapping_windows_and_decreasing_cutoffs_keep_original_priority(policy):
    previous = fixture_shift(DAY - timedelta(days=1), 3)
    a = fixture_shift(DAY, 1, site="A")
    floor = a.cutoff_instant
    b = replace(fixture_shift(DAY, 1, site="B"), cutoff_instant=floor - 10)
    c = fixture_shift(DAY, 1, site="C")
    d = fixture_shift(DAY, 2)
    shifts = (previous, a, b, c, d)
    bounds = Bounds(floor, floor, None, None)
    booking, _ = _compare(policy, shifts, bounds)
    assert booking.shift_id == a.id
    booking, _ = _compare(policy, shifts, bounds, missing={a.id})
    assert booking.shift_id == c.id
    booking, _ = _compare(policy, shifts, bounds, retained=c.id)
    assert booking.shift_id == c.id
    assert _compare(policy, shifts, bounds, before=d.start, missing={a.id, c.id}) == (
        None,
        "POOL_MISSING",
    )
    booking, _ = _compare(policy, shifts, replace(bounds, start=floor + 1))
    assert booking.shift_id == d.id
