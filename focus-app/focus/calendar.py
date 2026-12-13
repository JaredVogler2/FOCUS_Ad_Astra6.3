"""Shift geometry and line eligibility on a continuous UTC minute axis."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from functools import cache, lru_cache
from itertools import accumulate, pairwise
from types import MappingProxyType
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from focus.codec import content_sha256
from focus.contracts.runs import Shift
from focus.data.source_values import SourceValueError, canonical_value
from focus.policy import Policy, PolicyError
from focus.timebase import from_minute, local_to_utc, to_minute

if TYPE_CHECKING:
    from focus.data.readiness import Gap
    from focus.reasons import RuleDecision


_NUMBERS = (1, 2, 3)
_DAY = timedelta(days=1)


def site_timezone(policy: Policy) -> str:
    return policy.str("shift.timezone")


def maximum_ot_minutes(policy: Policy) -> int:
    minutes = policy.int("shift.maximum_ot_minutes")
    if not 0 <= minutes <= 60:  # S06 CK_SnapshotPoolMember_Ot
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift.maximum_ot_minutes")
    return minutes


def calendar_policy(policy: Policy) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    if policy.bool("calendar.extend_horizon"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "calendar.extend_horizon")
    selector = policy.str("calendar.generation_selector")
    if selector not in ("SINGLE_ACTIVE_LOAD", "MAX_LOAD_ID"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "calendar.generation_selector")
    working = tuple(s.strip().upper() for s in policy.seq("calendar.working_statuses"))
    blocked = tuple(s.strip().upper() for s in policy.seq("calendar.nonworking_statuses"))
    if not working or set(working).intersection(blocked) or "" in (*working, *blocked):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "calendar statuses")
    return selector, working, blocked


def calendar_coverage_enabled(policy: Policy) -> bool:
    return policy.bool("calendar.coverage_check")


@dataclass(frozen=True, slots=True)
class ShiftPolicy:
    """Validated local clock rules. The maps participate in equality for cache lookups."""

    timezone: str
    start_local: Mapping[int, time] = field(hash=False)
    wall_minutes: Mapping[int, int] = field(hash=False)
    regular_minutes: Mapping[int, int] = field(hash=False)
    protected: Mapping[int, tuple[tuple[str, int, int], ...]] = field(hash=False)
    no_start_buffer: int
    maximum_ot_minutes: int
    ot_window: tuple[str, int]
    dst_regular_cap: str
    nonexistent_local_time: str
    ambiguous_local_time: str

    def __post_init__(self) -> None:
        for name in ("start_local", "wall_minutes", "regular_minutes", "protected"):
            values = getattr(self, name)
            if set(values) != set(_NUMBERS):
                raise PolicyError("POLICY_VALUE_FORBIDDEN", name)
            object.__setattr__(self, name, MappingProxyType(dict(values)))
        if (
            self.dst_regular_cap != "MIN_NOMINAL_AND_OPEN_PHYSICAL"
            or self.nonexistent_local_time != "SHIFT_FORWARD"
            or self.ambiguous_local_time != "FIRST_OCCURRENCE"
            or self.ot_window[0] != "WALL_END"
            or min(self.no_start_buffer, self.maximum_ot_minutes, self.ot_window[1]) < 0
        ):
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift rules")
        for n in _NUMBERS:
            if (
                self.wall_minutes[n] <= 0
                or not 0 <= self.regular_minutes[n] <= self.wall_minutes[n]
                or any(duration < 0 for _, _, duration in self.protected[n])
            ):
                raise PolicyError("POLICY_VALUE_FORBIDDEN", f"S{n} minutes")

    @classmethod
    def from_policy(cls, policy: Policy) -> ShiftPolicy:
        if (
            policy.seq("shift.numbers") != _NUMBERS
            or policy.str("shift.date_label") != "start_date"
            or not policy.bool("shift.s3_nonworking_requires_next_working")
        ):
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift labels or eligibility")
        starts = policy.map("shift.start_local")
        walls = policy.map("shift.wall_minutes")
        regular = policy.map("shift.regular_minutes")
        protected = policy.map("shift.protected_windows")
        ot = policy.map("shift.ot_window")
        if any(set(m) != {"1", "2", "3"} for m in (starts, walls, regular, protected)):
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift numbers")
        return cls(
            site_timezone(policy),
            {int(n): time.fromisoformat(t) for n, t in starts.items()},
            {int(n): v for n, v in walls.items()},
            {int(n): v for n, v in regular.items()},
            {
                int(n): tuple((w["kind"], w["offset"], w["minutes"]) for w in windows)
                for n, windows in protected.items()
            },
            policy.int("shift.no_start_buffer_minutes"),
            maximum_ot_minutes(policy),
            (ot["anchor"], ot["minutes"]),
            policy.str("shift.dst_regular_cap"),
            policy.str("shift.nonexistent_local_time"),
            policy.str("shift.ambiguous_local_time"),
        )


def _instant_of_coord(windows: list[tuple[int, int]], coord: int, end: int) -> int:
    # Equality at a break points to the next open minute. A fully protected
    # shift has no valid start, even though its coordinate remains zero.
    for left, right in windows:
        if coord < right - left:
            return left + coord
        coord -= right - left
    return windows[-1][1] if windows else end


@lru_cache(maxsize=4096, typed=True)
def build_shift(day: date, number: int, policy: ShiftPolicy, site: str) -> Shift:
    if type(day) is not date or type(number) is not int or number not in _NUMBERS or not site:
        raise ValueError("INVALID_SHIFT")
    wall = datetime.combine(day, policy.start_local[number])

    def at(offset: int) -> int:
        local = wall + timedelta(minutes=offset)
        return to_minute(local_to_utc(local.date(), local.strftime("%H:%M"), policy.timezone))

    start, end = at(0), at(policy.wall_minutes[number])
    protected = sorted(
        (max(start, at(offset)), min(end, at(offset + length)), kind)
        for kind, offset, length in policy.protected[number]
    )
    protected = tuple(p for p in protected if p[0] < p[1])
    windows = []
    cursor = start
    for left, right, _ in protected:
        if left > cursor:
            windows.append((cursor, left))
        cursor = max(cursor, right)
    if cursor < end:
        windows.append((cursor, end))
    opened = sum(right - left for left, right in windows)
    nominal = policy.regular_minutes[number]
    cap = min(nominal, opened)
    cutoff = max(0, cap - policy.no_start_buffer)
    ot_length = policy.ot_window[1]
    return Shift(
        f"{site}:{day.isoformat()}:S{number}",
        site,
        day,
        number,
        start,
        end,
        tuple(windows),
        protected,
        ((end, end + ot_length),) if ot_length else (),
        nominal,
        opened,
        cap,
        cutoff,
        _instant_of_coord(windows, cutoff, end),
        policy.maximum_ot_minutes,
        end - start != policy.wall_minutes[number] or cap != nominal,
    )


def shifts_between(first: date, last: date, policy: ShiftPolicy, site: str) -> list[Shift]:
    """Templates for every local start date in the inclusive range, before line eligibility."""
    shifts = [
        build_shift(first + timedelta(days=offset), n, policy, site)
        for offset in range((last - first).days + 1)
        for n in _NUMBERS
    ]
    return sorted(shifts, key=lambda shift: shift.start)


def parse_shift_id(shift_id: str) -> tuple[str, date, int]:
    site, day, label = shift_id.rsplit(":", 2)
    start_date = date.fromisoformat(day)
    if not site or day != start_date.isoformat() or label not in ("S1", "S2", "S3"):
        raise ValueError("INVALID_SHIFT_ID")
    return site, start_date, int(label[1])


def local_date_of(minute: int, policy: ShiftPolicy) -> date:
    return from_minute(minute).astimezone(ZoneInfo(policy.timezone)).date()


def shift_containing(minute: int, policy: ShiftPolicy, site: str) -> Shift | None:
    """Find by wall bounds. Overlapping overtime never changes the shift label."""
    day = local_date_of(minute, policy)
    for label in (day, day - _DAY):
        for n in _NUMBERS:
            shift = build_shift(label, n, policy, site)
            if shift.start <= minute < shift.end:
                return shift
    return None


def shift_local_minute(day: date, number: int, wall: str, policy: ShiftPolicy, site: str) -> int:
    """Resolve a local clock within a shift, including the overnight rollover and end."""
    shift = build_shift(day, number, policy, site)
    clock = time.fromisoformat(wall)
    if clock.tzinfo is not None or clock.second or clock.microsecond:
        raise ValueError("INVALID_SHIFT_TIME")
    if clock < policy.start_local[number]:
        day += _DAY
    minute = to_minute(local_to_utc(day, wall, policy.timezone))
    if not shift.start <= minute <= shift.end:
        raise ValueError("TIME_OUTSIDE_SHIFT")
    return minute


def _coord(shift: Shift, t: int) -> int:
    total = 0
    for left, right in shift.regular_windows:
        if t <= left:
            break
        total += min(t, right) - left
    return total


def _next_open(shift: Shift, t: int) -> int | None:
    for left, right in shift.regular_windows:
        if t < right:
            return max(t, left)
    return None


def _advance(
    shift: Shift, start: int, minutes: int, ot_allowed: int
) -> tuple[int, tuple[tuple[int, int, bool], ...]] | None:
    """Check the duration fit independently of the phase start cutoff."""
    if minutes <= 0 or ot_allowed < 0 or _next_open(shift, start) != start:
        return None
    segments: list[tuple[int, int, bool]] = []
    for ot, windows, budget in (
        (False, shift.regular_windows, shift.regular_cap),
        (True, shift.ot_windows, min(ot_allowed, shift.maximum_ot_minutes)),
    ):
        for left, right in windows:
            if budget <= 0:
                break
            left = max(left, start)
            if left >= right:
                continue
            duty = min(minutes, right - left, budget)
            end = left + duty
            if segments and segments[-1][1:] == (left, ot):
                left = segments.pop()[0]
            segments.append((left, end, ot))
            minutes -= duty
            budget -= duty
            if not minutes:
                return end, tuple(segments)
    return None


def _contiguous_free(shift: Shift, t: int, minutes: int, include_ot: bool) -> int | None:
    """Earliest start at or after t with enough uninterrupted duty time."""
    if minutes <= 0:
        return None
    for left, right in shift.regular_windows:
        if minutes <= shift.regular_cap and max(t, left) + minutes <= right:
            return max(t, left)
    if include_ot and minutes <= shift.maximum_ot_minutes:
        for left, right in shift.ot_windows:
            if max(t, left) + minutes <= right:
                return max(t, left)
    return None


@dataclass(frozen=True, slots=True)
class CalendarDay:
    day: date
    status: str
    position: str | None
    load_id: int
    last_modified: date | None
    raw_status: str | None


@dataclass(frozen=True, slots=True)
class LineCalendar:
    line: int
    status: str
    load_id: int | None
    min_date: date | None
    max_date: date | None
    days: tuple[CalendarDay, ...]
    holes: tuple[date, ...]
    conflict_days: tuple[date, ...]
    reasons: tuple[str, ...]
    revision: str | None


def _date(value: object) -> date:
    """SQL DATE is a site-local label. Never pass it through an instant conversion."""
    return date.fromisoformat(canonical_value("date", value, False))


def _optional(kind: str, value: object):
    # Stage 05 retains the rejected input on the captured row with a row issue.
    try:
        return canonical_value(kind, value)
    except SourceValueError:
        return None


def _calendar(line, generations, selector, status_map):
    if not generations:
        return LineCalendar(line, "MISSING", None, None, None, (), (), (), ("CALENDAR_MISSING",), None)
    reasons = []
    if len(generations) > 1:
        if selector != "MAX_LOAD_ID":
            return LineCalendar(
                line, "CONFLICT", None, None, None, (), (), (), ("CALENDAR_GENERATION_CONFLICT",), None
            )
        reasons.append("GENERATION_SELECTED_BY_POLICY")

    load = max(generations)
    days = {}
    conflicts = set()
    for day, row in generations[load]:
        raw = _optional("nvarchar(15)", row.get("DAY_STATUS"))
        status = status_map.get(raw, "UNKNOWN")
        position = _optional("nvarchar(10)", row.get("POSITION"))
        modified = _optional("date", row.get("LAST_MODIFIED_DT"))
        modified = date.fromisoformat(modified) if modified else None
        prior = days.get(day)
        if prior is not None:
            # Disagreements stay unknown, even if a later duplicate repeats a known value.
            if prior.status != status:
                conflicts.add(day)
                status = "UNKNOWN"
            if prior.raw_status != raw:
                raw = None
            if prior.position != position:
                position = None
            if prior.last_modified is not None and (modified is None or prior.last_modified > modified):
                modified = prior.last_modified
        days[day] = CalendarDay(day, status, position, load, modified, raw)

    ordered = tuple(days[d] for d in sorted(days))
    holes = tuple(
        date.fromordinal(ordinal)
        for a, b in pairwise(ordered)
        for ordinal in range(a.day.toordinal() + 1, b.day.toordinal())
    )
    if conflicts:
        reasons.append("CALENDAR_DAY_CONFLICT")
    if holes:
        reasons.append("CALENDAR_HOLES")
    revision = content_sha256([(d.day, d.status, load) for d in ordered])[:16]
    return LineCalendar(
        line,
        "ADMITTED",
        load,
        ordered[0].day,
        ordered[-1].day,
        ordered,
        holes,
        tuple(sorted(conflicts)),
        tuple(reasons),
        revision,
    )


def admit_line_calendars(
    rows: Iterable[Mapping[str, object]], policy: Policy, lines: Iterable[int]
) -> dict[int, LineCalendar]:
    """Admit exactly one generation per census line, retaining gaps and unknown dates."""
    from focus.data.snapshot_builder import AdmissionError

    selector, working, nonworking = calendar_policy(policy)
    status_map = {value: "WORKING" for value in working}
    status_map.update(
        {value: "WEEKEND" if value == "WEEKEND" else "NONWORKING" for value in nonworking}
    )
    by_line = {line: defaultdict(list) for line in sorted(set(lines))}
    for ordinal, row in enumerate(rows):
        if row.get("IS_ACTIVE") is not True:
            continue
        try:
            line = canonical_value("int", row.get("LINE_NUMBER"), False)
            if line not in by_line:
                continue
            load = canonical_value("int", row.get("LOAD_ID"), False)
            day = _date(row.get("CALENDAR_DATE"))
        except SourceValueError:
            raise AdmissionError("SOURCE_VALUE_INVALID", ("cday_op_plan", ordinal)) from None
        by_line[line][load].append((day, row))
    return {line: _calendar(line, loads, selector, status_map) for line, loads in by_line.items()}


def horizon_dates(calendars: Mapping[int, LineCalendar]) -> tuple[date, date] | None:
    """Bounds of physical shifts across all admitted lines. Line eligibility remains local."""
    admitted = [cal for cal in calendars.values() if cal.status == "ADMITTED"]
    if not admitted:
        return None
    return min(c.min_date for c in admitted), max(c.max_date for c in admitted)


@cache
def _decision(code: str) -> RuleDecision:
    from focus.reasons import REASONS, RuleDecision

    rule = REASONS[code]
    return RuleDecision(code, rule.status, rule.description, ())


def _end(shift: Shift) -> int:
    # Shift validates the order of OT windows and that each starts at or after its wall end.
    return shift.ot_windows[-1][1] if shift.ot_windows else shift.end


@dataclass(frozen=True, slots=True)
class _ShiftIndex:
    shifts: tuple[Shift, ...]
    starts: tuple[int, ...]
    latest_ends: tuple[int, ...]


class CalendarService:
    """Bind the line and site evidence once. Each shift decision is a pair of indexed date lookups."""

    def __init__(self, calendars: Mapping[int, LineCalendar], shift_policy: ShiftPolicy, site: str):
        self.calendars = MappingProxyType(dict(calendars))
        self.shift_policy = shift_policy
        self.site = site
        self._status = {
            line: {row.day: row.status for row in cal.days if row.status != "UNKNOWN"}
            for line, cal in self.calendars.items()
            if cal.status == "ADMITTED"
        }
        self._indices: dict[int, _ShiftIndex] = {}

    def bounds(self, line: int) -> tuple[date, date] | None:
        cal = self.calendars.get(line)
        return (cal.min_date, cal.max_date) if cal and cal.status == "ADMITTED" else None

    def day_status(self, line: int, day: date) -> str | None:
        statuses = self._status.get(line)
        return statuses.get(day) if statuses is not None else None

    def eligible(self, line: int, shift: Shift) -> RuleDecision:
        if shift.site != self.site:
            return _decision("CALENDAR_MISSING")
        statuses = self._status.get(line)
        if statuses is None:
            cal = self.calendars.get(line)
            return _decision(
                "CALENDAR_CONFLICT" if cal and cal.status == "CONFLICT" else "CALENDAR_MISSING"
            )
        status = statuses.get(shift.start_date)
        if status is None:
            return _decision("CALENDAR_DATE_UNKNOWN")
        if status == "WORKING":
            return _decision("WORKDAY")
        if shift.number != 3:
            return _decision("NONWORKING_DAY")
        following = statuses.get(shift.start_date + _DAY) if shift.start_date < date.max else None
        if following is None:
            return _decision("S3_NEXT_DAY_UNKNOWN")
        return _decision("S3_EXCEPTION" if following == "WORKING" else "S3_NONWORKING")

    def _index(self, line: int) -> _ShiftIndex:

        if line not in self._indices:
            bounds = self.bounds(line)
            shifts = ()
            if bounds:
                shifts = tuple(
                    shift
                    for shift in shifts_between(*bounds, self.shift_policy, self.site)
                    if self.eligible(line, shift).status == "allowed"
                )
            self._indices[line] = _ShiftIndex(
                shifts, tuple(s.start for s in shifts), tuple(accumulate(map(_end, shifts), max))
            )
        return self._indices[line]

    def line_shifts(self, line: int, start_minute: int, end_minute: int | None = None) -> list[Shift]:
        """Return eligible physical shifts overlapping [start, end), including overnight carry-in."""
        if end_minute is not None and end_minute <= start_minute:
            return []
        index = self._index(line)
        first = bisect_right(index.latest_ends, start_minute)
        past = len(index.shifts) if end_minute is None else bisect_left(index.starts, end_minute)
        # Prefix maxima also support an OT window that extends past the next shift.
        return [s for s in index.shifts[first:past] if _end(s) > start_minute]

    def last_eligible_end(self, line: int, cutoff_minute: int) -> int | None:
        """Latest eligible end strictly after the cut, including physical OT availability."""
        ends = self._index(line).latest_ends
        return ends[-1] if ends and ends[-1] > cutoff_minute else None


def coverage_gaps(
    calendars: Mapping[int, LineCalendar],
    due_at: Mapping[int, datetime | None],
    open_lines: Iterable[int],
    cutoff_minute: int,
    shift_policy: ShiftPolicy,
    site: str,
) -> list[Gap]:
    """Report coverage only for admitted lines with open work. Never extend a horizon."""
    service = CalendarService(calendars, shift_policy, site)
    return indexed_coverage_gaps(service, due_at, open_lines, cutoff_minute)


def indexed_coverage_gaps(
    service: CalendarService,
    due_at: Mapping[int, datetime | None],
    open_lines: Iterable[int],
    cutoff_minute: int,
) -> list[Gap]:
    """Reuse the shift index used for projecting each line's last eligible end."""
    from focus.data.readiness import Gap

    gaps = []
    for line in sorted(set(open_lines)):
        if service.bounds(line) is None:
            continue
        last = service.last_eligible_end(line, cutoff_minute)
        due = due_at.get(line)
        if last is None:
            gaps.append(
                Gap(
                    "CALENDAR_NO_DAYS_LEFT",
                    "LINE",
                    "BLOCKS_ALL_PLANS",
                    f"No eligible shift ends after {from_minute(cutoff_minute).isoformat()}",
                    dataset="cday_op_plan",
                    line=line,
                )
            )
        elif due is not None and last <= to_minute(due):
            gaps.append(
                Gap(
                    "CALENDAR_ENDS_BEFORE_DUE",
                    "LINE",
                    "INFO",
                    f"Last eligible shift including overtime ends at {from_minute(last).isoformat()}, "
                    f"at or before the due instant {due.isoformat()}",
                    dataset="cday_op_plan",
                    line=line,
                )
            )
    return gaps
