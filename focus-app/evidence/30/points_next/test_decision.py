"""Compare incentives and job attribution without changing published scoring."""

import json
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction as F
from importlib import import_module
from itertools import permutations
from math import factorial
from pathlib import Path

import pytest

from tools.scoring_lab.fleet_choice import Comparison, Withheld

study = import_module("evidence.30.points_next.decision")
data = json.loads(Path(__file__).with_name("decision.json").read_bytes())


def test_zero_reversals_and_incentive_conflict():
    assert data == study.report() and data["synthetic"] and not data["adopted"]
    for key in ["grid", "shared_qa_50"]:
        checks = data[key]
        assert checks["exact_reversed"] == checks["exact_tied"] == 0
        assert checks["displayed_reversed"] == checks["displayed_tied"] == 0
        assert checks["full_points"] == checks["contexts"]
        assert checks["extra_completion_hurts"] == checks["excusal_lower"] == 0
        assert checks["execution_reversed_at_equal_cost"] == checks["unjustified_swap"] == 0
    small, large = data["grid"], data["shared_qa_50"]
    assert small["different_cost"] == 9022 and large["different_cost"] == 761
    assert small["execution_reversed"] == 1569 and large["execution_reversed"] == 147
    assert small["rebased_excusal_lower"] == 58
    assert small["excusal_comparisons"] == 2202 and large["excusal_comparisons"] == 21
    assert small["equal_work_swaps"] == 108 and small["substitute_beats_planned"] == 2
    assert data["heuristic_50"] == "BETTER_THAN_PLAN"


def test_approved_blockage_neutrality_and_no_pay_for_work_not_done():
    gate = study.oracle.examples()[0]
    table = study.build(gate)
    assert table.points(frozenset("BCD")).execution == 96
    assert table.points(frozenset("BCD")).exact == 48
    assert table.points(frozenset("A")).exact == 60
    assert table.points(frozenset()).exact == 0
    assert study.build(gate, frozenset("A")).points(frozenset("B")).exact == 100
    with pytest.raises(Withheld, match="NEUTRAL"):
        study.build(gate, gate.plan)
    with pytest.raises(Withheld, match="INFEASIBLE"):
        table.points(frozenset("ABCD"))
    with pytest.raises(Withheld, match="BETTER_THAN_PLAN"):
        study.build(study.slots.fleet(), frozenset("B"))


def test_allocate_reconciles_every_choice_by_independent_permutations():
    for case in (*study.oracle.examples(), study.slots.fleet()):
        table = study.build(case)
        for done in case.costs:
            expected = dict.fromkeys(done, F())
            for order in permutations(done):
                value = F()
                prefix = frozenset()
                for k in order:
                    prefix = prefix | {k}
                    after = table.points(prefix).exact
                    expected[k] += (after - value) / factorial(len(done))
                    value = after
            assert table.allocate(done) == expected
            assert all(v >= 0 for v in expected.values())
            assert sum(expected.values()) == table.points(done).exact
            assert 0 <= table.points(done).displayed <= 100


def test_flat_cost_exactly_recovers_existing_base_and_scale_invariance():
    case = study.slots.fleet()
    table = study.build(case)
    flat = study.build(replace(case, costs=dict.fromkeys(case.costs, F(18))))
    scaled = Comparison(
        plan=case.plan,
        minutes={k: v * 3 for k, v in table.minutes.items()},
        feasible=set(table.costs),
        costs={k: v * 7 + 1000 for k, v in table.costs.items()},
        certified=True,
        cleared=True,
    )
    for done in case.costs:
        assert flat.points(done).exact == table.points(done).execution
        assert scaled.points(done).exact == table.points(done).exact
    near = study.build(study.oracle.heldout()[122])
    assert near.points(frozenset("AD")).displayed == Decimal("99.9")
    assert near.points(frozenset("BD")).displayed == Decimal("100.0")


@pytest.mark.parametrize(
    ("update", "reason"),
    [
        ({"pending": True}, "REVIEW_OPEN"),
        ({"cleared": False}, "CONSTRAINT_OR_SEQUENCE_REVIEW"),
        ({"certified": False}, "UNCERTIFIED_COMPARISON"),
        ({"plan": frozenset("B")}, "BETTER_THAN_PLAN"),
        ({"plan": frozenset()}, "NEUTRAL"),
        ({"costs": {}}, "MISSING_COMPARISON"),
        ({"costs": {frozenset(): None, frozenset("A"): 0, frozenset("B"): 1}}, "MISSING_COMPARISON"),
        ({"costs": {frozenset(): 1, frozenset("A"): 0, frozenset("B"): 2}}, "INCONSISTENT_SUBSET"),
        ({"costs": {frozenset(): 1.0, frozenset("A"): 0, frozenset("B"): 1}}, "EXACT_NONNEGATIVE"),
    ],
)
def test_withhold_on_unproved_comparisons(update, reason):
    costs = {frozenset(): 10, frozenset("A"): 0, frozenset("B"): 2}
    args = {
        "plan": frozenset("A"),
        "minutes": {"A": 1, "B": 1},
        "feasible": set(costs),
        "costs": costs,
        "certified": True,
        "cleared": True,
    }
    with pytest.raises(Withheld, match=reason):
        Comparison(**(args | update))
