"""A36, A41 and R13.17 on the actual admitted fixture and synthetic validity changes."""

from dataclasses import replace
from datetime import timedelta
from random import Random
from unittest.mock import patch

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.workforce import LockedDuty
from focus.engine.model import EngineContext
from focus.policy import load_policy_set
from focus.timebase import from_minute

S1 = "DEMO:2026-10-26:S1"
SEED = 130017


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("crew-cut"))
    sources = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), sources, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "crew-context")
    result = acquire_admit(request, deps)
    assert result.head_moved, result.reject_code
    return rebuild_from_run(
        result.run_id, sources, deps.policy, request.code_ref, settings=cfg, policy_set=deps.policy_set
    )


def _person(snapshot, native):
    return snapshot.sections["workforce"].by_native["fixture-demo", "DEMO-" + native]


def _phase(ctx, line, soi):
    ident = ctx.snapshot.census.job_index[line, f"DEMO-{line}-{soi}"]
    return ctx.phases[ctx.snapshot.sections["phase_index"].start_node(ident)]


def _variant(snapshot, **sections):
    return replace(snapshot, sections={**snapshot.sections, **sections})


def test_policy_and_scope_must_match(snapshot):
    with pytest.raises(ValueError, match="INVALID_PURPOSE"):
        EngineContext.from_snapshot(snapshot, "DRAFT")
    for other in (replace(snapshot, policy=None), replace(snapshot, policy_id="POL-" + "1" * 64)):
        with pytest.raises(ValueError, match="POLICY_MISMATCH"):
            EngineContext.from_snapshot(other)
    with pytest.raises(ValueError, match="SNAPSHOT_INCOMPLETE"):
        EngineContext.from_snapshot(replace(snapshot, sections={}))
    with pytest.raises(ValueError, match="POOL_SNAPSHOT_MISMATCH"):
        EngineContext.from_snapshot(replace(snapshot, source_run_id="RUN-" + "f" * 64))


def test_purpose_pools_and_calendar_are_the_admitted_authority(snapshot):
    actual = EngineContext.from_snapshot(snapshot)
    forecast = EngineContext.from_snapshot(snapshot, "FORECAST")
    scenario = EngineContext.from_snapshot(snapshot, "SCENARIO")
    assert actual.policy is snapshot.policy
    assert actual.eligibility.snapshot_id == snapshot.id
    assert actual.eligibility.policy_sha == snapshot.policy.content_sha
    s1 = actual.shifts[S1]
    assert actual.pool_for("PROD-A", S1) is actual.pool_for("PROD-A", s1)
    assert actual.pool_for("prod-a", s1) is None
    assert actual.pool_for("PROD-A", "absent-shift") is None
    assert not actual.pool_members("absent-pool")
    assert actual.line_shifts(1301) == actual.calendar.line_shifts(1301, actual.cutoff_minute)
    assert all(actual.calendar.eligible(1301, s).status == "allowed" for s in actual.line_shifts(1301))
    assert not actual.line_shifts(9000)
    for ctx in (actual, forecast, scenario):
        for pool in ctx.pools.values():
            assert ctx.pool_members(pool.id) == pool.purpose_members[ctx.purpose]
            assert ctx.pool_caps[pool.id] == pool.activation_cap[ctx.purpose]
            assert len(ctx.pool_members(pool.id)) == pool.cap_denominator_n[ctx.purpose]
            for person in ctx.pool_members(pool.id):
                window = ctx.windows[person, pool.shift_id]
                shift = ctx.shifts[pool.shift_id]
                assert window.regular == shift.regular_windows
                assert window.regular_cap == shift.regular_cap
                assert not window.ot and not window.ot_cap
                assert window.pool_id == pool.id
    assert scenario.windows == forecast.windows
    assert scenario.pool_caps == forecast.pool_caps
    mhe = actual.pool_for("MHE", s1)
    assert actual.pool_caps[mhe.id] == 0
    assert len(forecast.pool_members(mhe.id)) == 10 and forecast.pool_caps[mhe.id] == 8
    bundle = _phase(forecast, 1306, "MHE6").role_demands[0].bundle
    for person in forecast.pool_members(mhe.id):
        assert (person, S1) not in actual.windows
        assert forecast.qualifies(person, bundle, s1.start, s1.end)


def test_a41_applicable_certs_and_frontier_refresh(snapshot):
    ctx = EngineContext.from_snapshot(snapshot)
    shift = ctx.shifts[S1]
    assert ctx.eligibility.team_demand["PROD-A"] == {"A", "B", "C"}
    for person, expected in (("A1-01", 1), ("A1-07", 3), ("A1-08", 1)):
        ident = _person(snapshot, person)
        assert ctx.usable_applicable(ident, "PROD-A", shift.start, shift.end) == expected
    qa = [p.id for p in ctx.phases.values() if p.kind in ("IP_QA", "FINAL_QA")]
    assert len(qa) > 1
    expected = {(_person(snapshot, p), S1): 1 for p in ("Q1-01", "Q1-02")}
    assert ctx.crew_reserve() == {}
    with patch.object(ctx.eligibility, "rare_holders", wraps=ctx.eligibility.rare_holders) as tested:
        ctx.set_ready(S1, qa)
        assert ctx.crew_reserve() == expected
        ctx.set_ready(S1, reversed(qa))
        assert tested.call_count == 1
        ctx.set_ready(S1, [_phase(ctx, 1301, "A1").id])
        assert tested.call_count == 2
        assert ctx.crew_reserve() == {}
        ctx.set_ready(S1, qa)
        ctx.set_ready(S1, ())
        assert ctx.crew_reserve() == {}


def test_qualifies_within_memo_is_exact(snapshot):
    """Fixed seed 130017. A real cert is briefly withdrawn, then restored during S1."""
    original = EngineContext.from_snapshot(snapshot)
    shift = original.shifts[S1]
    person = _person(snapshot, "A1-01")
    req = _phase(original, 1301, "A1").role_demands[0].bundle
    t = shift.start
    window = t, shift.ot_windows[-1][1]
    assert original.qualifies_within(person, req, window, t, t + 1)
    with patch.object(original.eligibility, "check_bundle", side_effect=AssertionError("memo missed")):
        assert original.qualifies_within(person, req, window, t + 240, t + 280)
    facts = snapshot.sections["qualifications"]
    gap = from_minute(t + 120), from_minute(t + 240)
    changed = replace(
        facts,
        holdings=tuple(
            replace(h, revoked_windows=(gap,)) if h.person == person and h.cert == "A" else h
            for h in facts.holdings
        ),
    )
    ctx = EngineContext.from_snapshot(_variant(snapshot, qualifications=changed))
    assert not ctx.qualifies(person, req, *window)
    assert ctx.qualifies_within(person, req, window, t + 10, t + 120)
    assert not ctx.qualifies_within(person, req, window, t + 119, t + 121)
    assert ctx.qualifies_within(person, req, window, t + 240, t + 250)
    assert not ctx.qualifies_within(person, req, (t, t + 120), t + 140, t + 160)
    assert not ctx.qualifies_within(person, None, window, t + 1, t + 3)
    with pytest.raises(ValueError, match="INTERVAL_EMPTY_OR_REVERSED"):
        original.qualifies_within(person, req, window, t, t)
    rng = Random(SEED)
    people = sorted(ctx.pool_members(ctx.pool_for("PROD-A", S1).id))
    tested = set()
    for _ in range(500):
        p = rng.choice(people)
        start = rng.randrange(*window)
        end = rng.randint(start + 1, window[1])
        answer = ctx.qualifies(p, req, start, end)
        tested.add(answer)
        assert ctx.qualifies_within(p, req, window, start, end) == answer
    assert tested == {True, False}


def test_a36_physical_carry_in_keeps_previous_shift_and_ledger_isolation(snapshot):
    workforce = snapshot.sections["workforce"]
    person = _person(snapshot, "A1-01")
    at = snapshot.cutoff
    locked = LockedDuty(
        "cross-night",
        person,
        at - timedelta(minutes=10),
        at + timedelta(minutes=20, seconds=2),
        "TOOL",
        None,
        "fixture-source",
    )
    capacity = {"meter": 1}
    ctx = EngineContext.from_snapshot(
        _variant(snapshot, workforce=replace(workforce, locked_duty=(locked,))), tool_capacity=capacity
    )
    capacity.clear()
    ledger = ctx.new_ledger()
    other = ctx.new_ledger()
    (item,) = ledger.all_items()
    assert item.locked and item.kind == "TOOL"
    assert item.shift_id == "DEMO:2026-10-25:S3" and item.pool_id is None
    assert not item.location_known and item.line is None
    start = ctx.shifts[S1].regular_windows[0][0]
    assert (item.start, item.end) == (ctx.cutoff_minute - 10, ctx.cutoff_minute + 21)
    pool = ctx.pool_for("PROD-A", S1)
    problem = ledger.person_conflict(person, S1, pool.id, ((start, start + 15, False),))
    assert problem.code == "PERSON_OVERLAP"
    ledger.tools.reserve("one", ("meter",), start, start + 15)
    assert ledger.tools.check("meter", start, start + 15) == "TOOL_UNAVAILABLE"
    assert other.tools.check("meter", start, start + 15) is None
    assert other.all_items() == ledger.all_items()


def test_executable_refuses_contradictory_origin(snapshot):
    workforce = snapshot.sections["workforce"]
    person = _person(snapshot, "A1-01")
    people = dict(workforce.people)
    people[person] = replace(people[person], synthetic=True)
    with pytest.raises(ValueError, match="INVALID_EXECUTABLE_MEMBER"):
        EngineContext.from_snapshot(_variant(snapshot, workforce=replace(workforce, people=people)))


def test_a36_current_shift_carry_in_counts_against_its_own_pool(snapshot):
    workforce = snapshot.sections["workforce"]
    person = _person(snapshot, "A1-01")
    start = snapshot.cutoff + timedelta(minutes=15)
    duty = LockedDuty(
        "wait", person, start, start + timedelta(minutes=10), "WAIT", 1301, "fixture-source"
    )
    ctx = EngineContext.from_snapshot(
        _variant(snapshot, workforce=replace(workforce, locked_duty=(duty,)))
    )
    pool = ctx.pool_for("PROD-A", S1)
    ledger = ctx.new_ledger()
    (item,) = ledger.shift_items(person, S1)
    assert item.kind == "WAIT" and item.locked and item.pool_id == pool.id
    assert ledger.active(pool.id) == {person}
    assert ledger.duty_minutes(person, S1) == (10, 0)
