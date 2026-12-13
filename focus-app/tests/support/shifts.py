"""Policy-based ShiftLike double until stage 10 supplies the full calendar."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import cache
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.policy import load_policy_set
from focus.timebase import from_minute, resolve_local, to_minute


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


def shift_row(snapshot, shift, policy):
    start, end = from_minute(shift.start), from_minute(shift.end)
    zone = site_timezone(policy)
    regular = [(from_minute(a), from_minute(b)) for a, b in shift.regular_windows]
    number = str(shift.number)
    protected = [
        (
            start + timedelta(minutes=w["offset"]),
            start + timedelta(minutes=w["offset"] + w["minutes"]),
            w["kind"],
        )
        for w in policy.map("shift.protected_windows")[number]
    ]
    cutoff = shift.regular_cap - policy.int("shift.no_start_buffer_minutes")
    return {
        "SnapshotId": snapshot.id,
        "ShiftId": shift.id,
        "Site": shift.site,
        "ShiftDate": shift.start_date,
        "ShiftNumber": shift.number,
        "TimeZone": zone,
        "StartLocal": start.astimezone(ZoneInfo(zone)).replace(tzinfo=None),
        "StartUtc": start,
        "EndUtc": end,
        "WallMinutes": shift.end - shift.start,
        "NominalRegularMinutes": policy.map("shift.regular_minutes")[number],
        "OpenRegularMinutes": sum(b - a for a, b in shift.regular_windows),
        "RegularCapMinutes": shift.regular_cap,
        "NoStartCutoffCoord": cutoff,
        "NoStartCutoffUtc": regular[-1][1] - timedelta(minutes=shift.regular_cap - cutoff),
        "RegularWindowsJson": canonical_bytes(regular).decode(),
        "ProtectedWindowsJson": canonical_bytes(protected).decode(),
        "OtWindowStartUtc": from_minute(shift.ot_windows[0][0]) if shift.ot_windows else None,
        "OtWindowEndUtc": from_minute(shift.ot_windows[0][1]) if shift.ot_windows else None,
        "OtMaxMinutes": policy.int("shift.maximum_ot_minutes"),
        "DstAdjusted": False,
    }
