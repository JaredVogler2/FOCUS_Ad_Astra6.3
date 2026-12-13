"""Policy-based ShiftLike double until stage 10 supplies the full calendar."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import cache

from focus.config import load_settings
from focus.policy import load_policy_set
from focus.timebase import resolve_local, to_minute


@dataclass(frozen=True)
class Requirements:
    codes: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def required_codes(self):
        return self.codes


@dataclass(frozen=True)
class FixtureShift:
    id: str
    site: str
    start_date: date
    number: int
    start: int
    end: int
    regular_windows: tuple[tuple[int, int], ...]
    ot_windows: tuple[tuple[int, int], ...]
    regular_cap: int


@cache
def _policy():
    return load_policy_set(load_settings({})).planning


def fixture_shift(day: date, number: int, ot_minutes: int = 60, *, site="DEMO"):
    policy = _policy()
    n = str(number)
    if type(number) is not int or number not in (1, 2, 3) or not 0 <= ot_minutes <= 60:
        raise ValueError("INVALID_SHIFT")
    wall = datetime.combine(day, time.fromisoformat(policy.map("shift.start_local")[n]))

    def at(offset):
        return to_minute(
            resolve_local(wall + timedelta(minutes=offset), policy.str("shift.timezone"))[0]
        )

    start, end = at(0), at(policy.map("shift.wall_minutes")[n])
    regular = []
    cursor = start
    for window in policy.map("shift.protected_windows")[n]:
        left, right = at(window["offset"]), at(window["offset"] + window["minutes"])
        if left > cursor:
            regular.append((cursor, min(left, end)))
        cursor = max(cursor, right)
    if cursor < end:
        regular.append((cursor, end))
    cap = min(policy.map("shift.regular_minutes")[n], sum(b - a for a, b in regular))
    ot = ((end, end + ot_minutes),) if ot_minutes else ()
    return FixtureShift(
        f"{site}:{day}:S{number}", site, day, number, start, end, tuple(regular), ot, cap
    )
