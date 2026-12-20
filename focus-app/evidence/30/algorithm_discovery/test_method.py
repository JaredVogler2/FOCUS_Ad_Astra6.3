"""Screening boundaries. These unit checks do not imply a timing result."""

from fractions import Fraction
from importlib import import_module
from types import SimpleNamespace as Row

import pytest

weighted_critical_ratio = import_module(
    "evidence.30.algorithm_discovery.method"
).weighted_critical_ratio
order = import_module("evidence.30.algorithm_discovery.study").order


def sample(**updates):
    fields = {
        "start": 30,
        "critical": 40,
        "length": 20,
        "due": 150,
        "marginal": Fraction(1, 17),
        "status": "WEIGHTED",
    }
    fields.update(updates)
    phase = Row(id="p", line=15, elapsed_minutes=fields["length"])
    ctx = Row(open_phases=[phase], tails={"p": fields["critical"]})
    registry = Row(economics={15: Row(due_minute=fields["due"])})
    seed = Row(placements={"p": Row(start=fields["start"])})
    weights = {15: Row(marginal_cents=fields["marginal"], status=fields["status"])}
    return ctx, registry, seed, weights


def test_ratio_is_exact_and_uses_neutral_start_and_critical_work_once():
    assert weighted_critical_ratio(*sample()) == {"p": Fraction(1, 1020)}
    assert weighted_critical_ratio(*sample(due=29)) == {"p": Fraction(1, 340)}
    ctx, registry, seed, weights = sample()
    assert weighted_critical_ratio(
        ctx, registry, Row(start_of=lambda p: 30), weights
    ) == weighted_critical_ratio(ctx, registry, seed, weights)


@pytest.mark.parametrize(
    "change",
    [
        {"length": 0},
        {"critical": 0},
        {"critical": 10},
        {"due": None},
        {"start": None},
        {"marginal": None},
        {"marginal": 0},
        {"marginal": -1},
        {"status": "UNKNOWN"},
        {"status": "UNSUPPORTED"},
    ],
)
def test_missing_unsafe_or_unpriced_has_no_hint(change):
    assert weighted_critical_ratio(*sample(**change)) == {}


def test_paired_order_preserves_hash_seed_and_changes_first_arm():
    noise = list(order("noise"))
    assert len(noise) == 6 and {r[1] for r in noise} == {"control"}
    pairs = list(order("pairs"))
    assert len(pairs) == 10
    assert [r[1] for r in pairs[::2]] == ["control", "ratio", "control", "ratio", "control"]
    assert {r[2] for r in pairs} == {1, 17, 2136}
    for a, b in zip(pairs[::2], pairs[1::2], strict=True):
        assert a[2:] == b[2:] and a[1] != b[1]
