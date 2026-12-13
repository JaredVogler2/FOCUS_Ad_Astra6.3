"""A75. Exercise the protected comparisons through actual schedule costing."""

from types import SimpleNamespace

import pytest

from focus.config import load_settings
from focus.economics.registry import EconomicsRegistry
from focus.engine.max.optimizer.comparator import better, improved_level
from focus.engine.max.optimizer.urgency import cost_of_delay
from focus.policy import load_policy_set
from tests.unit.test_comparator import _march, _schedule, _term


@pytest.fixture(scope="module")
def registry():
    policy = load_policy_set(load_settings({})).planning
    return EconomicsRegistry(
        {line: _term(policy, line, dollars) for line, dollars in enumerate((10, 25, 100), 1)},
        policy,
    )


def test_known_cost_compares_only_the_same_aircraft(registry):
    due = _march(13)
    best, _ = _schedule(registry, {1: None, 2: None, 3: due + 1})
    # Hiding the expensive line would reduce both known penalty and the number
    # of unknowns. The protected set must only shrink.
    hides_expensive, _ = _schedule(registry, {1: due, 2: due, 3: None})
    assert improved_level(hides_expensive, best) == "unknown_completion_aircraft"
    assert not better(hides_expensive, best)
    same_count, _ = _schedule(registry, {1: due, 2: None, 3: None})
    assert improved_level(same_count, best) == "controllable_known_cents"
    assert not better(same_count, best)
    recovers, _ = _schedule(registry, {1: due + 1440, 2: None, 3: due + 1440})
    assert better(recovers, best)
    saves_minute, _ = _schedule(registry, {1: None, 2: None, 3: due})
    assert better(saves_minute, best)


def test_kept_commitment_never_downgraded(registry):
    due = _march(13)
    best, _ = _schedule(registry, {1: due + 1, 2: due + 1, 3: due + 1})
    cheaper, _ = _schedule(registry, {1: due, 2: due, 3: due})
    changed, _ = _schedule(registry, {1: due, 2: due, 3: due}, outcome="CREW_CHANGED")
    assert better(cheaper, best)
    assert improved_level(changed, best) == "commitments_exact"
    assert not better(changed, best)
    assert better(best, changed)


def test_weights_at_due_when_completion_unknown(registry):
    due = _march(13)
    key, costs = _schedule(registry, {1: due, 2: due, 3: None})
    weights = registry.derive_priority_weights({1: due, 2: due, 3: None})
    assert key.unknown == {3} and costs[3].penalty_cents is None
    assert weights[3].at_minute == due and weights[3].marginal_cents == 10_000
    phases = [SimpleNamespace(id=f"P{line}", line=line) for line in (1, 2, 3)]
    ctx = SimpleNamespace(
        policy=registry.policy,
        cutoff_minute=due - 60,
        open_phases=phases,
        tails={p.id: 60 for p in phases},
        line_shifts=lambda line: [SimpleNamespace(regular_windows=((due - 60, due + 60),))],
    )
    priorities = cost_of_delay(ctx, registry, SimpleNamespace(placements={}), weights)
    assert priorities == {"P1": 1_000_000_000, "P2": 2_500_000_000, "P3": 10_000_000_000}
    assert costs[3].penalty_cents is None
