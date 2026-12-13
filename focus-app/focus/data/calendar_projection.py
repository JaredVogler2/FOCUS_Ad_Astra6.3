"""S05 calendar and station projections from one admitted source cut."""

from datetime import timedelta
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.codec import canonical_bytes
from focus.data import projections
from focus.data.sql import SqlError
from focus.data.work_projection import aircraft_disposition_counts
from focus.ids import digest_id
from focus.timebase import from_minute

_MISMATCH = "PROJECTION_KEY_MISMATCH"


def _json(values):
    return canonical_bytes(values).decode()


def _shift_columns(shift, timezone):
    if len(shift.ot_windows) > 1:
        raise SqlError("PROJECTION_COLUMN_MISMATCH")
    start = from_minute(shift.start)
    local = start.astimezone(ZoneInfo(timezone)).replace(tzinfo=None)
    if local.date() != shift.start_date:
        raise SqlError(_MISMATCH)
    ot = shift.ot_windows[0] if shift.ot_windows else None
    return {
        "Site": shift.site,
        "ShiftDate": shift.start_date,
        "ShiftNumber": shift.number,
        "TimeZone": timezone,
        "StartLocal": local,
        "StartUtc": start,
        "EndUtc": from_minute(shift.end),
        "WallMinutes": shift.end - shift.start,
        "NominalRegularMinutes": shift.nominal_regular,
        "OpenRegularMinutes": shift.open_minutes,
        "RegularCapMinutes": shift.regular_cap,
        "NoStartCutoffCoord": shift.cutoff_coord,
        "NoStartCutoffUtc": from_minute(shift.cutoff_instant),
        "RegularWindowsJson": _json(
            [(from_minute(a), from_minute(b)) for a, b in shift.regular_windows]
        ),
        "ProtectedWindowsJson": _json(
            [(from_minute(a), from_minute(b), kind) for a, b, kind in shift.protected_windows]
        ),
        "OtWindowStartUtc": from_minute(ot[0]) if ot else None,
        "OtWindowEndUtc": from_minute(ot[1]) if ot else None,
        "OtMaxMinutes": shift.maximum_ot_minutes,
        "DstAdjusted": shift.dst_adjusted,
    }


def shift_row(snapshot, shift, policy):
    """Single-shift equivalent of the horizon projection, including its composite key."""
    return {
        "SnapshotId": snapshot.id,
        "ShiftId": shift.id,
        **_shift_columns(shift, site_timezone(policy)),
    }


def _shifts(snapshot):
    section = snapshot.sections["calendars"]
    for shift in section.shifts:
        if shift.site != snapshot.site:
            raise SqlError(_MISMATCH)
        yield (shift.id,), _shift_columns(shift, section.timezone)


def _calendar_days(snapshot):
    from focus.calendar import CalendarService

    facts = snapshot.sections["calendars"]
    service = CalendarService(facts.calendars, facts.shift_policy, snapshot.site)
    shifts = {(s.start_date, s.number): s for s in facts.shifts}
    if len(shifts) != len(facts.shifts):
        raise SqlError("DUPLICATE_PROJECTION_KEY")
    for line, calendar in sorted(facts.calendars.items()):
        if calendar.status != "ADMITTED":
            continue
        days = {entry.day: entry for entry in calendar.days}
        holes = frozenset(calendar.holes)
        span = (calendar.max_date - calendar.min_date).days + 1
        if len(days) != len(calendar.days) or len(days) + len(holes) != span:
            raise SqlError(_MISMATCH)
        for index in range(span):
            day = calendar.min_date + timedelta(days=index)
            entry = days.get(day)
            if (entry is None) != (day in holes) or (entry and entry.load_id != calendar.load_id):
                raise SqlError(_MISMATCH)
            if not all((day, n) in shifts for n in (1, 2, 3)):
                raise SqlError(_MISMATCH)
            yield (
                (line, day),
                {
                    "DayStatus": entry.status if entry else "HOLE",
                    "RawDayStatus": entry.raw_status if entry else None,
                    "Position": entry.position if entry else None,
                    "LoadId": calendar.load_id,
                    "S12Decision": service.eligible(line, shifts[day, 1]).code,
                    "S3Decision": service.eligible(line, shifts[day, 3]).code,
                    "LastModifiedDate": entry.last_modified if entry else None,
                },
            )


def _stations(snapshot):
    stations = snapshot.sections["cs_facts"]
    timezone = snapshot.sections["calendars"].timezone
    dataset = digest_id("DS", (snapshot.source_run_id, "cs_windows"))
    lines = set(snapshot.census.lines)
    keys = set()
    for key, fact in sorted(stations.cs_facts.items()):
        if (
            key != (fact.line, fact.station_text)
            or fact.line not in lines
            or fact.source_dataset_id != dataset
            or fact.is_due_station != (fact.station_text == "744")
            or any(i < 0 or i >= len(stations.raw_cs_rows) for i in fact.source_row_ordinals)
        ):
            raise SqlError(_MISMATCH)
        # The installed PK uses a CI varchar column and ignores trailing spaces.
        # Keep both original texts in the immutable input, never merge these rows.
        sql_key = (fact.line, fact.station_text.rstrip(" ").lower())
        if sql_key in keys:
            raise SqlError("PROJECTION_STATION_KEY_COLLISION")
        keys.add(sql_key)
        if fact.date_mode not in ("RESOLVED", "OFFSET_FROM_REFERENCE"):
            # S05 cannot encode a third mode. Never mislabel an unsupported policy.
            raise SqlError("CS_CONVERSION_POLICY_MISSING")
        yield (
            key,
            {
                "ControlStation": fact.station,
                "IsDueStation": fact.is_due_station,
                "Mbu": fact.mbu,
                "LoadId": fact.load_id,
                "ActiveLoadIdsJson": _json(fact.active_load_ids),
                "LoadRefPos": fact.load_ref_pos,
                "LoadOffset": fact.load_offset,
                "CsOpLoadDate": fact.cs_op_load,
                "UnloadRefPos": fact.unload_ref_pos,
                "UnloadOffset": fact.unload_offset,
                "CsOpUnloadDate": fact.cs_op_unload,
                "DateMode": fact.date_mode,
                "DateSemanticsStatus": fact.date_semantics,
                "SourceTimezone": None if fact.reason == "CS_SOURCE_TIMEZONE_MISSING" else timezone,
                "FactStatus": fact.status,
                "ReasonCode": fact.reason,
                "EarliestUtc": fact.earliest_at,
                "GateDate": fact.gate_date,
                "HardLatestUtc": fact.hard_latest_at,
                "DueProxyDate": fact.due_proxy,
                "DueUtc": fact.due_at,
                "SourceDatasetId": fact.source_dataset_id,
                "SourceRowOrdinalsJson": _json(fact.source_row_ordinals),
            },
        )


def calendar_aircraft_columns(snapshot):
    """P10-01. A station start gap does not erase an independently resolved unload."""
    calendars = snapshot.sections["calendars"]
    stations = snapshot.sections["cs_facts"]
    lines = set(snapshot.census.lines)
    if (
        calendars.calendars.keys() != lines
        or stations.due.keys() != lines
        or calendars.coverage.keys() != lines
        or calendars.last_eligible.keys() != lines
        or calendars.timezone != calendars.shift_policy.timezone
    ):
        raise SqlError(_MISMATCH)
    result = {}
    for line in snapshot.census.lines:
        cal = calendars.calendars[line]
        station = stations.cs_facts.get((line, "744"))
        due, reason = stations.due[line]
        if (
            cal.line != line
            or (due is None) != (reason is not None)
            or due != (station.due_at if station else None)
        ):
            raise SqlError(_MISMATCH)
        end = calendars.last_eligible[line]
        result[snapshot.id, line] = {
            "CalendarStatus": cal.status,
            "CalendarLoadId": cal.load_id,
            "CalendarMinDate": cal.min_date,
            "CalendarMaxDate": cal.max_date,
            "CalendarHoles": len(cal.holes),
            "CalendarConflictDays": len(cal.conflict_days),
            "CalendarRevision": cal.revision if cal.status == "ADMITTED" else None,
            "Cs744LoadDate": station.cs_op_load if station else None,
            "Cs744UnloadDate": station.cs_op_unload if station else None,
            "DueProxyDate": station.due_proxy if station else None,
            "DueUtc": due,
            "DueState": "KNOWN" if due is not None else "UNKNOWN",
            "DueUnknownReason": reason,
            "CoverageGap": calendars.coverage[line],
            "LastEligibleShiftEndUtc": from_minute(end) if end is not None else None,
        }
    return result


calendar_aircraft_columns.columns = (
    "CalendarStatus",
    "CalendarLoadId",
    "CalendarMinDate",
    "CalendarMaxDate",
    "CalendarHoles",
    "CalendarConflictDays",
    "CalendarRevision",
    "Cs744LoadDate",
    "Cs744UnloadDate",
    "DueProxyDate",
    "DueUtc",
    "DueState",
    "DueUnknownReason",
    "CoverageGap",
    "LastEligibleShiftEndUtc",
)
calendar_aircraft_columns.requires = ("calendars", "cs_facts")


def register_calendar_projections() -> None:
    for table, records in (
        ("focus.SnapshotCalendarDay", _calendar_days),
        ("focus.SnapshotShift", _shifts),
        ("focus.SnapshotControlStationFact", _stations),
    ):
        projections.register_complete_projection(table, records, calendar_aircraft_columns.requires)
    table = "focus.SnapshotAircraft"
    writer = projections._writers()[table]
    for provider in (aircraft_disposition_counts, calendar_aircraft_columns):
        if provider not in writer.column_providers:
            projections.register_columns(table, provider)
