"""S06 workforce projections from the admitted sections of one snapshot.

The final pool pass can conflict a person across *all* shifts. Defer the
person row and every foreign-key dependent table until that pass has run.
The org chart and diagnostic notes need no person foreign key.
"""

from collections.abc import Mapping
from itertools import chain

from focus.data import projections
from focus.data.sql import SqlError
from focus.simulation.pools import is_synthetic_person
from focus.timebase import from_minute


def _people(snapshot):
    workforce = snapshot.sections["workforce"]
    pools = snapshot.sections["pools"]
    for person in chain(workforce.people.values(), pools.support.people):
        # The roster flag records evidence for the people universe. Only
        # SnapshotRosterSpan and the pool rows describe admitted membership.
        if person.synthetic != is_synthetic_person(person):
            raise SqlError("PROJECTION_KEY_MISMATCH")
        yield (
            (person.id,),
            {
                "Namespace": person.namespace,
                "BemsId": person.bems_id,
                "Origin": person.origin,
                "IsSynthetic": person.synthetic,
                "PurposeScope": person.purpose_scope,
                "InRoster": "ROSTER" in person.sources,
                "InAssignment": "ASSIGNMENT" in person.sources,
                "InInference": "INFERENCE" in person.sources,
                "InAttendance": "ATTENDANCE" in person.sources,
                "IsConflicted": bool(pools.conflicts.get(person.id)),
            },
        )


def _authority(snapshot):
    pools = snapshot.sections["pools"]
    # Labels are defined only for the real people universe, never virtual support.
    if pools.authority.keys() != snapshot.sections["workforce"].people.keys():
        raise SqlError("PROJECTION_KEY_MISMATCH")
    for person, label in pools.authority.items():
        if label.person != person or bool(pools.conflicts.get(person)) != (
            label.effective_basis == "CONFLICTED"
        ):
            raise SqlError("PROJECTION_KEY_MISMATCH")
        yield (
            (person,),
            {
                "InferredTeam": label.inferred_team,
                "InferenceBasis": label.inference_basis,
                "InferenceIsTie": label.is_tie,
                "InferenceIsStale": label.is_stale,
                "EffectiveTeam": label.effective_team,
                "EffectiveBasis": label.effective_basis,
                "ReviewReason": label.review_reason,
            },
        )


def _assignments(snapshot):
    for a in snapshot.sections["workforce"].assignments:
        yield (
            (a.person, a.seq),
            {
                "Team": a.team,
                "RoleCode": a.role,
                "Superintendent": a.superintendent,
                "EffectiveFromUtc": a.start,
                "EffectiveToUtc": a.end,
                "SourceTimezone": a.source_timezone,
                "RawEffectiveFromLocal": a.raw_from,
                "RawEffectiveToLocal": a.raw_to,
                "Basis": a.basis,
            },
        )


def _roster(snapshot):
    for span in snapshot.sections["workforce"].roster:
        yield (
            (span.person, span.seq),
            {
                "Team": span.team,
                "ShiftNumber": span.shift_number,
                "RoleCode": span.role,
                "Site": span.site,
                "EffectiveFromDate": span.from_date,
                "EffectiveToDate": span.to_date,
                "EvidenceRef": span.evidence,
            },
        )


def _attendance(snapshot):
    for mark in snapshot.sections["workforce"].attendance.values():
        yield (
            (mark.day, mark.shift_number, mark.person),
            {
                "Present": mark.present,
                "Hours": mark.hours,
                "SourceLabel": mark.source,
                "LoadedAtUtc": mark.loaded_at,
            },
        )


def _conflicts(snapshot):
    for person, entries in snapshot.sections["pools"].conflicts.items():
        for conflict in entries:
            if conflict.person != person:
                raise SqlError("PROJECTION_KEY_MISMATCH")
            yield (
                (person, conflict.seq),
                {
                    "Code": conflict.code,
                    "ShiftDate": conflict.shift_date,
                    "ShiftNumber": conflict.shift_number,
                    "Detail": conflict.detail,
                },
            )


def _org(snapshot):
    for entry in snapshot.sections["workforce"].org_chart:
        yield (
            (entry.team, entry.seq),
            {
                "FromUtc": entry.start,
                "ToUtc": entry.end,
                "Superintendent": entry.superintendent,
                "MembersNamingTop": entry.members_naming_top,
                "MembersTotal": entry.members_total,
                "Status": entry.status,
                "Detail": entry.detail,
            },
        )


def _calendar_shifts(snapshot):
    """The S06 pool and member rows must describe the exact S05 shift."""
    calendar = snapshot.sections.get("calendars")
    if isinstance(calendar, Mapping):
        shifts = calendar.get("shifts")
    elif calendar is not None:
        shifts = calendar.shifts
    else:
        shifts = snapshot.sections.get("shifts")
    if shifts is None:
        # Historical projections supplied shift parents separately.
        return None
    by_id = {shift.id: shift for shift in shifts}
    if len(by_id) != len(shifts):
        raise SqlError("DUPLICATE_PROJECTION_KEY")
    return by_id


def _pools(snapshot):
    result = snapshot.sections["pools"]
    shifts = projections.shared(snapshot, _calendar_shifts)
    registered = projections.provider_registered("focus.SnapshotQualification", snapshot)
    for pool in result.book.pools():
        if pool.key.source_run_id != snapshot.source_run_id:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        if shifts is not None:
            shift = shifts.get(pool.shift_id)
            if (
                shift is None
                or pool.key.site != shift.site
                or pool.key.shift_date != shift.start_date
                or pool.key.shift_number != shift.number
                or result.shift_starts.get(pool.shift_id) != shift.start
            ):
                raise SqlError("PROJECTION_KEY_MISMATCH")
        projected = (
            registered and from_minute(result.shift_starts[pool.shift_id]) < result.eligibility_end
        )
        yield (
            (pool.id,),
            {
                "Site": pool.key.site,
                "Team": pool.team,
                "ShiftId": pool.shift_id,
                "ShiftDate": pool.key.shift_date,
                "ShiftNumber": pool.key.shift_number,
                "IsProductionDay": pool.is_production_day,
                "NExecutable": pool.cap_denominator_n["EXECUTABLE"],
                "NForecast": pool.cap_denominator_n["FORECAST"],
                "ActivationNumerator": result.activation_numerator,
                "ActivationDenominator": result.activation_denominator,
                "CapExecutable": pool.activation_cap["EXECUTABLE"],
                "CapForecast": pool.activation_cap["FORECAST"],
                "UnknownAvailabilityCount": pool.unknown_availability,
                "ExcludedCount": len(pool.excluded),
                "Basis": pool.basis,
                "IsSynthetic": pool.synthetic,
                "EligibilityProjected": projected,
            },
        )


def _check_member_shift(member, shift):
    if member.regular_cap != shift.regular_cap or member.regular_windows != shift.regular_windows:
        raise SqlError("PROJECTION_KEY_MISMATCH")
    if member.ot_cap:
        if not shift.ot_windows:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        start, end = shift.ot_windows[0]
        if not 0 < member.ot_cap <= end - start or member.ot_window != (start, start + member.ot_cap):
            raise SqlError("PROJECTION_KEY_MISMATCH")
    elif member.ot_window is not None:
        raise SqlError("PROJECTION_KEY_MISMATCH")


def _members(snapshot):
    result = snapshot.sections["pools"]
    book = result.book
    shifts = projections.shared(snapshot, _calendar_shifts)
    virtual = {p.id for p in result.support.people}
    for pool in book.pools():
        shift = shifts[pool.shift_id] if shifts is not None else None
        for person in pool.members:
            member = book.member(pool.id, person)
            if (
                member is None
                or member.shift_id != pool.shift_id
                or member.pool_id != pool.id
                or member.person != person
                or result.conflicts.get(person)
            ):
                raise SqlError("PROJECTION_KEY_MISMATCH")
            # SQL can constrain the membership basis on one row, but it cannot
            # infer that an ASSIGNED claim references a virtual person in another.
            if person in virtual and (
                member.how != "SYNTHETIC"
                or member.basis != "SYNTHETIC"
                or member.executable
                or member.admitted_presence
                or member.ot_cap
                or member.ot_window is not None
            ):
                raise SqlError("INVALID_VIRTUAL_SUPPORT")
            if shift is not None:
                _check_member_shift(member, shift)
            start, end = (
                (None, None) if member.ot_window is None else map(from_minute, member.ot_window)
            )
            yield (
                (pool.id, person),
                {
                    "ShiftDate": pool.key.shift_date,
                    "ShiftNumber": pool.key.shift_number,
                    "AvailabilityId": member.availability_id,
                    "MembershipHow": member.how,
                    "AvailabilityBasis": member.basis,
                    "AdmittedPresence": member.admitted_presence,
                    "IsExecutable": member.executable,
                    "IsForecast": member.forecast,
                    "RegularCapMinutes": member.regular_cap,
                    "OtCapMinutes": member.ot_cap,
                    "OtStartUtc": start,
                    "OtEndUtc": end,
                },
            )


def _exclusions(snapshot):
    for pool in snapshot.sections["pools"].book.pools():
        for person, reason, evidence in pool.excluded:
            yield (pool.id, person), {"Reason": reason, "EvidenceRef": evidence}


def _notes(snapshot):
    notes = [
        note
        for name in ("workforce", "pools", "qualifications")
        if name in snapshot.sections
        for note in snapshot.sections[name].notes
    ]

    def order(note):
        # Match the exact SQL identity bytes. Detail and count break equal-key ties.
        return (
            note.dataset.encode("ascii"),
            note.code.encode("ascii"),
            note.entity_key is not None,
            (note.entity_key or "").encode("utf-16-le"),
            note.detail.encode("utf-16-le"),
            getattr(note, "occurrences", 1),
        )

    for seq, note in enumerate(sorted(notes, key=order), 1):
        yield (
            (seq,),
            {
                "DatasetName": note.dataset,
                "Code": note.code,
                "EntityKey": note.entity_key,
                "Occurrences": getattr(note, "occurrences", 1),
                "Detail": note.detail,
            },
        )


_TABLES = {
    "Person": _people,
    "TeamAuthority": _authority,
    "PersonAssignment": _assignments,
    "RosterSpan": _roster,
    "AttendanceMark": _attendance,
    "WorkforceConflict": _conflicts,
    "OrgChartEntry": _org,
    "Pool": _pools,
    "PoolMember": _members,
    "PoolExclusion": _exclusions,
    "WorkforceNote": _notes,
}


def register_workforce_projections() -> None:
    """Register S06 workforce tables in the current projection registry."""
    for name, records in _TABLES.items():
        table = "focus.Snapshot" + name
        requires = ("workforce",) if records in (_org, _notes) else ("workforce", "pools")
        projections.register_complete_projection(table, records, requires)
