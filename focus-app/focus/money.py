"""Exact integer or fractional cents. Round only at a display boundary (D-05, DC-13)."""

from __future__ import annotations

import math
import re
from decimal import Decimal
from fractions import Fraction

from focus.codec import FloatNotAllowed, NonfiniteNumber

Money = int | Fraction


class MoneyError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _reject_inexact(value: object) -> None:
    if isinstance(value, float):
        raise FloatNotAllowed() if math.isfinite(value) else NonfiniteNumber()
    if isinstance(value, Decimal) and not value.is_finite():
        raise NonfiniteNumber()


def cents_from_decimal_string(s: str) -> Fraction:
    """Convert a decimal(19,4) dollar source exactly, including sub-cent amounts."""
    _reject_inexact(s)
    if not isinstance(s, str):
        raise TypeError("expected a decimal dollar string")
    if s.lower().lstrip("+-") in {"nan", "snan", "inf", "infinity"}:
        raise NonfiniteNumber()
    if not re.fullmatch(r"-?[0-9]+(?:\.[0-9]{1,4})?", s):
        raise MoneyError("INVALID_MONEY")
    if len(s.partition(".")[0].lstrip("-0")) > 15:
        raise MoneyError("MONEY_OUT_OF_RANGE")
    return Fraction(Decimal(s)) * 100


def _exact(value: Money) -> Fraction:
    _reject_inexact(value)
    if type(value) is not int and not isinstance(value, Fraction):
        raise TypeError("expected integer or Fraction cents")
    return Fraction(value)


def _display(value: Fraction, places: int) -> Decimal:
    # Fraction.__round__ uses exact ties-to-even. Construct the scaled Decimal
    # directly so precision settings cannot turn a near tie into an exact tie.
    units = round(value * 10**places)
    if abs(units) >= 10**19:
        raise MoneyError("DISPLAY_OUT_OF_RANGE")
    return Decimal(f"{units}e-{places}")


def display_decimal(value: Money) -> Decimal:
    """Project an exact quantity into a decimal(19,6) display column."""
    return _display(_exact(value), 6)


def display_cents(cents: Money) -> Decimal:
    """Project cents into a decimal(19,2) CentsDisplay column, still in cents."""
    return _display(_exact(cents), 2)


def format_usd(cents: Money, *, whole_dollars: bool = False) -> str:
    """Format exact cents directly as USD without re-rounding a stored projection."""
    dollars = _display(_exact(cents) / 100, 0 if whole_dollars else 2)
    sign = "-" if dollars < 0 else ""
    return f"{sign}${dollars.copy_abs():,f}"
