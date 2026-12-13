"""Value types for reversible, simultaneous bookings on the physical UTC timeline."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from focus.contracts.planning import DutyKind
from focus.contracts.services import Segments

type Windows = tuple[tuple[int, int], ...]


class LedgerError(Exception):
    def __init__(self, code: str, detail: str = ""):
        self.code = code
        self.detail = detail
        super().__init__(f"{code}: {detail}" if detail else code)


@dataclass(frozen=True, slots=True)
class PersonWindow:
    person: str
    shift_id: str
    pool_id: str
    regular: Windows
    ot: Windows
    regular_cap: int
    ot_cap: int
    _open: Windows = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        if (
            type(self.regular_cap) is not int
            or self.regular_cap < 0
            or type(self.ot_cap) is not int
            or not 0 <= self.ot_cap <= 60
        ):
            raise LedgerError("INVALID_DUTY_CAP")
        windows = []
        for key in ("regular", "ot"):
            intervals = tuple((a, b) for a, b in getattr(self, key))
            if any(type(a) is not int or type(b) is not int or a >= b for a, b in intervals):
                raise LedgerError("INVALID_PERSON_WINDOW")
            object.__setattr__(self, key, tuple(sorted(intervals)))
        for start, end in sorted((*self.regular, *self.ot)):
            if windows and start < windows[-1][1]:
                raise LedgerError("OVERLAPPING_PERSON_WINDOWS")
            if windows and start == windows[-1][1]:
                windows[-1] = windows[-1][0], end
            else:
                windows.append((start, end))
        object.__setattr__(self, "_open", tuple(windows))

    @property
    def span(self) -> tuple[int, int] | None:
        return (self._open[0][0], self._open[-1][1]) if self._open else None

    def open_windows(self) -> Windows:
        return self._open


@dataclass(frozen=True, slots=True)
class DutyItem:
    id: str
    person: str
    start: int
    end: int
    kind: DutyKind
    line: int | None
    origin_line: int | None
    location_known: bool
    shift_id: str
    pool_id: str | None
    assignment_id: str | None
    locked: bool = False

    @property
    def minutes(self) -> int:
        return self.end - self.start


@dataclass(frozen=True, slots=True)
class BookingRequest:
    assignment_id: str
    crew: tuple[str, ...]
    line: int
    shift_id: str
    pool_id: str
    segments: Segments
    kind: DutyKind = "WORK"
    tools: tuple[str, ...] = ()

    def args(self) -> tuple:
        return (
            self.assignment_id,
            self.crew,
            self.line,
            self.shift_id,
            self.pool_id,
            self.segments,
            self.kind,
            self.tools,
        )


@dataclass(frozen=True, slots=True)
class Booking:
    assignment_id: str
    kind: DutyKind
    line: int
    shift_id: str
    pool_id: str
    crew: tuple[str, ...]
    segments: Segments
    tools: tuple[str, ...]
    new_shift_items: Mapping[str, tuple[DutyItem, ...]] = field(repr=False, hash=False)

    def __post_init__(self):
        object.__setattr__(
            self,
            "new_shift_items",
            MappingProxyType({person: tuple(items) for person, items in self.new_shift_items.items()}),
        )

    def request(self) -> BookingRequest:
        return BookingRequest(
            self.assignment_id,
            self.crew,
            self.line,
            self.shift_id,
            self.pool_id,
            self.segments,
            self.kind,
            self.tools,
        )
