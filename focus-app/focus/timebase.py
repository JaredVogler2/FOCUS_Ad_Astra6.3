"""UTC instants, integer engine minutes and local calendar boundaries (D-04, DC-02)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from typing import Literal
from zoneinfo import ZoneInfo

from focus.codec import NaiveDatetimeError

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_MINUTE = timedelta(minutes=1)
_MAX_DST_PROBE = timedelta(minutes=240)  # Data sources §2.4
Resolution = Literal["SHIFT_FORWARD", "FIRST_OCCURRENCE"]


class TimebaseError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def as_utc(dt: datetime) -> datetime:
    """Normalize an instant without attaching a zone to a naive clock reading."""
    if type(dt) is datetime and dt.tzinfo is UTC:
        return dt
    if not isinstance(dt, datetime):
        raise TypeError("expected datetime")
    if dt.utcoffset() is None:
        raise NaiveDatetimeError()
    return dt.astimezone(UTC)


@lru_cache(maxsize=8192)
def _utc_minute(instant: datetime) -> int:
    # Two local fold readings can compare equal. Only key by normalized UTC.
    return (instant - EPOCH) // _MINUTE


def to_minute(dt: datetime) -> int:
    """Floor an instant to the containing Unix minute, including before the epoch."""
    instant = as_utc(dt)
    if type(instant) is datetime and instant.tzinfo is UTC:
        return _utc_minute(instant)
    return (instant - EPOCH) // _MINUTE


def ceil_minute(dt: datetime) -> int:
    """First engine minute at or after a source instant, preserving exact boundaries."""
    instant = as_utc(dt)
    if type(instant) is datetime and instant.tzinfo is UTC:
        return _utc_minute(instant) + (1 if instant.second or instant.microsecond else 0)
    whole, remainder = divmod(instant - EPOCH, _MINUTE)
    return whole + (1 if remainder else 0)


def from_minute(m: int) -> datetime:
    if type(m) is not int:
        raise TypeError("expected integer UTC minute")
    return _minute_start(m)


@lru_cache(maxsize=8192)
def _minute_start(m: int) -> datetime:
    return EPOCH + m * _MINUTE


@dataclass(frozen=True, slots=True)
class Interval:
    """A nonempty half-open interval of physical time, [start, end)."""

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        # Normalize before comparing. During a fold two identical local readings can
        # denote distinct instants even when they share the same ZoneInfo object.
        start, end = as_utc(self.start), as_utc(self.end)
        if start >= end:
            raise TimebaseError("INTERVAL_EMPTY_OR_REVERSED")
        object.__setattr__(self, "start", start)
        object.__setattr__(self, "end", end)

    def contains(self, dt: datetime) -> bool:
        return self.start <= as_utc(dt) < self.end

    def __contains__(self, dt: datetime) -> bool:
        return self.contains(dt)

    def overlaps(self, other: Interval) -> bool:
        return self.start < other.end and other.start < self.end


def resolve_local(wall: datetime, tz: str | ZoneInfo) -> tuple[datetime, Resolution | None]:
    """Interpret a naive wall clock and return the DST rule for the source manifest.

    Ambiguous times take the earlier instant. Skipped times advance to the first
    valid instant after the gap, which can collapse both ends of a break.
    """
    if wall.tzinfo is not None:
        raise TypeError("expected a local clock reading without an offset")
    zone = ZoneInfo(tz) if isinstance(tz, str) else tz
    if not isinstance(zone, ZoneInfo):
        raise TypeError("expected an IANA time zone")
    if type(wall) is datetime and type(zone) is ZoneInfo:
        return _cached_local(wall, zone)
    return _resolve_clock(wall, zone)


def _resolve_clock(wall: datetime, zone: ZoneInfo) -> tuple[datetime, Resolution | None]:
    first = wall.replace(tzinfo=zone, fold=0)
    instant = first.astimezone(UTC)
    if first.utcoffset() == first.replace(fold=1).utcoffset():
        return instant, None
    if instant.astimezone(zone).replace(tzinfo=None) == wall:
        return instant, "FIRST_OCCURRENCE"

    # A gap fails the UTC round trip. Bisect the bounded local window to find
    # the transition itself, without carrying over the source seconds or fraction.
    def valid(candidate: datetime) -> bool:
        utc = candidate.replace(tzinfo=zone, fold=0).astimezone(UTC)
        return utc.astimezone(zone).replace(tzinfo=None) == candidate

    low, high = wall, wall + _MAX_DST_PROBE
    if not valid(high):
        raise TimebaseError("DST_GAP_UNRESOLVED")
    while high - low > timedelta.resolution:
        middle = low + (high - low) // 2
        if valid(middle):
            high = middle
        else:
            low = middle
    return high.replace(tzinfo=zone, fold=0).astimezone(UTC), "SHIFT_FORWARD"


# Keep the actual ZoneInfo identity in the key, so a timezone database reload
# cannot accidentally reuse rules from an old zone with the same name.
_cached_local = lru_cache(maxsize=4096)(_resolve_clock)


def local_to_utc(d: date, hh_mm: str, tz: str | ZoneInfo) -> datetime:
    if type(d) is not date:
        raise TypeError("expected a local calendar date")
    clock = time.fromisoformat(hh_mm)
    return resolve_local(datetime.combine(d, clock), tz)[0]


def start_of_local_day(d: date, tz: str | ZoneInfo) -> datetime:
    return local_to_utc(d, "00:00", tz)


def next_local_midnight(d: date, tz: str | ZoneInfo) -> datetime:
    """Exclusive end of the given local date, even on 23- and 25-hour days."""
    return start_of_local_day(d + timedelta(days=1), tz)
