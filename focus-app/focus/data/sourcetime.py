"""Source wall clocks, UTC columns and site calendar boundaries (DC-01–03).

Capture retains source values. Converting a naive source-local timestamp is an
explicit operation so missing zone information never becomes an assumed offset.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from focus.codec import strict_loads
from focus.timebase import Resolution, TimebaseError, resolve_local


class SourceTimeError(ValueError):
    def __init__(self, code: str, entry: str | None = None):
        self.code = code
        self.entry = entry
        super().__init__(code if entry is None else f"{code} ({entry})")


class SourceTimezonePolicyInvalid(SourceTimeError):
    def __init__(self, entry: str):
        super().__init__("SOURCE_TIMEZONE_POLICY_INVALID", entry)


def _zone(key: str, name: object) -> ZoneInfo:
    if type(name) is not str or not name or "\0" in name:
        raise SourceTimezonePolicyInvalid(key)
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError, OSError):
        raise SourceTimezonePolicyInvalid(key) from None


# datetime.fromisoformat alone accepts compact dates, arbitrary separators,
# offset seconds, and fractions beyond the SQL contracts' microsecond limit.
_STAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])?"
)


def parse_datetime(value: object) -> datetime:
    """Parse a driver datetime or a source timestamp without assigning a zone."""
    if type(value) is datetime:
        return value
    if isinstance(value, datetime):
        # Return a standard datetime even for pymssql's datetime2 subclass.
        # Stage 02's immutable records deliberately require the exact type.
        return datetime.combine(value.date(), value.timetz())
    if type(value) is str and _STAMP.fullmatch(value):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise SourceTimeError("BAD_SOURCE_DATETIME")


def utc_column(column: str) -> bool:
    return column.endswith(("_UTC", "Utc"))


def _instant(dt: datetime, by_name: bool, zone: ZoneInfo | None) -> tuple[datetime, Resolution | None]:
    if dt.utcoffset() is not None:
        return dt.astimezone(UTC), None
    if by_name:
        return dt.replace(tzinfo=UTC), None
    if zone is None:
        raise TimebaseError("SOURCE_TIMEZONE_POLICY_MISSING")
    return resolve_local(dt, zone)


@lru_cache(maxsize=4096)
def _text_instant(
    text: str, by_name: bool, zone: ZoneInfo | None
) -> tuple[datetime, Resolution | None]:
    # Only immutable source text and the effective clock rules may be shared.
    # Dataset-specific exceptions and resolution counts belong to each visit.
    return _instant(parse_datetime(text), by_name, zone)


class ConversionCounter:
    """One counter per capture or run. A snapshot never aliases the live counts."""

    def __init__(self):
        self._counts: dict[str, dict[str, int]] = {}

    def record(self, dataset: str, resolution: Resolution | None) -> None:
        if resolution is not None:
            counts = self._counts.setdefault(dataset, {"SHIFT_FORWARD": 0, "FIRST_OCCURRENCE": 0})
            counts[resolution] += 1

    def snapshot(self) -> dict[str, dict[str, int]]:
        return {key: dict(counts) for key, counts in self._counts.items()}


@dataclass(frozen=True, slots=True)
class TimezonePolicy:
    zones: Mapping[str, ZoneInfo]
    site_zone: ZoneInfo
    fixture_zone: ZoneInfo | None
    counter: ConversionCounter = field(default_factory=ConversionCounter, compare=False, repr=False)

    @classmethod
    def from_settings(
        cls,
        map_json: str | Mapping[str, str] | None,
        site_zone: str,
        fixture_zone: str | None = None,
    ) -> TimezonePolicy:
        """Validate the whole map and both default zones before reading any rows."""
        if map_json is None:
            raw = {}
        elif isinstance(map_json, str):
            try:
                raw = strict_loads(map_json)
            except ValueError:
                raise SourceTimezonePolicyInvalid("FOCUS_SOURCE_TIMEZONE_MAP_JSON") from None
        else:
            raw = map_json
        if not isinstance(raw, Mapping):
            raise SourceTimezonePolicyInvalid("FOCUS_SOURCE_TIMEZONE_MAP_JSON")
        zones = {}
        for key, value in raw.items():
            if type(key) is not str or not key.strip():
                raise SourceTimezonePolicyInvalid("FOCUS_SOURCE_TIMEZONE_MAP_JSON")
            zones[key] = _zone(key, value)
        return cls(
            MappingProxyType(zones),
            _zone("shift.timezone", site_zone),
            _zone("source_timezone", fixture_zone) if fixture_zone is not None else None,
        )

    def zone_for(self, dataset: str) -> ZoneInfo | None:
        return self.zones.get(dataset, self.zones.get("*", self.fixture_zone))

    def _local(self, dataset: str, wall: datetime, zone: ZoneInfo) -> datetime:
        try:
            value, resolution = resolve_local(wall, zone)
        except TimebaseError as exc:
            raise SourceTimeError(exc.code, dataset) from None
        except OverflowError:
            raise SourceTimeError("BAD_SOURCE_DATETIME", dataset) from None
        self.counter.record(dataset, resolution)
        return value

    def instant(self, dataset: str, column: str, value: object) -> datetime:
        by_name = utc_column(column)
        zone = None if by_name else self.zone_for(dataset)
        try:
            if type(value) is str and len(value) <= 32 and (zone is None or type(zone) is ZoneInfo):
                instant, resolution = _text_instant(value, by_name, zone)
            else:
                # Driver timestamps may carry distinct folds which compare equal.
                instant, resolution = _instant(parse_datetime(value), by_name, zone)
        except TimebaseError as exc:
            raise SourceTimeError(exc.code, dataset) from None
        except OverflowError:
            raise SourceTimeError("BAD_SOURCE_DATETIME", dataset) from None
        if resolution is not None:
            self.counter.record(dataset, resolution)
        return instant

    def site_midnight(self, d: date, *, dataset: str = "calendar") -> datetime:
        if type(d) is not date:
            raise SourceTimeError("BAD_SOURCE_DATE", dataset)
        return self._local(dataset, datetime.combine(d, time.min), self.site_zone)

    def site_end_of_date(self, d: date, *, dataset: str = "calendar") -> datetime:
        """Exclusive end of a calendar date, including days with 23 or 25 hours."""
        if type(d) is not date or d == date.max:
            raise SourceTimeError("BAD_SOURCE_DATE", dataset)
        return self.site_midnight(d + timedelta(days=1), dataset=dataset)
