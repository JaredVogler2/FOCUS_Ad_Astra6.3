"""Offline cost ordering from three comparable, independently priced fleet outcomes.

Inputs are exact nonnegative integer counts of a common monetary quantum.
The caller must certify that ALL comparable prices lie on that grid. No
projection rounded for display or floating point amount can supply this proof.
"""

from fractions import Fraction

from tools.scoring_lab.fleet_choice import HUNDRED, Withheld


def protected_points(*, planned, observed, idle, execution, comparable, certified):
    """Use at most half a price step for verified work to break economic ties."""
    if comparable is not True or certified is not True:
        raise Withheld("UNVERIFIED_PRICE_CONTEXT")
    if any(type(p) is not int or p < 0 for p in (planned, observed, idle)):
        raise Withheld("UNPRICED_OR_INEXACT_FLEET")
    if not planned <= observed <= idle:
        raise Withheld("PRICE_OUTSIDE_COMPARISON")
    if type(execution) not in (int, Fraction) or not 0 <= execution <= HUNDRED:
        raise Withheld("INVALID_EXECUTION")
    return (200 * (idle - observed) + Fraction(execution)) / (2 * (idle - planned) + 1)
