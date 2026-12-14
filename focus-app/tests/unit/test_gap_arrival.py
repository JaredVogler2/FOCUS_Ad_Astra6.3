"""Arrival can only move a person's first possible start later in the gap."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from focus.config import load_settings
from focus.engine.max.optimizer import slots
from focus.policy import load_policy_set
from tests.unit.test_departure_breaks import _exhaustive, _minutes
from tests.unit.test_ledger import _s1


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def test_dense_fixed_work_needs_only_the_last_incoming_walk(policy):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    for i in range(10):
        start = t + 10 * i
        ledger.book(str(i), ("P",), 1, shift.id, "team", ((start, start + 8, False),))
    # The nine 2-minute holes cannot fit a 10-minute job even with no walk.
    # A transfer after the last duty still needs the full 15 minutes.
    with patch.object(slots, "transfer_interval", wraps=slots.transfer_interval) as transfers:
        starts = _minutes(ledger, shift, 10, 2, t + 135)
        assert transfers.call_count == 1
        assert transfers.call_args.args[1:] == (t + 98, 15)
    assert min(starts) == t + 113
    assert starts == _exhaustive(ledger, shift, 10, 2, t + 135)


@pytest.mark.parametrize("extra", [-1, 0, 1])
def test_exact_finish_then_next_duty_remains_possible(policy, extra):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    ledger.book("left", ("P",), 1, shift.id, "team", ((t, t + 10, False),))
    end = t + 35 + extra
    ledger.book("right", ("P",), 2, shift.id, "team", ((end, end + 10, False),))
    # An existing derived transfer must not consume the gap twice.
    for target, first in ((1, t + 10), (2, t + 25)):
        actual = _minutes(ledger, shift, 10, target, end)
        assert actual == set(range(first, first + 1 + extra))
        assert actual == _exhaustive(ledger, shift, 10, target, end)


def test_unknown_origin_and_clipped_tail_are_rechecked_after_rollback(policy):
    shift, ledger = _s1(policy)
    t = shift.regular_windows[0][0]
    ledger.travel = replace(ledger.travel, unknown_origin_minutes=None)
    ledger.add_locked("unknown", "P", t, t + 12, "OTHER", None, shift.id, "team")
    phase = SimpleNamespace(line=2, elapsed_minutes=5)
    cache = slots._SlotReuse(None, ledger)

    def after(first):
        return cache.free("P", shift, phase, first, t + 100)

    assert not after(t)
    with pytest.raises(RuntimeError, match="rollback"), ledger.transaction():
        ledger.add_locked("known", "P", t + 13, t + 15, "WORK", 1, shift.id, "team")
        assert after(t) == ((t + 30, t + 100),)
        assert after(t + 35) == ((t + 35, t + 100),)
        raise RuntimeError("rollback")
    assert not after(t)
