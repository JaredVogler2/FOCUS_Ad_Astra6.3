"""Reported aircraft-level one-day exposure, independent of scheduling priorities."""

import json
from dataclasses import replace
from fractions import Fraction

import pytest

from focus.config import load_settings
from focus.economics.evaluator import line_costs
from focus.economics.registry import EconomicsRegistry
from focus.economics.types import Completion
from focus.policy import PolicyError, load_policy_set
from focus.timebase import from_minute
from focus.valuation.criticality import Criticality, aircraft_criticality, job_criticality, report
from tests.unit.test_economics_registry import DUE, _term


@pytest.fixture(scope="module")
def policies():
    return load_policy_set(load_settings({}))


def _evaluate(policies, economics, completions, planned_at):
    costs = line_costs(EconomicsRegistry(economics, policies.planning), completions, DUE - 20_000)
    return aircraft_criticality(
        costs, completions, from_minute(planned_at), grading_policy=policies.grading
    )


def test_t14_criticality_weights(policies):
    terms = {
        line: _term(line, rate)
        for line, rate in [(1, "80000"), (2, "40000"), (3, "20000"), (4, "90000")]
    }
    finishes = {
        line: Completion(line, "KNOWN", DUE + (1 if line < 4 else -7 * 1440), "A", None)
        for line in terms
    }
    values = _evaluate(policies, terms, finishes, DUE - 10_081)
    assert values == {
        1: Criticality(1, "LATE", Fraction(8_000_000), Fraction(1)),
        2: Criticality(2, "LATE", Fraction(4_000_000), Fraction(1, 2)),
        3: Criticality(3, "LATE", Fraction(2_000_000), Fraction(1, 4)),
        4: Criticality(4, "ON_TIME", Fraction(0), Fraction(0)),
    }
    assert job_criticality(values, 2) is values[2]


def test_a77_criticality_states(policies):
    terms = {i: _term(i, "80000") for i in reversed(range(1, 9))}
    terms[3] = _term(3, "20000", due=DUE - 100)
    terms[4] = _term(4, "80000", due=DUE + 1)
    terms[5] = replace(
        terms[5], status="UNKNOWN", daily_rate_cents=None, due_minute=None, reasons=("DUE_UNKNOWN",)
    )
    terms[6] = replace(
        terms[6], status="UNKNOWN", daily_rate_cents=None, reasons=("NO_EFFECTIVE_TERM",)
    )
    terms[8] = replace(
        terms[8], status="UNKNOWN", daily_rate_cents=None, reasons=("TERM_VERSION_CONFLICT",)
    )
    completions = {
        1: Completion(1, "KNOWN", DUE + 1, "A", None),
        2: Completion(2, "CONDITIONAL", DUE - 720, "B", None),
        3: Completion(3, "UNKNOWN", None, None, ("C", "QA_HOLD")),
        4: Completion(4, "UNKNOWN", None, None, ("D", "PART_NOT_RECEIVED")),
        5: Completion(5, "KNOWN", DUE + 60, "E", None),
        6: Completion(6, "KNOWN", DUE + 60, "F", None),
        7: Completion(7, "NO_OPEN_WORK", None, None, None),
        8: Completion(8, "NO_OPEN_WORK", None, None, None),
    }
    values = _evaluate(policies, terms, completions, DUE)
    assert [values[i].weight for i in range(1, 9)] == [
        1,
        Fraction(1, 2),
        Fraction(1, 4),
        None,
        None,
        None,
        0,
        0,
    ]
    assert values[3] == Criticality(3, "PAST_DUE", Fraction(2_000_000), Fraction(1, 4))
    assert values[4] == Criticality(4, "FINISH_UNKNOWN", None, None)
    assert values[5] == Criticality(5, "NO_RATE_OR_DUE_DATE", None, None)
    assert values[8] == Criticality(8, "NO_OPEN_WORK", Fraction(0), Fraction(0))
    body = report(values)
    assert json.loads(json.dumps(body)) == body
    assert (body["aircraft"], body["known"], body["unknown"]) == (8, 5, 3)
    assert body["states"] == {
        "LATE": 1,
        "ON_TIME": 1,
        "PAST_DUE": 1,
        "FINISH_UNKNOWN": 1,
        "NO_RATE_OR_DUE_DATE": 2,
        "NO_OPEN_WORK": 2,
    }
    assert body["highest_cost_per_day_usd"] == {"num": 80_000, "den": 1}
    assert body["lines"][1] == {
        "line": 2,
        "state": "ON_TIME",
        "cost_per_day_usd": {"num": 40_000, "den": 1},
        "weight": {"num": 1, "den": 2},
    }
    assert body["lines"][3] == {
        "line": 4,
        "state": "FINISH_UNKNOWN",
        "cost_per_day_usd": None,
        "weight": None,
    }


def test_one_minute_exact_boundaries_and_zero_denominator(policies):
    terms = {i: _term(i, "58282.43") for i in (1, 2, 3)}
    finishes = {
        1: Completion(1, "KNOWN", DUE, "A", None),
        2: Completion(2, "KNOWN", DUE - 1439, "B", None),
        3: Completion(3, "KNOWN", DUE - 1440, "C", None),
    }
    values = _evaluate(policies, terms, finishes, DUE - 1500)
    assert values[1] == Criticality(1, "ON_TIME", Fraction(5_828_243), Fraction(1))
    assert values[2] == Criticality(2, "ON_TIME", Fraction(5_828_243, 1440), Fraction(1, 1440))
    assert values[3] == Criticality(3, "ON_TIME", Fraction(0), Fraction(0))
    empty = _evaluate(policies, {3: terms[3]}, {3: finishes[3]}, DUE - 1500)
    assert empty[3].weight == 0
    assert report(empty)["highest_cost_per_day_usd"] == {"num": 0, "den": 1}


def test_no_known_daily_exposure_is_null_and_due_boundary_is_exact(policies):
    finish = {1: Completion(1, "UNKNOWN", None, None, ("A", "PART_NOT_RECEIVED"))}
    terms = {1: _term(1, "1000")}
    values = _evaluate(policies, terms, finish, DUE - 1)
    assert report(values)["highest_cost_per_day_usd"] is None
    assert values[1].weight is None
    assert _evaluate(policies, terms, finish, DUE)[1].state == "PAST_DUE"


def test_report_only_policy_cannot_be_switched_to_score_weighting(policies):
    policy = policies.grading
    key = "criticality.weights_scores"
    changed = replace(policy, values={**policy.values, key: replace(policy.raw(key), value=True)})
    with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
        aircraft_criticality({}, {}, DUE, grading_policy=changed)
