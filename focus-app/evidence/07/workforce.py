"""Exercise the same frozen fixture before and at attendance arrival on stub shifts."""

from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.pools import build_pools
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.policy import load_policy_set
from tests.support.shifts import Requirements, fixture_shift


def trial(root, minutes):
    cfg = load_settings({})
    store = FixtureStore(root / str(minutes))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    cut = FIXTURE_CLOCK.now() - timedelta(minutes=minutes)
    result = acquire_admit(AcquireRequest("fixture", cfg.scope_key, cut, "gate-07"), deps)
    snapshot = rebuild_from_run(
        result.run_id, repo, deps.policy, "fixture-v1", settings=cfg, policy_set=deps.policy_set
    )
    manifest = strict_loads(repo.read_evidence(result.run_id).manifest)
    facts = snapshot.sections["workforce"]
    shifts = tuple(
        fixture_shift(cut.date() + timedelta(days=offset), number)
        for offset in (-1, 0, 1, 2)
        for number in (1, 2, 3)
    )
    result_pools = build_pools(
        facts,
        shifts,
        shifts[-1].start_date,
        Requirements(),
        snapshot.census,
        deps.policy,
        cutoff=cut,
        run_id=result.run_id,
        site="DEMO",
    )
    pools = {(p.key.shift_date, p.key.shift_number, p.team): p for p in result_pools.book.pools()}
    assert len(pools) == len(result_pools.book.pools())
    assert len(facts.attendance) == (0 if minutes else 41)
    day = cut.date()
    assert {s for d, s, _ in pools if d < day} == {3}
    print(cut, "attendance", len(facts.attendance), result.snapshot_id)
    for row in manifest["projection_manifest"]["tables"]:
        print(row["table"], row["rows"], row["sha256"])

    def check(offset, shift, team, expected, exclusion=None):
        pool = pools[(day + timedelta(days=offset), shift, team)]
        figures = tuple(
            (pool.cap_denominator_n[k], pool.activation_cap[k]) for k in ("EXECUTABLE", "FORECAST")
        )
        assert figures == expected, (team, shift, figures)
        if exclusion:
            who, reason = exclusion
            (match,) = [person for (_, native), person in facts.by_native.items() if native == who]
            assert [(person, code) for person, code, _ in pool.excluded] == [(match, reason)]
        return pool

    capacity = ((8, 6), (8, 6)) if minutes else ((7, 5), (7, 5))
    today = check(0, 1, "PROD-A", capacity, None if minutes else ("DEMO-A1-03", "ABSENT"))
    assert today.unknown_availability == 0
    members = [m for m in result_pools.book.member_rows if m.pool_id == today.id and m.executable]
    assert len(members) == capacity[0][0]
    assert sum(m.admitted_presence for m in members) == (0 if minutes else 7)
    assert today.basis == ("ROSTER" if minutes else "ROSTER+ATTENDANCE")
    assert not any(g.code == "ATTENDANCE_FEED_EMPTY" for g in result_pools.gaps)
    if not minutes:
        check(2, 1, "PROD-A", ((7, 5), (7, 5)), ("DEMO-A1-06", "LEAVE"))
        check(0, 3, "PROD-A", ((3, 2), (3, 2)))
        check(0, 3, "QA", ((2, 1), (2, 1)))
        for shift in range(1, 4):
            check(0, shift, "PROD-B", ((4, 3), (4, 3)))
    for offset in range(3):
        for shift in range(1, 4):
            for team in ("MHE", "PSC", "TST"):
                check(offset, shift, team, ((0, 0), (10, 8)))
    print(
        "PROD-A S1",
        capacity,
        "basis",
        today.basis,
        "confirmed",
        sum(m.admitted_presence for m in members),
        "pools",
        len(pools),
    )
    return result.snapshot_id


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        assert trial(Path(temp), 20) != trial(Path(temp), 0)
