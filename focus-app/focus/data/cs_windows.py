"""Same-run control-station windows and site-local delivery deadlines."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from focus.calendar import LineCalendar, site_timezone
from focus.data.scope import Census
from focus.data.snapshot_builder import AdmissionError
from focus.data.source_values import SourceValueError, canonical_value
from focus.policy import Policy
from focus.timebase import next_local_midnight, start_of_local_day

type Pair = tuple[int, str]
type Row = Mapping[str, object]


@dataclass(frozen=True, slots=True)
class CSFact:
    line: int
    station_text: str
    station: int | None
    is_due_station: bool
    status: str
    reason: str | None
    load_id: int | None
    active_load_ids: tuple[int, ...]
    mbu: str | None
    load_ref_pos: str | None
    load_offset: int | None
    cs_op_load: date | None
    unload_ref_pos: str | None
    unload_offset: int | None
    cs_op_unload: date | None
    date_mode: str
    date_semantics: str
    earliest_at: datetime | None
    gate_date: date | None
    hard_latest_at: datetime | None
    due_proxy: date | None
    due_at: datetime | None
    source_dataset_id: str
    source_row_ordinals: tuple[int, ...]
    last_modified: date | None = None


def required_for_scheduling(policy: Policy) -> bool:
    return policy.bool("cs.required_for_scheduling")


def needed_pairs(census: Census) -> set[Pair]:
    """Keep the original station text, including any leading zeros or invalid values."""
    pairs = {(line, "744") for line in census.lines}
    pairs.update(
        (job.key.line, job.station or "")
        for ident, job in census.by_id.items()
        if ident not in census.verified_complete
    )
    return pairs


def _station(text: str) -> int | None:
    if not text.isascii() or not text.isdigit() or len(text) > 10:
        return None
    number = int(text)
    return number if number <= 2**31 - 1 else None


def _optional(kind: str, value: object):
    # Invalid non-key inputs stay in the raw capture and its SOURCE_ROW_INVALID
    # records. Never use them as typed dates, offsets or reference positions.
    try:
        return canonical_value(kind, value)
    except SourceValueError:
        return None


def _date(value: object) -> date | None:
    text = _optional("date", value)
    return date.fromisoformat(text) if text else None


def _zone(name: str | None) -> ZoneInfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return None


def _offset(day: date, days: int) -> date | None:
    try:
        return day + timedelta(days=days)
    except OverflowError:
        return None


class _Anchors:
    """Index the first day of each reference position, separately on each line."""

    def __init__(self, calendar: LineCalendar | None):
        self.first = {}
        self.status = {}
        if calendar and calendar.status == "ADMITTED":
            for entry in sorted(calendar.days, key=lambda item: item.day):
                self.status[entry.day] = entry.status
                if entry.position is not None:
                    self.first.setdefault(entry.position, entry.day)

    def resolve(self, position: str | None, offset: int | None, basis: str) -> date | None:
        day = self.first.get(position)
        if day is None or type(offset) is not int:
            return None
        if basis == "CALENDAR_DAY":
            return _offset(day, offset)
        # A workday count cannot cross an unknown date, hole or horizon boundary.
        step = 1 if offset > 0 else -1
        remaining = abs(offset)
        while remaining:
            day = _offset(day, step)
            status = self.status.get(day)
            if status == "WORKING":
                remaining -= 1
            elif status not in ("NONWORKING", "WEEKEND"):
                return None
        return day


def due_instant(fact: CSFact | None, policy: Policy) -> tuple[datetime | None, str | None]:
    """Return the exclusive end of the grace-adjusted local day or the first missing fact."""
    if fact is None or not fact.is_due_station:
        return None, "CS_WINDOW_GAP"
    if fact.status in ("CONFLICT", "POLICY_MISSING") or fact.reason in (
        "CS_WINDOW_GAP",
        "CS_STATION_UNPARSEABLE",
    ):
        return None, fact.reason
    if policy.str("due.instant") != "END_OF_LOCAL_DATE" or fact.station_text != policy.str(
        "due.proxy_station"
    ):
        return None, "DUE_POLICY_UNSUPPORTED"
    if fact.due_proxy is None:
        return (
            None,
            "CS_ANCHOR_UNRESOLVED"
            if fact.date_mode == "OFFSET_FROM_REFERENCE"
            else "CS_UNLOAD_MISSING",
        )
    zone = _zone(site_timezone(policy))
    if zone is None:
        return None, "CS_SOURCE_TIMEZONE_MISSING"
    try:
        return next_local_midnight(fact.due_proxy, zone), None
    except OverflowError:
        return None, "DUE_POLICY_UNSUPPORTED"


_SIGNATURE = (
    "CS_OP_LOAD",
    "CS_OP_UNLOAD",
    "LOAD_OFFSET",
    "UNLOAD_OFFSET",
    "LOAD_REF_POS",
    "UNLOAD_REF_POS",
    "MBU",
)


def _active_rows(rows, receipt_active_loads):
    index = defaultdict(list)
    for ordinal, row in enumerate(rows):
        if row.get("IS_ACTIVE") is not True:
            continue
        try:
            line = canonical_value("int", row.get("LINE_NUMBER"), False)
            station = canonical_value("int", row.get("CONTROL_STATION"), False)
            load = canonical_value("int", row.get("LOAD_ID"), False)
        except SourceValueError:
            raise AdmissionError("SOURCE_VALUE_INVALID", ("cs_windows", ordinal)) from None
        if receipt_active_loads:
            expected = receipt_active_loads.get(str(line))
            if type(expected) is not int or expected != load:
                raise AdmissionError("CS_GENERATION_MISMATCH", ("cs_windows", line))
        index[line, station].append((ordinal, row))
    return index


def _conversion_problem(policy, mode, basis, zone):
    if (
        mode not in ("RESOLVED", "OFFSET_FROM_REFERENCE")
        or policy.str("cs.date_instant") != "LOCAL_MIDNIGHT"
        or policy.str("cs.generation_selector") != "SINGLE_ACTIVE_LOAD"
        or (mode == "OFFSET_FROM_REFERENCE" and basis not in ("WORKDAY", "CALENDAR_DAY"))
    ):
        return "CS_CONVERSION_POLICY_MISSING"
    if zone is None:
        return "CS_SOURCE_TIMEZONE_MISSING"
    return None


def build_cs_facts(
    rows: Iterable[Row],
    needed: set[Pair],
    receipt_active_loads: Mapping[str, int] | None,
    policy: Policy,
    site_tz: str | None,
    calendars: Mapping[int, LineCalendar],
    source_dataset_id: str,
) -> dict[Pair, CSFact]:
    """Resolve each requested pair independently, retaining every contributing ordinal."""
    index = _active_rows(rows, receipt_active_loads)
    mode = policy.raw("cs.date_mode")
    basis = policy.raw("cs.offset_day_basis").value
    zone = _zone(site_tz) if site_tz == site_timezone(policy) else None
    problem = _conversion_problem(policy, mode.value, basis, zone)
    semantics = "UNCONFIRMED" if mode.authority == "open_decision" else "CONFIRMED"
    due_station = policy.str("due.proxy_station")
    grace = policy.int("due.grace_days")
    hard_latest = policy.str("cs.hard_latest") != "NONE"
    anchors = {}
    result = {}
    for key in sorted(needed):
        line, text = key
        station = _station(text)
        active = index.get((line, station), ()) if station is not None else ()
        loads = tuple(sorted({row["LOAD_ID"] for _, row in active}))
        fact = CSFact(
            line=line,
            station_text=text,
            station=station,
            is_due_station=text == due_station,
            status="GAP",
            reason=None,
            load_id=None,
            active_load_ids=loads,
            mbu=None,
            load_ref_pos=None,
            load_offset=None,
            cs_op_load=None,
            unload_ref_pos=None,
            unload_offset=None,
            cs_op_unload=None,
            date_mode=mode.value,
            date_semantics=semantics,
            earliest_at=None,
            gate_date=None,
            hard_latest_at=None,
            due_proxy=None,
            due_at=None,
            source_dataset_id=source_dataset_id,
            source_row_ordinals=tuple(ordinal for ordinal, _ in active),
        )
        if problem:
            result[key] = replace(fact, status="POLICY_MISSING", reason=problem)
            continue
        if not active:
            reason = "CS_STATION_UNPARSEABLE" if station is None else "CS_WINDOW_GAP"
            result[key] = replace(fact, reason=reason)
            continue
        if len(loads) > 1:
            result[key] = replace(fact, status="CONFLICT", reason="CS_LOAD_CONFLICT")
            continue
        row = active[0][1]
        if any(other.get(name) != row.get(name) for _, other in active[1:] for name in _SIGNATURE):
            result[key] = replace(fact, status="CONFLICT", reason="CS_ROW_CONFLICT")
            continue

        modified = (_date(r.get("LAST_MODIFIED_DT")) for _, r in active)
        fact = replace(
            fact,
            load_id=loads[0],
            mbu=_optional("nvarchar(15)", row.get("MBU")),
            load_ref_pos=_optional("nvarchar(5)", row.get("LOAD_REF_POS")),
            load_offset=_optional("int", row.get("LOAD_OFFSET")),
            cs_op_load=_date(row.get("CS_OP_LOAD")),
            unload_ref_pos=_optional("nvarchar(5)", row.get("UNLOAD_REF_POS")),
            unload_offset=_optional("int", row.get("UNLOAD_OFFSET")),
            cs_op_unload=_date(row.get("CS_OP_UNLOAD")),
            last_modified=max((d for d in modified if d), default=None),
        )
        if mode.value == "RESOLVED":
            first, gate = fact.cs_op_load, fact.cs_op_unload
            absent = "CS_EARLIEST_MISSING"
        else:
            if line not in anchors:
                anchors[line] = _Anchors(calendars.get(line))
            first = anchors[line].resolve(fact.load_ref_pos, fact.load_offset, basis)
            gate = anchors[line].resolve(fact.unload_ref_pos, fact.unload_offset, basis)
            absent = "CS_ANCHOR_UNRESOLVED"

        # A missing earliest blocks work at this station only. The gate and due
        # can still be known, even for the station whose unload sets the due.
        fact = replace(
            fact,
            status="ADMITTED" if first else "GAP",
            reason=None if first else absent,
            earliest_at=start_of_local_day(first, zone) if first else None,
            gate_date=gate,
            hard_latest_at=next_local_midnight(gate, zone) if gate and hard_latest else None,
            due_proxy=_offset(gate, grace) if gate and fact.is_due_station else None,
        )
        if fact.is_due_station:
            fact = replace(fact, due_at=due_instant(fact, policy)[0])
        result[key] = fact
    return result
