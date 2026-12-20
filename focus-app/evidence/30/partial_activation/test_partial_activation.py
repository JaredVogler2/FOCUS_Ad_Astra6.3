"""The observer must preserve early stops, exact qualifications and every start minute."""

from importlib import import_module
from types import SimpleNamespace

import pytest

from focus.engine.max.optimizer import slots, sweep_trial
from tests.unit.test_eligibility import authority, holding
from tests.unit.test_saturated_slots import _role
from tests.unit.test_slot_masks import team

__all__ = ["team"]
probe = import_module("evidence.30.partial_activation.profile")


@pytest.mark.parametrize("count", [1, 2, 3, 4])
@pytest.mark.parametrize("remaining", [0, 1, 2, 3])
def test_eligible_counts_are_separate_from_other_masks_and_caps(team, count, remaining):
    cache, ctx, shift = team
    start = shift.regular_windows[0][0]
    cache.ledger.pool_caps = {"team": 3 + remaining}
    cache.ledger.book("head", ("a", "b", "c"), 1, shift.id, "team", ((start, start + 15, False),))
    phase = SimpleNamespace(role_demands=(_role(count),), line=1, elapsed_minutes=15)
    args = ctx, cache.ledger, phase, shift, "team", start, start + 45
    reference = list(slots._possible(*args))
    with probe.observe() as study:
        assert list(slots._possible(*args, cache)) == reference
    t = study.totals
    assert t["scans"] == 1 and t["emitted"] == len(reference)
    assert t["eligible"] == t["mixed"] == int(0 < remaining < count <= 3)
    assert (0 < t["eligible_sweep_ns"] <= t["sweep_ns"]) == bool(t["eligible"])
    assert not sweep_trial.current.get()


def test_mixed_activation_with_partial_coverage_is_excluded_even_on_early_close(team):
    cache, ctx, shift = team
    start = shift.regular_windows[0][0]
    cache.eligibility = ctx.eligibility = authority(
        holding("a", "A", shift.start, None),
        holding("b", "A", shift.start, None),
        holding("c", "A", shift.start, start + 45),
    )
    cache.ledger.pool_caps = {"team": 3}
    cache.ledger.book("head", ("a", "b"), 1, shift.id, "team", ((start, start + 15, False),))
    phase = SimpleNamespace(role_demands=(_role(2, "A"),), line=1, elapsed_minutes=15)
    with probe.observe() as study:
        starts = slots._possible(ctx, cache.ledger, phase, shift, "team", start, start + 45, cache)
        assert next(starts) == start + 15
        starts.close()
    assert study.totals["partial"] == study.totals["mixed"] == 1
    assert study.totals["eligible"] == 0 and not study.running
