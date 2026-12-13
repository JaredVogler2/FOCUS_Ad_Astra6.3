"""Isolated A146 start-sweep trial. No production dispatch or native ledger mutations."""

from collections import Counter
from random import Random
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus import native
from focus.engine.max.optimizer import slots
from tests.native.test_ledger import SEEDS, PythonLedger, compare_ledger, snapshot

__all__ = ["snapshot"]

_REFERENCE = slots._possible


@pytest.fixture(scope="module")
def kernel():
    module = pytest.importorskip("focus_native")
    assert type(module.PROTOCOL) is int and module.PROTOCOL == native.PROTOCOL == 3
    if not hasattr(module, "candidate_starts"):
        pytest.skip("Installed wheel lacks the optional candidate_starts trial")
    return module


class SweepTrial:
    """Replace only the event sweep inside _possible for a scoped test."""

    def __init__(self, module):
        self.kernel = module
        self.calls = Counter()

    def possible(self, ctx, ledger, phase, shift, pool, first, last, cache=None):
        args = ctx, ledger, phase, shift, pool, first, last, cache
        role = phase.role_demands[0]
        if len(phase.role_demands) != 1 or not role.bundle or role.bundle.census == "unknown":
            self.calls["unsupported_role"] += 1
            yield from _REFERENCE(*args)
            return

        # Same input authority and empty-result invalidation as slots._possible.
        people = ctx.pool_members(pool)
        counted = "WORK" in ledger.counted_kinds
        cap = ledger.pool_caps.get(pool)
        if cache:
            key = (
                pool,
                shift.id,
                phase.line,
                phase.elapsed_minutes,
                first,
                last,
                role.count,
                role.bundle.census,
                role.bundle.groups,
                people,
                cap,
                counted,
            )
            revision = ledger.pool_revision(pool)
            empty = cache._empty.get(key)
            if empty is not None and empty[0] is shift and empty[1] == revision:
                self.calls["cached_empty"] += 1
                return
        active, room = frozenset(), role.count
        if counted:
            if ledger.pool_caps[pool] < role.count:
                self.calls["cap_gate"] += 1
                return
            active = ledger.active(pool)
            room = cap - len(active)
            if room <= 0:
                people = people.intersection(active)
        if len(people) < role.count:
            self.calls["crew_gate"] += 1
            return
        window = (shift.start, shift.ot_windows[-1][1] if shift.ot_windows else shift.end)
        members = []
        for person in people:
            qualifications = (
                cache.intervals(person, role.bundle, window)
                if cache
                else ctx.eligibility.bundle_intervals(person, role.bundle, window)
            )
            if not qualifications:
                continue
            ranges = (
                cache.free(person, shift, phase, first, last + 1)
                if cache
                else tuple(slots._free(ledger, person, shift, phase, first, last + 1))
            )
            members.append((person in active, ranges, qualifications))

        bounds = first, last, phase.elapsed_minutes, role.count, room
        result = self.kernel.candidate_starts(bounds, shift.regular_windows, tuple(members))
        if result is None:
            self.calls["unsupported_input"] += 1
            yield from _REFERENCE(*args)
            return
        possible, spans = result
        self.calls["rust"] += 1
        if cache and not possible:
            cache._remember(cache._empty, key, (shift, revision))
        for left, right in spans:
            yield from range(left, right)


def _ledger_trial(kernel, snapshot, seed):
    trial = SweepTrial(kernel)
    # The reference visits every minute, bypassing _possible entirely. Only
    # the control's accelerated SlotSearch invokes the temporary replacement.
    with patch.object(slots, "_possible", trial.possible):
        counts = compare_ledger(snapshot, seed, PythonLedger)
    assert trial.calls["rust"] > 0
    assert trial.calls["unsupported_input"] == trial.calls["unsupported_role"] == 0
    return counts, trial.calls


@pytest.mark.parametrize("seed", SEEDS)
def test_rust_sweep_inside_python_ledger_against_exhaustive_python(kernel, snapshot, seed):
    _ledger_trial(kernel, snapshot, seed)


def _oracle(bounds, regular, people):
    """A minute grid independent of event counters and the Rust interval algorithm."""
    first, last, elapsed, demand, room = bounds
    possible, starts = False, []
    for t in range(first, last + 1):
        available = [
            active
            for active, free, qualifications in people
            if any(a <= t < b for a, b in free)
            and any(a <= t and t + elapsed <= b for a, b in qualifications)
        ]
        if len(available) >= demand and sum(available) + room >= demand:
            possible = True
            if any(a <= t < b for a, b in regular):
                starts.append(t)
    return possible, starts


def _exercise(kernel, args):
    result = kernel.candidate_starts(*args)
    assert result is not None, args
    possible, spans = result
    assert type(possible) is bool
    assert all(type(a) is type(b) is int and a < b for a, b in spans)
    assert (possible, [t for a, b in spans for t in range(a, b)]) == _oracle(*args)


def _ranges(rng, first, stop, count):
    return tuple(
        sorted(
            (a, rng.randint(a + 1, stop)) for a in (rng.randrange(first, stop) for _ in range(count))
        )
    )


@pytest.mark.parametrize("seed", SEEDS)
def test_random_overlapping_alternatives_and_activation_room(kernel, seed):
    rng = Random(seed)
    for _ in range(250):
        first = rng.choice((-55, 0, 29_883_495))
        stop = first + rng.randint(1, 90)
        elapsed, demand = rng.randint(1, 20), rng.randint(1, 4)
        people = tuple(
            (
                bool(rng.getrandbits(1)),
                _ranges(rng, first, stop, rng.randrange(6)),
                _ranges(rng, first - 5, stop + elapsed, rng.randrange(6)),
            )
            for _ in range(rng.randint(1, 10))
        )
        regular = ((first - 1, first + 12), (first + 15, first + 45), (first + 60, stop + 65))
        args = (first, stop - 1, elapsed, demand, rng.randint(-1, 4)), regular, people
        _exercise(kernel, args)


@pytest.mark.parametrize(
    ("first", "regular", "qualifications"),
    [
        (-(1 << 63), ((0, 10),), ((0, 10),)),
        ((1 << 63) - 11, ((0, 10),), ((0, 10),)),
        (0, ((5, 10),), ((0, 4), (4, 8))),
        (0, ((5, 10),), ((0, 5),)),
        (0, ((0, 10),), ((0, 7), (3, 10))),
        (0, (), ((0, 10),)),
    ],
)
def test_boundaries_adjacent_holdings_and_break_only_possibility(
    kernel, first, regular, qualifications
):
    def shift(ranges):
        return tuple((first + a, first + b) for a, b in ranges)

    _exercise(
        kernel,
        (
            (first, first + 9, 5, 1, 0),
            shift(regular),
            ((True, shift(((0, 10),)), shift(qualifications)),),
        ),
    )


_BOUNDS = (0, 9, 5, 1, 0)
_ONE = ((0, 10),)
_MEMBER = (True, _ONE, _ONE)


@pytest.mark.parametrize(
    "args",
    [
        ((_BOUNDS[0], 9, 5, True, 0), _ONE, (_MEMBER,)),
        ((0, 1 << 200, 5, 1, 0), _ONE, (_MEMBER,)),
        ((0, 4096, 5, 1, 0), _ONE, (_MEMBER,)),
        ((0, 9, 0, 1, 0), _ONE, (_MEMBER,)),
        ((9, 1, 1, 1, 0), _ONE, (_MEMBER,)),
        ((0, (1 << 63) - 1, 1, 1, 0), _ONE, (_MEMBER,)),
        ((-(1 << 63), (1 << 63) - 2, 1, 1, 0), _ONE, (_MEMBER,)),
        (_BOUNDS, ((0, 10), (5, 15)), (_MEMBER,)),
        (_BOUNDS, ((0.0, 10),), (_MEMBER,)),
        (_BOUNDS, ((0, 0),), (_MEMBER,)),
        (_BOUNDS, (_ONE * 257), (_MEMBER,)),
        (_BOUNDS, _ONE, (_MEMBER,) * 1025),
        (_BOUNDS, _ONE, ((True, _ONE * 200, _ONE * 200),)),
        (_BOUNDS, _ONE, ((True, ((-1, 5),), _ONE),)),
        (_BOUNDS, _ONE, ((True, _ONE, ((3, 10), (1, 5))),)),
        (_BOUNDS, _ONE, ((True, _ONE, ((-(1 << 63), -(1 << 63) + 1),)),)),
        (_BOUNDS, _ONE, ((0, _ONE, _ONE),)),
        (_BOUNDS, _ONE, ((True, _ONE, []),)),
        (_BOUNDS, _ONE, (_MEMBER, (True, _ONE))),
    ],
)
def test_rejects_unsupported_input_without_returning_partial_starts(kernel, args):
    assert kernel.candidate_starts(*args) is None


def synthetic_sweeps(seed, cases=128, *, crew=24, fragmented=True):
    """Precomputed synthetic lookups for direct _possible parity and isolated timing."""
    rng = Random(seed)
    first, last = 29_883_495, 29_883_945
    regular = ((first, first + 165), (first + 185, first + 285), (first + 315, first + 480))
    shift = SimpleNamespace(
        id="S", start=first, end=first + 480, regular_windows=regular, ot_windows=()
    )
    people = frozenset(range(crew))
    ctx = SimpleNamespace(pool_members=lambda pool: people)
    bundle = SimpleNamespace(census="required", groups=(("A", "B"), ("C",)))
    for index in range(cases):
        activated = frozenset(rng.sample(sorted(people), rng.randrange(crew + 1)))
        ledger = SimpleNamespace(
            counted_kinds={"WORK"},
            pool_caps={"pool": len(activated) + rng.randrange(5)},
            active=lambda pool, active=activated: active,
            pool_revision=lambda pool: 0,
        )
        demand = SimpleNamespace(count=rng.randint(1, 4), bundle=bundle)
        phase = SimpleNamespace(line=index, elapsed_minutes=rng.randint(5, 65), role_demands=(demand,))
        free = {
            p: _ranges(rng, first, last + 1, rng.randint(2, 6)) if fragmented else ((first, last + 1),)
            for p in people
        }
        held = {
            p: _ranges(rng, first, shift.end, rng.randint(1, 4))
            if fragmented
            else ((first, shift.end),)
            for p in people
        }
        # Empty results are never reused across the independent input cases.
        cache = SimpleNamespace(
            _empty={},
            _remember=lambda *args: None,
            intervals=lambda p, *args, values=held: values[p],
            free=lambda p, *args, values=free: values[p],
        )
        yield ctx, ledger, phase, shift, "pool", first, last, cache


@pytest.mark.parametrize("seed", SEEDS)
def test_start_sequence_matches_python_possible_after_lookups(kernel, seed):
    trial = SweepTrial(kernel)
    for args in synthetic_sweeps(seed):
        assert tuple(trial.possible(*args)) == tuple(_REFERENCE(*args))
    assert trial.calls["rust"] > 100
    assert trial.calls["unsupported_input"] == 0


def test_unsupported_inputs_fall_back_to_reference_and_are_counted(kernel):
    trial = SweepTrial(kernel)
    args = next(synthetic_sweeps(SEEDS[0], fragmented=False))
    args[1].pool_caps["pool"] = 24
    # Force an oversized interval list, then an unsupported role structure.
    args[7].intervals = lambda *unused: ((args[5], args[6] + 1),) * 257
    reference = tuple(_REFERENCE(*args))
    assert reference and tuple(trial.possible(*args)) == reference
    args[2].role_demands *= 2
    assert tuple(trial.possible(*args)) == tuple(_REFERENCE(*args))
    assert trial.calls == {"unsupported_input": 1, "unsupported_role": 1}
