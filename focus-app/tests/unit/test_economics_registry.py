"""Exact economic vectors T1–T7 and T13, plus partial-fleet and time-boundary checks."""

import ast
from dataclasses import replace
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

import pytest

from focus.config import load_settings
from focus.economics.rate_file import load_rate_table
from focus.economics.registry import EconomicsRegistry
from focus.economics.types import AircraftEconomics, Completion, WeightRecord
from focus.money import cents_from_decimal_string
from focus.policy import PolicyError, load_policy_set

DUE = 29_890_320


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).planning


def _term(line, rate, *, cap=None, floor=None, due=DUE):
    cents = cents_from_decimal_string(rate)
    return AircraftEconomics(
        line=line,
        status="KNOWN" if cents else "ZERO",
        authority="ASSUMED",
        customer_code="AA",
        minor_model=9,
        selector="AIRCRAFT_OVERRIDE",
        term_id=f"term-{line}",
        term_version=1,
        contract_key=None,
        daily_rate_text=rate,
        daily_rate_cents=cents,
        curve="LINEAR_DAILY",
        cap_cents=Fraction(cap) if cap is not None else None,
        accrued_floor_cents=Fraction(floor) if floor is not None else None,
        cs744_unload=None,
        due_proxy_date=None,
        due_minute=due,
        reasons=("ASSUMED_PLANNING_TERM",),
        currency="USD",
    )


def _registry(policy, *terms):
    return EconomicsRegistry({term.line: term for term in terms}, policy)


def _change(policy, key, value):
    return replace(policy, values={**policy.values, key: replace(policy.raw(key), value=value)})


def test_t01_linear_cost_exact(policy):
    registry = _registry(policy, _term(1, "76000.00"))
    assert registry.penalty(1, DUE + 2160) == 11_400_000
    assert registry.marginal(1, DUE + 2160) == 7_600_000


def test_t02_six_hours_late(policy):
    registry = _registry(policy, _term(1, "53400"))
    assert registry.penalty(1, DUE + 360) == 1_335_000


def test_t03_decimal_rate_exact_fraction(policy):
    registry = _registry(policy, _term(1, "58282.43"), _term(2, "84372.0700"))
    assert registry.penalty(1, DUE + 1) == Fraction(5_828_243, 1440)
    assert registry.penalty(2, DUE + 720) == Fraction(8_437_207, 2)
    assert registry.marginal(1, DUE - 1439) == Fraction(5_828_243, 1440)


def test_t04_early_is_zero_known(policy):
    registry = _registry(policy, _term(1, "80000"))
    assert registry.supported(1)
    assert registry.penalty(1, DUE - 1) == registry.penalty(1, DUE) == 0
    assert registry.marginal(1, DUE - 1440) == 0
    assert registry.marginal(1, DUE - 720) == 4_000_000


def test_t05_explicit_cap_only(policy):
    # P14-07. Caps are in-memory counterexamples. No source column carries one yet.
    registry = _registry(
        policy, _term(1, "12000", cap=1_000_000), _term(2, "12000"), _term(3, "12000", cap=0)
    )
    assert registry.penalty(1, DUE + 1440) == 1_000_000
    assert registry.penalty(2, DUE + 1440) == 1_200_000
    assert registry.penalty(3, DUE + 1440) == 0
    assert registry.marginal(1, DUE + 720) == 400_000
    assert registry.marginal(1, DUE + 1440) == 0
    assert registry.penalty(2, DUE + 500_000 * 1440) == 600_000_000_000


def test_t06_booked_floor(policy):
    registry = _registry(
        policy, _term(1, "3000", floor=500_000), _term(2, "3000", floor=500_000, cap=400_000)
    )
    assert registry.unavoidable(1, DUE - 1) == 500_000
    assert registry.penalty(1, DUE + 1440) == 500_000
    assert registry.controllable(1, DUE + 1440, DUE - 1) == 0
    assert registry.controllable(1, DUE + 2880, DUE + 1440) == 100_000
    assert registry.marginal(1, DUE + 1440) == 100_000
    # The recorded liability survives even if it exceeds a cap on modeled charges.
    assert registry.penalty(2, DUE + 2880) == 500_000
    assert registry.marginal(2, DUE + 1440) == 0


def test_t07_zero_rate_known(policy):
    registry = _registry(policy, _term(1, "0.0000"))
    assert registry.supported(1)
    assert registry.penalty(1, DUE + 100) == Fraction(0)
    assert registry.derive_priority_weights({1: DUE}) == {
        1: WeightRecord(
            1, "WEIGHTED", Fraction(0), DUE, Fraction(0), Fraction(0), "PROJECTED_COMPLETION"
        )
    }


def test_t13_weights_exact(policy):
    registry = _registry(policy, _term(1, "80000"), _term(2, "40000"), _term(3, "20000"))
    minutes = {1: DUE + 1, 2: DUE, 3: DUE + 61}
    records = {
        line: Completion(line, "CONDITIONAL" if line == 2 else "KNOWN", m, "job", None)
        for line, m in minutes.items()
    }
    weights = registry.derive_priority_weights(records)
    assert weights == registry.derive_priority_weights(minutes)
    for line, normalized in enumerate((Fraction(1), Fraction(1, 2), Fraction(1, 4)), start=1):
        rate = 8_000_000 * normalized
        assert weights[line] == WeightRecord(
            line, "WEIGHTED", rate, minutes[line], rate, normalized, "PROJECTED_COMPLETION"
        )


def test_weights_exact_no_rounding(policy):
    registry = _registry(policy, _term(1, "84372.0700"), _term(2, "58282.4301"), _term(3, "0.0001"))
    weights = registry.derive_priority_weights({1: DUE, 2: DUE - 1439, 3: DUE - 1439})
    assert weights[2].marginal_cents == Fraction(582_824_301, 144_000)
    assert weights[2].normalized == Fraction(582_824_301, 144_000 * 8_437_207)
    assert weights[3].normalized == Fraction(1, 144_000 * 8_437_207)
    assert weights[3].normalized > 0


def test_weight_for_unknown_finish_is_full_daily_rate(policy):
    registry = _registry(policy, _term(1, "80000"), _term(2, "40000"))
    missing = Completion(1, "UNKNOWN", None, None, ("job", "PART_RELEASE_UNKNOWN"))
    expected = WeightRecord(
        1,
        "WEIGHTED",
        Fraction(8_000_000),
        DUE,
        Fraction(8_000_000),
        Fraction(1),
        "COMPLETION_UNKNOWN: marginal evaluated at the due instant",
    )
    for completions in ({1: missing}, {1: None}, {}):
        assert registry.derive_priority_weights(completions)[1] == expected
    assert registry.derive_priority_weights({1: 0})[1].at_minute == 0


def test_unpriced_is_absent_even_in_an_all_unknown_fleet(policy):
    missing = replace(
        _term(1, "80000"),
        status="UNKNOWN",
        daily_rate_cents=None,
        due_minute=None,
        reasons=("DUE_UNKNOWN",),
    )
    unavailable = replace(
        _term(2, "20000"),
        status="UNSUPPORTED",
        daily_rate_cents=None,
        reasons=("UNSUPPORTED_CURRENCY",),
    )
    registry = _registry(policy, missing, unavailable)
    for line, expected in ((1, "DUE_UNKNOWN"), (2, "UNSUPPORTED_CURRENCY")):
        assert not registry.supported(line)
        with pytest.raises(ValueError, match=expected):
            registry.penalty(line, DUE + 100)
    assert registry.derive_priority_weights({}) == {
        1: WeightRecord(1, "UNKNOWN", None, None, None, None, "DUE_UNKNOWN"),
        2: WeightRecord(2, "UNSUPPORTED", None, None, None, None, "UNSUPPORTED_CURRENCY"),
    }
    mixed = _registry(policy, missing, unavailable, _term(3, "500"), _term(4, "200000"))
    weights = mixed.derive_priority_weights({3: DUE, 4: DUE - 1441})
    assert weights[1].normalized is weights[2].normalized is None
    assert weights[3].normalized == 1 and weights[4].normalized == 0
    assert _registry(policy).derive_priority_weights({}) == {}


def test_unproven_authority_keeps_price_but_never_labels_it_actual(policy):
    term = replace(_term(1, "60000"), authority="UNKNOWN", reasons=("TERM_AUTHORITY_UNPROVEN",))
    registry = _registry(policy, term)
    assert registry.economics[1].authority == "UNKNOWN"
    assert registry.unavoidable(1, DUE + 340) == Fraction(4_250_000, 3)
    assert registry.penalty(1, DUE + 2160) == 9_000_000
    assert registry.controllable(1, DUE + 2160, DUE + 340) == Fraction(22_750_000, 3)


def test_policy_horizon_and_explicit_day_override(policy):
    registry = _registry(_change(policy, "economics.weight_horizon_days", 2), _term(1, "76000"))
    assert registry.derive_priority_weights({1: DUE - 1440})[1].marginal_cents == 7_600_000
    assert registry.marginal(1, DUE - 1440, days=1) == 0
    with pytest.raises(ValueError, match="INVALID_WEIGHT_HORIZON"):
        registry.marginal(1, DUE, days=-1)
    with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
        _registry(_change(policy, "economics.cap_policy", "SCENARIO_FRACTION"), _term(1, "76000"))


def test_unsupported_curve_never_implicitly_linear(policy):
    registry = _registry(_change(policy, "economics.penalty_curve", "OTHER"), _term(1, "76000"))
    assert not registry.supported(1)
    assert registry.derive_priority_weights({1: DUE})[1].status == "UNSUPPORTED"
    with pytest.raises(ValueError, match="UNSUPPORTED_CURVE"):
        registry.penalty(1, DUE + 1)


def test_cross_line_reuse_and_noninteger_minutes_refused(policy):
    term = _term(1, "76000")
    with pytest.raises(ValueError, match="ECONOMICS_LINE_MISMATCH"):
        EconomicsRegistry({2: term}, policy)
    registry = _registry(policy, term)
    with pytest.raises(ValueError, match="COMPLETION_LINE_MISMATCH"):
        registry.derive_priority_weights({1: Completion(2, "KNOWN", DUE, None, None)})
    for minute in (True, DUE + 0.5):
        with pytest.raises(TypeError):
            registry.penalty(1, minute)
        with pytest.raises(TypeError):
            registry.derive_priority_weights({1: minute})


def test_invalid_direct_inputs_cannot_generate_a_credit_or_hide_unknowns(policy):
    registry = _registry(
        policy,
        _term(1, "-1"),
        replace(_term(2, "1"), daily_rate_cents=None),
        _term(3, "1", due=None),
        replace(_term(4, "1"), currency="EUR"),
        _term(5, "0"),
    )
    for line, status, reason in (
        (1, "UNSUPPORTED", "DAILY_RATE_INVALID"),
        (2, "UNKNOWN", "ECON_ROW_INVALID"),
        (3, "UNKNOWN", "DUE_UNKNOWN"),
        (4, "UNSUPPORTED", "UNSUPPORTED_CURRENCY"),
        (6, "UNKNOWN", "ECONOMICS_MISSING"),
    ):
        assert registry.unpriced(line) == (status, reason)
        assert not registry.supported(line)
        with pytest.raises(ValueError, match=reason):
            registry.penalty(line, DUE + 5)
    assert registry.unpriced(5) is None


def test_owner_table_preserves_every_decimal_and_one_minute_fraction(policy):
    path = Path(__file__).resolve().parents[2] / "fixtures/economics/airline_economic_proxy.csv"
    rows = load_rate_table(path).rows
    assert len(rows) == 94
    # Stress low ambient precision. Conversion and all candidate comparisons must remain exact.
    with localcontext() as context:
        context.prec = 2
        registry = _registry(policy, *(_term(i, row["daily_rate"]) for i, row in enumerate(rows)))
        for i, row in enumerate(rows):
            numerator, denominator = Decimal(row["daily_rate"]).as_integer_ratio()
            minute_cost = Fraction(100 * numerator, 1440 * denominator)
            assert registry.penalty(i, DUE + 1) == minute_cost
            assert registry.controllable(i, DUE + 73_001, DUE + 73_000) == minute_cost


def test_no_float_in_money():
    """Leave all monetary division explicit in Fraction. Path joins use the same operator."""
    root = Path(__file__).resolve().parents[2] / "focus"
    sources = [*sorted((root / "economics").rglob("*.py")), root / "engine/max/optimizer/comparator.py"]
    for path in sources:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = getattr(node.func, "id", getattr(node.func, "attr", ""))
                assert func not in {"float", "round"}, (path, node.lineno)
            elif isinstance(node, ast.Constant):
                assert type(node.value) is not float, (path, node.lineno)
            elif isinstance(node, (ast.BinOp, ast.AugAssign)) and isinstance(node.op, ast.Div):
                # Only the existing filesystem operations are exempt.
                assert (path.name, ast.unparse(node)) in {
                    ("rate_file.py", "output / name"),
                    ("rate_file.py", "staged / name"),
                    ("rates_cli.py", "cfg.runtime_dir / cfg.scenario_id"),
                }, (path, node.lineno, ast.unparse(node))
