"""SP-A4. Incentive properties for exact D-27 standard person-minutes (SP-P1–11)."""

import ast
import inspect
import re
from dataclasses import fields, replace
from fractions import Fraction
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from focus.codec import canonical_bytes, decode_canonical
from focus.config import load_settings
from focus.contracts.evaluation import Components, Evaluation, FormulaResult, Ratios
from focus.data.observation_store import ObservationHistory
from focus.performance import score
from focus.performance.disruption import approved_units
from focus.policy import load_policy_set
from focus.web.operations import REGISTRY
from tests.unit import test_disruption as disruptions
from tests.unit.test_score_facts import facts, unit, violation

ROOT = Path(__file__).resolve().parents[2]
POLICY = load_policy_set(load_settings({})).grading
SHARE = st.fractions(min_value=0, max_value=1, max_denominator=1000)
POSITIVE = st.fractions(min_value=Fraction(1, 1000), max_value=1, max_denominator=1000)
DEMAND = st.fractions(min_value=30, max_value=3000, max_denominator=1000)
PROPERTIES = settings(max_examples=100, deadline=None, derandomize=True)


@st.composite
def cases(draw):
    d = draw(DEMAND)
    cp, uc, e, affected = (d * draw(SHARE) for _ in range(4))
    return Components(d + e, d + e, e, d, cp, uc, uc, affected / 10, affected, ())


def _trace(c, p=POLICY):
    return score.formula(c.B, c.E, c.Cp, c.Uc, c.O, p)


@PROPERTIES
@given(cases())
def test_property_score_bounded_and_rounded_once(c):
    """SP-P1. Rehydration retains the fractions used for the single rounding."""
    result = _trace(c)
    assert 0 <= result.final <= 100 and 0 <= result.score <= 100
    assert score.round_half_up(result.final, 1) == result.score
    assert score.formula(c.B, c.B, c.Cp, c.Uc, c.O, POLICY) is score.NEUTRAL
    assert result == _trace(decode_canonical(canonical_bytes(c), Components))
    for key in ("U", "Uc", "O", "oos_affected"):
        assert score.status_and_score(replace(c, **{key: None}), POLICY)[:3] == ("unknown", None, None)


@PROPERTIES
@given(cases(), POSITIVE)
def test_property_more_planned_work_never_lowers_the_score(c, f):
    change = f * (c.D - c.Cp)
    assert _trace(replace(c, Cp=c.Cp + change)).score >= _trace(c).score


@PROPERTIES
@given(cases(), POSITIVE)
def test_prop_extra_work_never_lowers(c, f):
    """SP-P2 includes the attainment cap."""
    delta = c.D * f
    increased = _trace(replace(c, U=c.U + delta, Uc=c.Uc + delta))
    assert increased.final >= _trace(c).final


@PROPERTIES
@given(DEMAND, SHARE, POSITIVE)
def test_prop_planned_beats_substitute(d, f, scale):
    """SP-P3. A positive substitution back to the plan always increases the unclamped score."""
    cp = d * f / 2
    uc = d - cp
    delta = uc * scale
    old = score.formula(d, 0, cp, uc, d / 10, POLICY)
    new = score.formula(d, 0, cp + delta, uc - delta, d / 10, POLICY)
    assert new.base > old.base and new.final >= old.final


@PROPERTIES
@given(DEMAND, SHARE, POSITIVE)
def test_prop_never_better_idle(d, f, scale):
    """SP-P4. Strict up to a shortfall, before display rounding."""
    cp = d * f / 2
    uc = (d - cp) / 2
    delta = scale * (d - cp - uc)
    old = score.formula(d, 0, cp, uc, 0, POLICY)
    new = score.formula(d, 0, cp, uc + delta, 0, POLICY)
    assert new.final > old.final and new.final - old.final == 60 * delta / d


@PROPERTIES
@given(cases(), POSITIVE)
def test_prop_excusal_never_hurts(c, f):
    """SP-P5 covers the exact and displayed score, including existing sequence charges."""
    extra = (c.D - c.Cp) * f / 2
    updated = replace(c, E=c.E + extra, D=c.D - extra)
    assert _trace(updated).base >= _trace(c).base
    assert _trace(updated).final >= _trace(c).final
    assert _trace(updated).score >= _trace(c).score
    assert score.score_trace(updated, POLICY)[1] == _trace(updated)


def test_excusal_cannot_magnify_a_charge_and_legacy_results_are_reproducible():
    a, b = (score.formula(100, e, 0, 100, 5, POLICY) for e in (0, 10))
    assert a.base == b.base == 60 and a.final == b.final == 55
    old = load_policy_set(load_settings({"FOCUS_GRADING_POLICY_ID": "grading-demo-v1"})).grading
    a, b = (score.formula(100, e, 0, 100, 5, old) for e in (0, 10))
    assert a.base == b.base == 80
    assert a.final == 75 and b.final == Fraction(670, 9) and str(b.score) == "74.4"


@PROPERTIES
@given(DEMAND, POSITIVE)
def test_prop_oos_exact_once(d, share):
    """SP-P6. Two distinct triggers on the same unit cannot double the penalty."""
    affected = d * share
    first = violation(affected)
    another = replace(first, violation_id="SQV-" + "f" * 64)
    units = [unit("work", affected)]
    if d > affected:
        units.append(unit("other", d - affected))
    c = score.components(units, (), (first, another), POLICY)
    assert (c.Cp, c.oos_affected, c.O) == (d, affected, affected / 10)
    assert 100 - _trace(c).final == 10 * affected / d


@PROPERTIES
@given(DEMAND, POSITIVE)
def test_prop_cap_and_pooling(d, share):
    """SP-P7–8. Surplus is retained and may count in a pooled period."""
    extra = d * share
    full = facts(POLICY, d, d, u=extra)
    empty = facts(POLICY, d, 0)
    assert _trace(full).score == 100
    mixed = score.pooled((full, empty))
    assert _trace(mixed) == score.formula(2 * d, 0, d, extra, 0, POLICY)
    assert _trace(mixed).final > 50


@PROPERTIES
@given(cases(), cases(), cases())
def test_property_pooling_is_order_independent(a, b, c):
    total = score.pooled([a, b, c])
    assert total == score.pooled([b, c, a]) == score.pooled([score.pooled([a, c]), b])
    assert _trace(total) == _trace(score.pooled([c, score.pooled([b, a])]))


@PROPERTIES
@given(cases(), POSITIVE)
def test_prop_scale_invariance(c, f):
    """SP-P9. No crew-size factor."""
    scaled = Components(
        *(getattr(c, k) * f for k in ("B0", "B", "E", "D", "Cp", "U", "Uc", "O", "oos_affected")), ()
    )
    assert _trace(scaled) == _trace(c)
    assert score.ratios(c) == score.ratios(scaled)


def _marginal(d, cp, uc, delta, policy):
    old = score.formula(d, 0, cp, uc, 0, policy)
    planned = score.formula(d, 0, cp + delta, uc, 0, policy)
    substitute = score.formula(d, 0, cp, uc + delta, 0, policy)
    return (substitute.final - old.final) / (planned.final - old.final)


@PROPERTIES
@given(DEMAND, SHARE, SHARE, POSITIVE)
def test_prop_strict_substitute_credit(d, f, g, step):
    """SP-P10. Compare equal work increments, both below the cap."""
    ratio = _marginal(d, d * f / 3, d * g / 3, d * step / 4, POLICY)
    assert 0 < ratio < 1 and ratio == score.attainment_weight(POLICY) == Fraction(3, 5)


def test_endpoint_weights_break_the_incentive():
    for a in (0, 1):
        values = dict(POLICY.values)
        for name, weight in (("score.attainment_weight", a), ("score.adherence_weight", 1 - a)):
            values[name] = replace(values[name], value=f"{weight}.00")
        candidate = replace(POLICY, values=values)
        assert _marginal(200, 60, 60, 20, candidate) == a


@PROPERTIES
@given(DEMAND, POSITIVE, POSITIVE)
def test_property_swap_costs_forty_percent(d, f, g):
    cp = d * f / 2
    change = cp * g
    old = score.formula(d, 0, cp, 0, 0, POLICY)
    swap = score.formula(d, 0, cp - change, change, 0, POLICY)
    assert old.final - swap.final == 40 * change / d


def test_no_person_level_score_anywhere():
    """SP-P11. Check the contract, registered operations, SQL tables and views."""
    assert tuple(inspect.signature(score.formula).parameters) == ("B", "E", "Cp", "Uc", "O", "policy")
    assert not any("person" in f.name for f in fields(Evaluation))
    people = re.compile(r"\b(?:person|person_id|personid|bemsid|mechanic_id)\b", re.IGNORECASE)
    scores = re.compile(r"\b(?:score|scoredisplay|grade)\b", re.IGNORECASE)
    for op in REGISTRY:
        if scores.search(str(op.data_schema)):
            assert not people.search(str((op.path_schema, op.query_schema))), op.name
    for folder in ("ddl", "programmability"):
        for path in (ROOT / "sql" / folder).glob("*.sql"):
            for batch in re.split(r"(?im)^GO\s*$", path.read_text()):
                if re.search(r"CREATE (OR ALTER )?(TABLE|VIEW) ", batch, re.IGNORECASE):
                    clean = re.sub(r"--[^\n]*", "", batch)
                    assert not (people.search(clean) and scores.search(clean)), path


def test_no_rank_fields_in_score_contract():
    for schema in (Components, Evaluation, FormulaResult, Ratios):
        assert not any("rank" in f.name for f in fields(schema))


def test_no_score_reads_tier():
    assert "tier" not in inspect.getsource(score).lower()


def test_only_score_py_computes_a_score():
    definitions = []
    consumers = []
    for path in (ROOT / "focus").rglob("*.py"):
        source = path.read_text()
        if "score.attainment_weight" in source and path.name not in ("policy.py", "_policy_schema.py"):
            consumers.append(path)
        if "formula" in source:
            tree = ast.parse(source)
            definitions.extend(
                path
                for n in ast.walk(tree)
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "formula"
            )
    assert consumers == definitions == [Path(score.__file__)]


def test_overrun_never_auto_excused():
    from focus.codec import content_sha256
    from focus.contracts.planning import FrozenGoal

    units = (disruptions.U1, disruptions.U2)
    goal = FrozenGoal(
        disruptions.GOAL_ID,
        disruptions.PLAN_ID,
        "X",
        disruptions.SHIFT,
        disruptions.SHIFT_WINDOW,
        None,
        units,
        Fraction(120),
        content_sha256(units),
        POLICY.policy_id,
    )
    assert POLICY.str("disruption.overrun_auto_excuse") == "NEVER"
    for minutes in (179, 180, 181):
        history = ObservationHistory(intervals=(disruptions.labor(disruptions.A, minutes),))
        claims = disruptions.auto(goal, POLICY, history)
        assert (
            len(claims) == 1
            and claims[0].cause == "DURATION_OVERRUN"
            and claims[0].status == "PROPOSED"
        )
        assert not approved_units(goal, (), claims, disruptions.MISSED)
        assert score.components(disruptions.MISSED, [], [], POLICY).E == 0


@PROPERTIES
@given(cases(), POSITIVE)
def test_property_extra_work_never_lowers_and_idling_never_wins(c, share):
    """V21 on arbitrary charges, including scores flattened by a clamp."""
    change = c.D * share
    added = replace(c, U=c.U + change, Uc=c.Uc + change)
    old, new = _trace(c), _trace(added)
    room = max(Fraction(), c.D - c.Cp - c.Uc)
    assert new.base - old.base == 60 * min(room, change) / c.D
    assert new.score >= old.score
