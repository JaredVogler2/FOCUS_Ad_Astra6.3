"""Exact frontier parity, including the high-width all-ready case (R13.17)."""

import os
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from random import Random
from time import perf_counter
from types import SimpleNamespace

import pytest

from focus.contracts.runs import RoleDemand
from focus.data.qualifications import RequirementGroup
from focus.engine.frontier import ReadyReserve
from focus.engine.model import EngineContext
from tests.support.shifts import fixture_shift
from tests.unit.test_eligibility import authority, bundle, holding
from tests.unit.test_engine_context import snapshot

__all__ = ["snapshot"]


def _scan(ctx, ids, pool):
    """Direct full-frontier definition, without interned classes or cached counts."""
    shift = ctx.shifts[pool.shift_id]
    end = max([shift.end, *(b for _, b in shift.ot_windows)])
    seen = set()
    counts = Counter()
    for ident in ids:
        phase = ctx.phases[ident]
        req = ctx.eligibility.requirements[phase.job]
        if req.state == "unknown" or ctx.job_floor(phase.job)[0] > shift.cutoff_instant:
            continue
        if ctx.calendar.eligible(phase.line, shift).status != "allowed":
            continue
        for role in phase.role_demands:
            b = role.bundle
            if role.team != pool.team or not role.count or not b or b.census == "unknown":
                continue
            key = (role.role, b.census, b.groups, req.groups if role.role == "MECHANIC" else ())
            if key not in seen:
                seen.add(key)
                counts.update(
                    ctx.eligibility.rare_holders(
                        ctx.pool_members(pool.id), b, (shift.start, end), ctx._rare_max
                    )
                    or ()
                )
    return counts


def _expected(ctx, ids):
    return {
        (person, pool.shift_id): n
        for pool in ctx.pools.values()
        for person, n in _scan(ctx, ids, pool).items()
    }


@pytest.mark.parametrize("purpose", ("EXECUTABLE", "FORECAST"))
def test_current_reserve_matches_full_scan_on_admitted_cut(snapshot, purpose):
    ctx = EngineContext.from_snapshot(snapshot, purpose)
    ids = [p.id for p in ctx.open_phases]
    rng = Random(15350)
    active = set()
    ctx.reset_ready()
    for _ in range(30):
        added = rng.choices(ids, k=rng.randrange(1, 10))
        removed = rng.choices(ids, k=rng.randrange(1, 10))
        ctx.update_ready(added, removed)
        active.difference_update(removed)
        active.update(added)
        assert dict(ctx.crew_reserve()) == _expected(ctx, active)
    # Interrupted trial, then a re-decode starting with a different frontier.
    ctx.reset_ready()
    assert not ctx.crew_reserve()
    ctx.update_ready(ids, ())
    assert dict(ctx.crew_reserve()) == _expected(ctx, ids)
    ctx.update_ready((), ids)
    assert not ctx.crew_reserve()
    ctx.update_ready(active, ())
    assert dict(ctx.crew_reserve()) == _expected(ctx, active)


@dataclass(slots=True)
class _Phase:
    id: str
    job: str
    line: int
    role_demands: tuple[RoleDemand, ...]


def _fixture(n, *, stagger=False, revoked=False):
    """Small synthetic frontier with real shift windows and certification authority."""
    teams = ("A", "B", "C", "D")
    start = date(2026, 10, 26)
    shifts = [fixture_shift(start + timedelta(days=i), s) for i in range(16) for s in (1, 2, 3)]
    pools = {
        (team, s.id): SimpleNamespace(id=(team, s.id), team=team, shift_id=s.id)
        for team in teams
        for s in shifts
    }
    roles = {team: (RoleDemand(team, "MECHANIC", 1, bundle(("ALT", "SPECIAL"))),) for team in teams}
    phases = {}
    requirements = {}
    approvals = [
        SimpleNamespace(
            state="required",
            groups=(RequirementGroup(("ALT", "SPECIAL"), "APPROVED_ALTERNATIVE", str(i), f"auth-{i}"),),
        )
        for i in range(2)
    ]
    floors = {}
    for i in range(n):
        ident = f"p{i}"
        # Every line has all four teams represented. The large case has 7,000 per line.
        line = 1301 + (i // 4) % 50
        phases[ident] = _Phase(ident, ident, line, roles[teams[i % 4]])
        requirements[ident] = approvals[(i // 8) % 2 if stagger else 0]
        if stagger:
            # Inclusive cutoff and the minute after it, plus a job beyond the horizon.
            floors[ident] = shifts[(i // 4) % len(shifts)].cutoff_instant + (i // 12) % 2

    def eligible(line, shift):
        closed = stagger and (line + shift.start_date.day) % 3 == 0
        return SimpleNamespace(status="denied" if closed else "allowed")

    revocations = ((shifts[2].start - 1, shifts[4].end),) if revoked else ()
    eligibility = authority(
        *(holding(t, "ALT", shifts[0].start, None, windows=revocations) for t in teams),
        requirements=requirements,
    )
    return SimpleNamespace(
        phases=phases,
        open_phases=phases.values(),
        eligibility=eligibility,
        calendar=SimpleNamespace(eligible=eligible),
        job_floor=lambda job: (floors.get(job, shifts[0].start), ()),
        shifts={s.id: s for s in reversed(shifts)},
        pools=pools,
        pool_members=lambda key: (key[0], key[0] + "-other"),
        _rare_max=2,
        _book=SimpleNamespace(person_pool=lambda p, s: (p, s) if (p, s) in pools else None),
    )


def test_staggered_eligibility_revocation_distinct_approvals_and_rollback():
    rng = Random(5007500)
    results = []
    for revoked in (False, True):
        ctx = _fixture(400, stagger=True, revoked=revoked)
        reserve = ReadyReserve(ctx)
        ids = list(ctx.phases)
        reserve.update_ready(ids, ())
        expected = _expected(ctx, ids)
        assert dict(reserve) == expected
        assert max(expected.values()) == 2
        results.append(expected)
        # Remove groups in different orders and roll back to the first state.
        rng.shuffle(ids)
        for removed in (ids[:300], ids[:398], ids):
            reserve.update_ready((), removed + removed)
            assert dict(reserve) == _expected(ctx, set(ids).difference(removed))
            reserve.update_ready(removed + removed, ())
            assert dict(reserve) == expected
    original, changed = results
    assert changed and changed.items() < original.items()


class _Counted(ReadyReserve):
    adjustments = 0

    def _adjust(self, view, ordinal, delta):
        self.adjustments += 1
        super()._adjust(view, ordinal, delta)


@pytest.mark.benchmark
def test_frontier_work_is_linear_for_repeated_demands():
    """Run FOCUS_BENCHMARK=1 pytest -s -k frontier_work for 350,000 ready phases."""
    size = 350000 if os.environ.get("FOCUS_BENCHMARK") == "1" else 7000
    ctx = _fixture(size)
    shift = min(ctx.shifts.values(), key=lambda s: s.start)
    pools = tuple((t, shift.id) for t in ("A", "B", "C", "D"))
    started = perf_counter()
    reserve = _Counted(ctx)
    built = perf_counter()
    reserve.update_ready(ctx.phases, ())
    added = perf_counter()
    hits = 0
    for i, ident in enumerate(ctx.phases):
        hits += reserve.get(pools[i % 4], 0)
        reserve.update_ready((), (ident,))
    finished = perf_counter()
    assert hits == size and not reserve
    # First and last contribution per team. A team-wide rescan would visit
    # n*(n+1)/2 ready IDs per team for the identical query sequence.
    assert reserve.adjustments == 8
    per_team = size // 4
    print(
        f"phases={size} teams=4 hits={hits} adjustments={reserve.adjustments} "
        f"reference_visits={4 * per_team * (per_team + 1) // 2} "
        f"build_s={built - started:.4f} add_s={added - built:.4f} read_remove_s={finished - added:.4f}"
    )
