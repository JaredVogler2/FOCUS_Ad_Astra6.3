"""A61. The publication instant and same-cut gate are the only valuation inputs."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from types import SimpleNamespace

import pytest

from focus.analytics import points
from focus.config import load_settings
from focus.policy import load_policy_set

VALUATION = date(2026, 10, 26)
ACCEPTED = datetime(2026, 10, 27, 3, 10, tzinfo=UTC)


@pytest.fixture(scope="module")
def policy():
    return load_policy_set(load_settings({})).grading


def _unit(gate, basis="actual_cs_gate"):
    return SimpleNamespace(
        gate_date=gate,
        gate_basis=basis,
        standard_person_minutes=Fraction(300),
        timezone="America/New_York",
    )


def test_gate_factor_ages_and_bases(policy):
    gate = date(2026, 10, 20)
    for age, factor in ((-2, 0), (0, 0), (2, Fraction(2, 5)), (3, Fraction(3, 5)), (5, 1), (7, 1)):
        result = points.behind_factor(gate + timedelta(days=age), gate, policy)
        assert isinstance(result, Fraction) and result == factor
    assert points.behind_factor(VALUATION, None, policy) is None
    assert points.effective_gate_date("actual_cs_gate", gate, policy) == gate
    proxy = points.effective_gate_date("baseline_proxy", gate, policy)
    assert proxy == date(2026, 10, 22)
    assert points.effective_gate_date("already_grace_adjusted_proxy", proxy, policy) == proxy
    name = "gate.date_basis"
    variant = replace(
        policy, values={**policy.values, name: replace(policy.raw(name), value="baseline_proxy")}
    )
    frozen = points.freeze_recognition(_unit(gate, "baseline_proxy"), ACCEPTED, variant)
    assert (frozen.effective_gate_date, frozen.behind_factor, frozen.value - 60) == (
        proxy,
        Fraction(4, 5),
        Fraction("16.8"),
    )
    with pytest.raises(ValueError, match="UNSUPPORTED_GATE_BASIS"):
        points.effective_gate_date("assume_on_time", gate, policy)


def test_valuation_date_is_site_local(policy):
    frozen = points.freeze_recognition(_unit(date(2026, 10, 24)), ACCEPTED, policy)
    assert frozen.behind_factor == Fraction(2, 5) and frozen.value == Fraction("68.4")
    next_day = points.freeze_recognition(_unit(date(2026, 10, 24)), ACCEPTED.replace(hour=4), policy)
    assert next_day.behind_factor == Fraction(3, 5)
    missing = points.freeze_recognition(_unit(None), ACCEPTED, policy)
    assert missing.behind_factor is None and missing.effective_gate_date is None
    assert missing.reasons == ("GATE_UNAVAILABLE",) and missing.value == 60
    today = points.freeze_recognition(_unit(VALUATION), ACCEPTED, policy)
    assert today.behind_factor == 0 and today.value == 60 and not today.reasons
    assert frozen.value == Fraction("68.4")


def test_fractional_segments_and_frozen_basis_never_fall_back_to_float(policy):
    assert points.recognition_value(Fraction(300, 7), Fraction(2, 5), policy) == Fraction("68.4") / 7
    with pytest.raises(ValueError, match="INVALID_STANDARD_EFFORT"):
        points.recognition_value(300.0, Fraction(2, 5), policy)
    with pytest.raises(ValueError, match="INVALID_BEHIND_FACTOR"):
        points.recognition_value(300, 0.4, policy)
    with pytest.raises(ValueError, match="GATE_BASIS_MISMATCH"):
        points.freeze_recognition(_unit(VALUATION, "baseline_proxy"), ACCEPTED, policy)


@pytest.mark.parametrize(
    ("name", "value"),
    (
        ("gate.weight", -1),
        ("gate.weight", 0.35),
        ("gate.cap_days", 0),
        ("gate.proxy_grace_days", -1),
        ("gate.date_basis", "guessed"),
        ("recognition.base_divisor", 0),
        ("xp.offplan_earns", True),
    ),
)
def test_invalid_recognition_rule_rejected_without_valuing_work(policy, name, value, monkeypatch):
    from focus.analytics.progression import validate_policy

    def unexpected(*args):
        pytest.fail("Rule validation cannot derive new awards on a reader")

    monkeypatch.setattr(points, "recognition_value", unexpected)
    monkeypatch.setattr(points, "behind_factor", unexpected)
    validate_policy(policy)
    variant = replace(policy, values={**policy.values, name: replace(policy.raw(name), value=value)})
    with pytest.raises(ValueError, match="RECOGNITION_POLICY_INVALID"):
        validate_policy(variant)
