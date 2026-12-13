"""Exact recognition inputs at plan acceptance. No performance or eligibility decisions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from fractions import Fraction
from typing import Literal
from zoneinfo import ZoneInfo

from focus.policy import Policy, PolicyError
from focus.timebase import as_utc

GateBasis = Literal["actual_cs_gate", "baseline_proxy", "already_grace_adjusted_proxy"]


@dataclass(frozen=True, slots=True)
class FrozenRecognition:
    basis: GateBasis
    effective_gate_date: date | None
    behind_factor: Fraction | None
    value: Fraction
    reasons: tuple[str, ...]


def gate_basis(policy: Policy) -> GateBasis:
    basis = policy.str("gate.date_basis").lower()
    if basis not in ("actual_cs_gate", "baseline_proxy", "already_grace_adjusted_proxy"):
        raise ValueError("UNSUPPORTED_GATE_BASIS")
    return basis


def gate_grace_days(basis: GateBasis, policy: Policy) -> int:
    if basis in ("actual_cs_gate", "already_grace_adjusted_proxy"):
        return 0
    if basis != "baseline_proxy":
        raise ValueError("UNSUPPORTED_GATE_BASIS")
    grace = policy.int("gate.proxy_grace_days")
    if grace < 0:
        raise ValueError("RECOGNITION_POLICY_INVALID")
    return grace


def gate_cap_days(policy: Policy) -> int:
    cap = policy.int("gate.cap_days")
    if cap <= 0:
        raise ValueError("RECOGNITION_POLICY_INVALID")
    return cap


def effective_gate_date(basis: GateBasis, source_gate_date: date | None, policy: Policy) -> date | None:
    """Apply recognition grace once, independently of aircraft delivery economics."""
    grace = gate_grace_days(basis, policy)
    return None if source_gate_date is None else source_gate_date + timedelta(days=grace)


def behind_factor(valuation_date: date, gate_date: date | None, policy: Policy) -> Fraction | None:
    if gate_date is None:
        return None
    cap = gate_cap_days(policy)
    days = max((valuation_date - gate_date).days, 0)
    return Fraction(min(days, cap), cap)


def recognition_value(spm: int | Fraction, factor: Fraction | None, policy: Policy) -> Fraction:
    divisor = policy.int("recognition.base_divisor")
    weight = policy.int("gate.weight")
    if divisor <= 0 or weight < 0:
        raise ValueError("RECOGNITION_POLICY_INVALID")
    if type(spm) not in (int, Fraction) or spm < 0:
        raise ValueError("INVALID_STANDARD_EFFORT")
    if factor is not None and (type(factor) is not Fraction or not 0 <= factor <= 1):
        raise ValueError("INVALID_BEHIND_FACTOR")
    base = Fraction(spm, divisor)
    return base if factor is None else base * (1 + Fraction(weight, 100) * factor)


def freeze_recognition(
    unit, accepted_at_utc: datetime, policy: Policy, *, timezone: str | None = None
) -> FrozenRecognition:
    """Value the signed gate in the signed planning zone, with the pinned grading rules."""
    # The grading bundle does not own the site timezone. The caller supplies
    # the top-level signed zone or an input unit already carrying that zone.
    zone = timezone if timezone is not None else unit.timezone
    valuation = as_utc(accepted_at_utc).astimezone(ZoneInfo(zone)).date()
    basis = gate_basis(policy)
    if unit.gate_basis != basis:
        raise ValueError("GATE_BASIS_MISMATCH")
    effective = effective_gate_date(basis, unit.gate_date, policy)
    factor = behind_factor(valuation, effective, policy)
    return FrozenRecognition(
        basis,
        effective,
        factor,
        recognition_value(unit.standard_person_minutes, factor, policy),
        ("GATE_UNAVAILABLE",) if factor is None else (),
    )


def validate_recognition_policy(policy: Policy) -> None:
    """Recognition supplements verified planned completions only (D-33)."""
    try:
        gate_basis(policy)
        valid = (
            policy.purpose == "GRADING"
            and policy.int("gate.cap_days") > 0
            and policy.int("gate.proxy_grace_days") >= 0
            and policy.int("gate.weight") >= 0
            and policy.int("recognition.base_divisor") > 0
            and not policy.bool("xp.offplan_earns")
            and set(policy.seq("xp.zero_value_events"))
            == {"dependency_unlocked", "commitment_kept", "excusal_decided", "badge_earned"}
        )
    except (PolicyError, ValueError, TypeError) as exc:
        raise ValueError("RECOGNITION_POLICY_INVALID") from exc
    if not valid:
        raise ValueError("RECOGNITION_POLICY_INVALID")
