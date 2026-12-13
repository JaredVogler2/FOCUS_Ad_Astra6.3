"""C27 and T15. Verify phase ordering independently of the plan acceptance objective."""

from collections import Counter
from dataclasses import replace
from datetime import date
from decimal import Decimal, localcontext
from fractions import Fraction
from random import Random
from types import SimpleNamespace

import pytest

from focus.calendar import ShiftPolicy, build_shift
from focus.config import load_settings
from focus.economics.registry import EconomicsRegistry
from focus.economics.types import AircraftEconomics
from focus.engine.max.optimizer.urgency import COD_DECAY, OpenClock, cost_of_delay, long_waits
from focus.policy import PolicyError, load_policy_set

LINE = 1303


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _term(line=LINE, due=30000):
    return AircraftEconomics(
        line=line,
        status="KNOWN",
        authority="ASSUMED",
        customer_code="DEMO",
        minor_model=8,
        selector="CUSTOMER_MODEL",
        term_id="TEST",
        term_version=1,
        contract_key=None,
        daily_rate_text="80000",
        daily_rate_cents=Fraction(8_000_000),
        curve="LINEAR_DAILY",
        cap_cents=None,
        accrued_floor_cents=None,
        cs744_unload=None,
        due_proxy_date=None,
        due_minute=due,
        reasons=(),
    )


def _ctx(policy, rows, calendars, cutoff=0):
    lookups = Counter()

    def shifts(line):
        lookups[line] += 1
        return calendars[line]

    return SimpleNamespace(
        policy=policy,
        open_phases=tuple(SimpleNamespace(id=i, line=line) for i, line, _ in rows),
        tails={i: tail for i, _, tail in rows},
        line_shifts=shifts,
        lookups=lookups,
        cutoff_minute=cutoff,
    )


def _shift(*ranges, ot=()):
    return SimpleNamespace(regular_windows=ranges, ot_windows=ot)


def test_cod_decay_table_pinned():
    with localcontext(prec=64):
        expected = tuple(round((-Decimal(i) / 4).exp() * 1_000_000) for i in range(59))
    assert COD_DECAY == expected
    assert all(type(v) is int for v in COD_DECAY)
    assert COD_DECAY[:5] == (1000000, 778801, 606531, 472367, 367879)
    assert COD_DECAY[-1] == 1


def test_t15_cod_decay_steps(policy):
    slacks = (-1, 0, 359, 360, 1440, 20880, 21239, 21240)
    expected = (1000000, 1000000, 1000000, 778801, 367879, 1, 1, 0)
    term = _term()
    registry = EconomicsRegistry({LINE: term}, policy)
    weights = registry.derive_priority_weights({LINE: term.due_minute + 1})
    rows = [(str(n), LINE, 75) for n in slacks]
    ctx = _ctx(policy, rows, {LINE: [_shift((0, term.due_minute + 500))]})
    seed = SimpleNamespace(start_of=lambda phase: term.due_minute - 75 - int(phase.id))
    costs = cost_of_delay(ctx, registry, seed, weights)
    assert costs == {str(slack): 8_000_000 * step for slack, step in zip(slacks, expected, strict=True)}
    assert costs["1440"] == 2_943_032_000_000
    assert ctx.lookups == {LINE: 1}


def test_cost_of_delay_decay_table(policy):
    term = _term(due=509)
    registry = EconomicsRegistry({LINE: term}, policy)
    ctx = _ctx(
        policy, [("placed", LINE, 100), ("unplaced", LINE, 100)], {LINE: [_shift((0, 999))]}, cutoff=-1
    )
    weights = registry.derive_priority_weights({})
    # Zero is an actual placement, not a missing start. Exactly one minute separates steps.
    ctx.tails.update({"placed": 150, "unplaced": 150})
    seed = SimpleNamespace(placements={"placed": SimpleNamespace(start=0)})
    assert cost_of_delay(ctx, registry, seed, weights) == {
        "placed": 8_000_000 * 1_000_000,
        "unplaced": 8_000_000 * 778_801,
    }


def test_steering_uses_unrounded_positive_marginal_only(policy):
    terms = {
        1: replace(_term(1), daily_rate_text="0.0001", daily_rate_cents=Fraction(1, 100)),
        2: replace(_term(2), status="UNKNOWN", daily_rate_text=None, daily_rate_cents=None),
        3: replace(_term(3), curve="UNSUPPORTED"),
        4: replace(_term(4), status="ZERO", daily_rate_text="0", daily_rate_cents=Fraction(0)),
        5: _term(5, due=None),
        6: _term(6),
        7: _term(7),
        8: _term(8),
    }
    registry = EconomicsRegistry(terms, policy)
    weights = registry.derive_priority_weights({1: 30000 - 1439, 6: 30000 - 1441})
    del weights[7]
    ctx = _ctx(policy, [(str(line), line, 1) for line in range(1, 10)], {1: [], 8: []})
    # With no regular capacity left, the tail has no slack at any future due instant.
    costs = cost_of_delay(ctx, registry, SimpleNamespace(start_of=lambda phase: None), weights)
    assert weights[1].marginal_cents == Fraction(1, 144000)
    assert weights[8].basis.startswith("COMPLETION_UNKNOWN")
    assert costs == {"1": 6, "8": 8_000_000 * 1_000_000}
    assert ctx.lookups == {1: 1, 8: 1}


def test_clock_walks_real_windows_preserving_breaks_line_holes_and_due_cutoff(policy):
    shifts = [
        _shift((0, 10), (20, 30), ot=((30, 50),)),
        _shift((100, 120), (150, 160)),
    ]
    ctx = _ctx(policy, [("phase", LINE, 10)], {LINE: shifts}, cutoff=5)
    clock = OpenClock(ctx, LINE)
    phase = ctx.open_phases[0]
    assert clock.latest_start(phase, due=190) == 150
    assert clock.latest_start(phase, due=154) == 114
    assert clock.latest_start(phase, due=125) == 110
    assert clock.latest_start(phase, due=100) == 20
    assert clock.latest_start(phase, due=50) == 20
    assert clock.latest_start(phase, due=25) == 5
    assert clock.latest_start(phase, due=15) == 5
    assert clock.latest_start(phase, due=0) == 0
    with pytest.raises(ValueError, match="PHASE_LINE_MISMATCH"):
        clock.latest_start(SimpleNamespace(id="phase", line=1304), due=50)


@pytest.mark.parametrize("day,opened", [(date(2026, 10, 31), 400), (date(2026, 3, 7), 300)])
def test_clock_indexes_physical_minutes_through_dst_changes(policy, day, opened):
    shift = build_shift(day, 3, ShiftPolicy.from_policy(policy), "DEMO")
    work = [t for a, b in shift.regular_windows for t in range(a, b)]
    assert len(work) == opened
    rows = [(str(tail), LINE, tail) for tail in range(1, opened + 1)]
    ctx = _ctx(policy, rows, {LINE: [shift]}, cutoff=shift.start - 30)
    clock = OpenClock(ctx, LINE)
    assert [clock.latest_start(p, shift.end + 60) for p in ctx.open_phases] == list(reversed(work))


def test_index_matches_random_minute_by_minute_walk(policy):
    rng = Random(14015)
    for _ in range(40):
        ranges = []
        for _ in range(12):
            a = rng.randrange(-50, 300)
            ranges.append((a, a + rng.randint(1, 50)))
        cutoff = rng.randrange(-30, 80)
        minute_set = {t for a, b in ranges for t in range(a, b) if t >= cutoff}
        rows = [(str(i), LINE, rng.randrange(0, 240)) for i in range(50)]
        ctx = _ctx(policy, rows, {LINE: [_shift(*ranges[::2]), _shift(*ranges[1::2])]}, cutoff)
        clock = OpenClock(ctx, LINE)
        for phase in ctx.open_phases:
            due = rng.randrange(-50, 380)
            minutes = sorted(t for t in minute_set if t < due)
            tail = ctx.tails[phase.id]
            expected = due if not tail else minutes[-tail] if len(minutes) >= tail else min(cutoff, due)
            assert clock.latest_start(phase, due) == expected


def test_step_is_policy_driven_and_unknown_tables_refused(policy):
    term = _term(due=101)
    registry = EconomicsRegistry({LINE: term}, policy)
    weights = registry.derive_priority_weights({})
    seed = SimpleNamespace(start_of=lambda phase: 0)
    ctx = _ctx(policy, [("job", LINE, 1)], {LINE: [_shift((0, 101))]})
    key = "economics.cod_step_minutes"
    ctx.policy = replace(policy, values={**policy.values, key: replace(policy.raw(key), value=100)})
    assert cost_of_delay(ctx, registry, seed, weights) == {"job": 8_000_000 * 778801}
    for field, value in [(key, 0), (key, -1), ("economics.cod_decay_table", "OTHER")]:
        ctx.policy = replace(
            policy, values={**policy.values, field: replace(policy.raw(field), value=value)}
        )
        with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
            cost_of_delay(ctx, registry, seed, weights)


def test_wait_targets_are_strict_bounded_and_deterministic():
    waits = {"b": 481, "a": 481, "z": 1000, "boundary": 480, "short": 1}
    assert long_waits(SimpleNamespace(waits=waits)) == ("z", "a", "b")
    assert long_waits(SimpleNamespace(waits=dict(reversed(waits.items()))), 2) == ("z", "a")
    assert long_waits(SimpleNamespace(waits=waits), 0) == ()
    many = {str(n): 500 + n for n in range(60)}
    assert long_waits(SimpleNamespace(waits=many)) == tuple(str(n) for n in range(59, 19, -1))
