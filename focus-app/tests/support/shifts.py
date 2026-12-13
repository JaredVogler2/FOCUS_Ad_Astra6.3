"""Fixtures use the same physical windows and cutoffs as planning and validation."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date
from functools import cache

from focus.calendar import Shift as FixtureShift
from focus.calendar import ShiftPolicy, build_shift
from focus.config import load_settings
from focus.policy import load_policy_set

__all__ = ["FixtureShift", "Requirements", "fixture_shift", "shift_row"]


@dataclass(frozen=True)
class Requirements:
    codes: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def required_codes(self):
        return self.codes


@cache
def _policy():
    return ShiftPolicy.from_policy(load_policy_set(load_settings({})).planning)


def fixture_shift(day: date, number: int, ot_minutes: int = 60, *, site="DEMO"):
    shift = build_shift(day, number, _policy(), site)
    if type(ot_minutes) is not int or not 0 <= ot_minutes <= shift.maximum_ot_minutes:
        raise ValueError("INVALID_SHIFT")
    if ot_minutes == shift.maximum_ot_minutes:
        return shift
    # A test may deliberately supply a smaller physical OT window.
    return replace(shift, ot_windows=((shift.end, shift.end + ot_minutes),) if ot_minutes else ())


def shift_row(snapshot, shift, policy):
    from focus.data.calendar_projection import shift_row as project

    return project(snapshot, shift, policy)
