"""Injectable UTC clocks for the host and its fixture requests."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from focus.timebase import as_utc


class Clock(Protocol):
    def now(self) -> datetime: ...


@dataclass(frozen=True, slots=True)
class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class FixedClock:
    at: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "at", as_utc(self.at))

    def now(self) -> datetime:
        return self.at


# Prompt 03 §4.1 fixes the synthetic host clock independently of wall time.
FIXTURE_CLOCK = FixedClock(datetime(2026, 10, 26, 10, tzinfo=UTC))
# Explicitly selected only for reviewing the closed synthetic shift.
CLOSED_DEMO_CLOCK = FixedClock(datetime(2026, 10, 26, 20, tzinfo=UTC))
