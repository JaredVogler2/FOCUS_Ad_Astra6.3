"""Exact late-delivery exposure and the fleet's marginal search priorities (C27, C42)."""

from __future__ import annotations

from collections.abc import Mapping
from fractions import Fraction
from types import MappingProxyType

from focus.economics.types import AircraftEconomics, Completion, WeightRecord
from focus.policy import Policy, PolicyError

_DAY = 1440
_FALLBACK = "COMPLETION_UNKNOWN: marginal evaluated at the due instant"


def penalty_curve(policy: Policy) -> str:
    """Resolution reports unsupported curves explicitly on each aircraft."""
    return policy.str("economics.penalty_curve")


def cap_policy(policy: Policy) -> str:
    mode = policy.str("economics.cap_policy")
    if mode != "EXPLICIT_ONLY":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.cap_policy")
    return mode


def _unpriced(term: AircraftEconomics, curve: str) -> tuple[str, str] | None:
    if term.status in ("UNKNOWN", "UNSUPPORTED"):
        return term.status, term.reasons[0] if term.reasons else term.status
    # Guard direct callers too. Never treat a new curve as linear.
    if curve != "LINEAR_DAILY" or term.curve != curve:
        return "UNSUPPORTED", "UNSUPPORTED_CURVE"
    if term.currency is not None and term.currency != "USD":
        return "UNSUPPORTED", "UNSUPPORTED_CURRENCY"
    if term.daily_rate_cents is None:
        return "UNKNOWN", "ECON_ROW_INVALID"
    if term.daily_rate_cents < 0:
        return "UNSUPPORTED", "DAILY_RATE_INVALID"
    if term.due_minute is None:
        return "UNKNOWN", "DUE_UNKNOWN"
    return None


def _finish(line: int, value: int | None | Completion) -> int | None:
    if isinstance(value, Completion):
        if value.line != line:
            raise ValueError("COMPLETION_LINE_MISMATCH")
        if value.state not in ("KNOWN", "CONDITIONAL"):
            return None
        value = value.finish_minute
    if value is not None and type(value) is not int:
        raise TypeError("expected integer UTC completion minute")
    return value


class EconomicsRegistry:
    """One read-only set of resolved economics for the whole planning cut."""

    def __init__(self, economics: Mapping[int, AircraftEconomics], policy: Policy):
        cap_policy(policy)
        self.policy = policy
        self.economics = MappingProxyType(dict(economics))
        self._days = policy.int("economics.weight_horizon_days")
        if self._days <= 0:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.weight_horizon_days")
        curve = penalty_curve(policy)
        self._unpriced = {}
        for line, term in self.economics.items():
            if type(line) is not int or line != term.line:
                raise ValueError("ECONOMICS_LINE_MISMATCH")
            if problem := _unpriced(term, curve):
                self._unpriced[line] = problem

    def supported(self, line: int) -> bool:
        return line in self.economics and line not in self._unpriced

    def unpriced(self, line: int) -> tuple[str, str] | None:
        """Status and first cause for an unpriced line, or None for a usable rate and due."""
        if line not in self.economics:
            return "UNKNOWN", "ECONOMICS_MISSING"
        return self._unpriced.get(line)

    def penalty(self, line: int, minute: int) -> Fraction:
        """Fractional cents. Only explicit terms can cap the modeled charge.

        A liability checkpoint is a lower bound on the resulting exposure,
        including when it exceeds the cap on modeled charges.
        """
        if type(minute) is not int:
            raise TypeError("expected integer UTC minute")
        if problem := self.unpriced(line):
            raise ValueError(problem[1])
        term = self.economics[line]
        delay = max(0, minute - term.due_minute)
        modeled = Fraction(term.daily_rate_cents * delay, _DAY)
        if term.cap_cents is not None:
            modeled = min(modeled, term.cap_cents)
        if term.accrued_floor_cents is not None:
            modeled = max(modeled, term.accrued_floor_cents)
        return modeled

    def unavoidable(self, line: int, cutoff: int) -> Fraction:
        return self.penalty(line, cutoff)

    def controllable(self, line: int, minute: int, cutoff: int) -> Fraction:
        return self.penalty(line, minute) - self.unavoidable(line, cutoff)

    def marginal(self, line: int, minute: int, days: int | None = None) -> Fraction:
        if days is not None and (type(days) is not int or days < 0):
            raise ValueError("INVALID_WEIGHT_HORIZON")
        now = self.penalty(line, minute)
        return self.penalty(line, minute + _DAY * (days or self._days)) - now

    def derive_priority_weights(
        self, completions: Mapping[int, Completion | int | None]
    ) -> dict[int, WeightRecord]:
        """Evaluate at projected finish or, for search only, at the due instant.

        Unpriced lines remain visible with no weight. A fleet whose supported
        marginals are all zero has no economic pressure to rank those lines.
        """
        records = {}
        marginals = {}
        top = Fraction(0)
        for line, term in self.economics.items():
            if line in self._unpriced:
                status, code = self._unpriced[line]
                records[line] = WeightRecord(line, status, None, None, None, None, code)
                continue
            finish = _finish(line, completions.get(line))
            at = term.due_minute if finish is None else finish
            basis = _FALLBACK if finish is None else "PROJECTED_COMPLETION"
            cost = self.marginal(line, at)
            top = max(top, cost)
            marginals[line] = term.daily_rate_cents, at, cost, basis
        for line, (rate, at, cost, basis) in marginals.items():
            normalized = Fraction(cost, top) if top else Fraction(0)
            records[line] = WeightRecord(line, "WEIGHTED", rate, at, cost, normalized, basis)
        return records
