"""Admit immutable workforce facts from this run, before shift geometry is available."""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from operator import attrgetter
from types import MappingProxyType

from focus.codec import content_sha256
from focus.data.freshness import source_zone
from focus.data.org import OrgChartEntry, build_org_chart
from focus.data.readiness import Gap
from focus.data.snapshot_builder import AdmissionContext, StepResult
from focus.data.source_sql import revision_sort_key
from focus.data.sourcetime import SourceTimeError, TimezonePolicy, parse_datetime
from focus.data.team_inference import InferenceRow
from focus.ids import PersonKey, digest_id
from focus.policy import Policy, PolicyError
from focus.timebase import as_utc


@dataclass(frozen=True, slots=True)
class Person:
    id: str
    key: PersonKey
    bems_id: str = field(repr=False)
    namespace: str
    origin: str
    synthetic: bool
    purpose_scope: str
    sources: frozenset[str]


@dataclass(frozen=True, slots=True)
class EffectiveAssignment:
    person: str
    seq: int
    team: str
    role: str
    superintendent: str | None = field(repr=False)
    start: datetime
    end: datetime | None
    source_timezone: str
    raw_from: datetime
    raw_to: datetime | None
    basis: str


@dataclass(frozen=True, slots=True)
class RosterSpan:
    person: str
    seq: int
    team: str
    shift_number: int
    role: str | None
    site: str | None
    from_date: date
    to_date: date | None
    evidence: str | None


@dataclass(frozen=True, slots=True)
class AttendanceMark:
    person: str
    day: date
    shift_number: int
    present: bool
    hours: Decimal | None
    source: str
    loaded_at: datetime


@dataclass(frozen=True, slots=True)
class LeaveMark:
    person: str
    day: date
    shift_number: int
    evidence: str | None


@dataclass(frozen=True, slots=True)
class LockedDuty:
    id: str
    person: str
    start: datetime
    end: datetime
    kind: str
    line: int | None
    evidence: str | None


@dataclass(frozen=True, slots=True)
class OtAuthorization:
    team: str
    shift_number: int
    from_date: date
    to_date: date
    minutes: int
    authority: str | None
    evidence: str | None


@dataclass(frozen=True, slots=True)
class WorkforceConflict:
    person: str
    seq: int
    code: str
    shift_date: date | None
    shift_number: int | None
    detail: str


@dataclass(frozen=True, slots=True)
class TeamAuthority:
    person: str
    inferred_team: str | None
    inference_basis: str | None
    is_tie: bool
    is_stale: bool
    effective_team: str | None
    effective_basis: str
    review_reason: str | None


@dataclass(frozen=True, slots=True)
class Note:
    dataset: str
    code: str
    entity_key: str = field(repr=False)
    detail: str = ""
    occurrences: int = 1


@dataclass(frozen=True, slots=True)
class WorkforceFacts:
    people: Mapping[str, Person]
    by_native: Mapping[tuple[str, str], str] = field(repr=False)
    assignments: tuple[EffectiveAssignment, ...]
    roster: tuple[RosterSpan, ...]
    attendance: Mapping[tuple[date, int, str], AttendanceMark]
    attendance_days: frozenset[date]
    leave: frozenset[tuple[str, date, int]]
    locked_duty: tuple[LockedDuty, ...]
    ot: tuple[OtAuthorization, ...]
    base_conflicts: Mapping[str, tuple[WorkforceConflict, ...]]
    inference: Mapping[str, InferenceRow] = field(repr=False)
    org_chart: tuple[OrgChartEntry, ...] = field(repr=False)
    production_day: date
    notes: tuple[Note, ...]
    leave_marks: tuple[LeaveMark, ...] = ()

    def __post_init__(self):
        # Preserve the binary-search contract after wire decoding or hand-built scenarios.
        order = attrgetter("person", "start", "team", "role")
        if any(order(a) > order(b) for a, b in zip(self.assignments, self.assignments[1:])):
            object.__setattr__(self, "assignments", tuple(sorted(self.assignments, key=order)))


def inspector_team(policy: Policy) -> str:
    return policy.str("qa.inspector_team")


def availability_bases(policy: Policy) -> tuple[frozenset[str], frozenset[str]]:
    return (
        frozenset(policy.seq("workforce.executable_availability_bases")),
        frozenset(policy.seq("workforce.forecast_availability_bases")),
    )


def inference_stale_after_days(policy: Policy) -> int:
    return policy.int("workforce.inference_stale_after_days")


def requires_attendance(policy: Policy) -> bool:
    """Historical cuts required same-day coverage. Revision 2 uses the assigned roster."""
    mode = policy.str("workforce.assignment_attendance_feeds")
    if mode == "ASSIGNED_ROSTER_OPTIONAL_ATTENDANCE":
        return False
    if mode == "PERSON_TEAM_MAP_AND_ATTENDANCE_SHIFT":
        return True
    raise PolicyError("POLICY_VALUE_FORBIDDEN", "workforce.assignment_attendance_feeds")


def _check_sources(policy: Policy):
    if not policy.bool("workforce.assignment_overrides_inference"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "workforce.assignment_overrides_inference")
    requires_attendance(policy)
    if policy.str("shift.ot_authorization_source") != "OT_AUTHORIZATIONS_FEED":
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "shift.ot_authorization_source")


def active_assignment(
    facts: WorkforceFacts, person: str, instant: datetime
) -> EffectiveAssignment | None:
    """Search a person's ordered spans without scanning unrelated people or resolving conflicts."""
    instant = as_utc(instant)
    assignments = facts.assignments
    pos = bisect_left(assignments, person, key=attrgetter("person"))
    active = None
    while pos < len(assignments):
        item = assignments[pos]
        if item.person != person or item.start > instant:
            break
        if item.end is None or instant < item.end:
            if active and (item.team, item.role) != (active.team, active.role):
                return None
            active = item
        pos += 1
    return active


def _rows(ctx, name):
    """Preserve capture order. Invalid fields cannot be interpreted as positive evidence."""
    capture = ctx.captures.get(name)
    if capture is None or capture.status != "ROWS":
        return
    failed = {issue["ordinal"] for issue in capture.errors}
    for ordinal, row in enumerate(capture.rows):
        if ordinal not in failed:
            yield row


def _date(value):
    return value if type(value) is date else date.fromisoformat(value)


def _clock(ctx, name):
    capture = ctx.captures.get(name)
    if not capture:
        return ctx.tz
    zone = source_zone(capture, ctx.tz)
    policy = TimezonePolicy.from_settings(None, ctx.tz.site_zone.key, zone)
    return replace(policy, counter=ctx.tz.counter)


def _shift(number):
    return type(number) is int and 1 <= number <= 3


def _numeric_mismatch_notes(ctx, natives, inference, notes):
    # HR is not captured separately. A mapped department or a fallback basis
    # in this run's result is evidence of a numeric HR key.
    padded = [
        (key, key.lstrip("0") or "0")
        for key in sorted(natives)
        if len(key) > 1 and key.startswith("0") and key.isascii() and key.isdigit()
    ]
    if not padded:
        return
    for dataset in ("team_inference", "mech_team_inferred", "cert_eligibility_matrix"):
        if dataset == "team_inference":
            numeric = {
                row.person_key
                for row in inference.values()
                if row.acctg_dept_cd is not None or row.basis == "DEPT_FALLBACK"
            }
        else:
            numeric = {
                str(row["BEMS_ID"]) for row in _rows(ctx, dataset) if type(row["BEMS_ID"]) is int
            }
        for key, unpadded in padded:
            if unpadded in numeric:
                notes.append(Note(dataset, "PERSON_KEY_NUMERIC_MISMATCH", key))


def _attendance(ctx):
    name = "attendance_shift"
    tz = _clock(ctx, name)
    for row in _rows(ctx, name):
        try:
            stamp = tz.instant(name, "LOAD_TIMESTAMP", row["LOAD_TIMESTAMP"])
        except SourceTimeError:
            continue
        if (
            stamp <= ctx.cutoff
            and type(row["PRESENT"]) is bool
            and _shift(row["SHIFT_NUMBER"])
            and str(row["BEMS_ID"]).strip()
        ):
            yield row, stamp


def _assignments(ctx, ids, notes, gaps):
    name = "person_team_map"
    tz = _clock(ctx, name)
    zone = tz.zone_for(name)
    distinct = {}
    in_scope = False
    for row in _rows(ctx, name):
        if row["IN_SCOPE"] is not True:
            continue
        in_scope = True
        native = str(row["BEMS_ID"])
        if native not in ids:
            continue
        team = row["TEAM"]
        if team is None or not team.strip():
            notes.append(Note(name, "TEAM_UNKNOWN", native))
            continue
        if zone is None:
            continue
        try:
            raw_from = parse_datetime(row["EFFECTIVE_FROM"])
            raw_to = (
                parse_datetime(row["EFFECTIVE_TO"]) if row.get("EFFECTIVE_TO") is not None else None
            )
            start = tz.instant(name, "EFFECTIVE_FROM", raw_from)
            end = tz.instant(name, "EFFECTIVE_TO", raw_to) if raw_to is not None else None
        except SourceTimeError:
            continue
        if end is not None and end <= start:
            gaps.append(
                Gap(
                    "SOURCE_ROW_INVALID",
                    "DATASET",
                    "INFO",
                    "Invalid effective assignment range",
                    dataset=name,
                )
            )
            continue
        person = ids[native]
        role = row["ROLE"]
        key = (person, start, end, team, role)
        if key not in distinct:
            distinct[key] = EffectiveAssignment(
                person,
                0,
                team,
                role,
                row.get("SUPERINTENDENT"),
                start,
                end,
                zone.key,
                raw_from,
                raw_to,
                row["BASIS"],
            )
    if not in_scope:
        gaps.append(
            Gap("ASSIGNMENT_FEED_EMPTY", "RUN", "BLOCKS_EXECUTABLE", "No in-scope assignment rows")
        )
    elif zone is None and not any(
        g.code == "SOURCE_TIMEZONE_POLICY_MISSING" and g.dataset == name for g in ctx.gaps
    ):
        gaps.append(
            Gap(
                "SOURCE_TIMEZONE_POLICY_MISSING",
                "DATASET",
                "BLOCKS_EXECUTABLE",
                "Effective assignment requires a source timezone",
                dataset=name,
            )
        )
    return sorted(distinct.values(), key=attrgetter("person", "start", "team", "role"))


def _roster(ctx, ids, notes, gaps):
    name = "shift_roster"
    distinct = {}
    for row in _rows(ctx, name):
        native = str(row["PERSON_KEY"])
        if native not in ids:
            continue
        person = ids[native]
        team = row["TEAM"]
        site = row.get("SITE")
        number = row["SHIFT_NUMBER"]
        if not _shift(number):
            gaps.append(
                Gap(
                    "ROSTER_SHIFT_UNDEFINED",
                    "PERSON",
                    "BLOCKS_EXECUTABLE",
                    "Undefined roster shift",
                    dataset=name,
                    entity_key=person,
                )
            )
            continue
        if team is None or not team.strip():
            notes.append(Note(name, "ROSTER_TEAM_MISSING", native))
            continue
        if site is not None and site != ctx.scope.site:
            notes.append(Note(name, "ROSTER_SITE_MISMATCH", native))
            continue
        start = _date(row["EFFECTIVE_FROM"])
        end = _date(row["EFFECTIVE_TO"]) if row.get("EFFECTIVE_TO") is not None else None
        if end is not None and end <= start:
            gaps.append(
                Gap("SOURCE_ROW_INVALID", "DATASET", "INFO", "Invalid roster date range", dataset=name)
            )
            continue
        role = row.get("ROLE")
        key = (person, start, end, team, number, role)
        if key not in distinct:
            distinct[key] = RosterSpan(
                person, 0, team, number, role, site, start, end, row.get("EVIDENCE_REF")
            )
    return sorted(distinct.values(), key=attrgetter("person", "from_date", "team", "shift_number"))


def _number_and_compare(spans, conflicts, *, assignment):
    """Spans are person/start ordered. Compare only spans whose end has not passed."""
    person = None
    for span in spans:
        if span.person != person:
            person = span.person
            seq = 0
            active = []
        seq += 1
        if assignment:
            start, end = span.start, span.end
            identity = span.team, span.role
            label = f"{span.team}/{span.role}"
            code = "ASSIGNMENT_CONFLICT"
        else:
            start, end = span.from_date, span.to_date
            identity = span.team, span.shift_number
            label = f"{span.team} S{span.shift_number}"
            code = "ROSTER_CONFLICT"
        active = [spec for spec in active if spec[0] is None or spec[0] > start]
        for _, previous, detail in active:
            if previous != identity:
                problems = conflicts[person]
                problems.append(
                    WorkforceConflict(
                        person, len(problems) + 1, code, None, None, f"overlapping {detail} and {label}"
                    )
                )
        active.append((end, identity, label))
        yield replace(span, seq=seq)


def _exceptions(ctx, ids, notes, duty):
    name = "availability_exceptions"
    latest = {}
    for row in _rows(ctx, name):
        if ctx.tz.instant(name, "OBSERVED_AT_UTC", row["OBSERVED_AT_UTC"]) > ctx.cutoff:
            continue
        key = row["EXCEPTION_KEY"]
        revision = revision_sort_key(row["SOURCE_REVISION"])
        if key not in latest or latest[key][0] < revision:
            latest[key] = revision, row
    for key, (_, row) in latest.items():
        if row["IS_VOIDED"] is not False:
            continue
        native = str(row["PERSON_KEY"])
        person = ids.get(native)
        if person is None:
            continue
        evidence = row.get("EVIDENCE_REF")
        if row["KIND"] == "LEAVE" and _shift(row["SHIFT_NUMBER"]):
            yield LeaveMark(person, _date(row["PRODUCTION_DAY"]), row["SHIFT_NUMBER"], evidence)
            continue
        try:
            zone = row.get("LOCAL_TIME_ZONE")
            if zone is None:
                zone = ctx.tz.site_zone.key
            tz = TimezonePolicy.from_settings(None, ctx.tz.site_zone.key, zone)
            tz = replace(tz, counter=ctx.tz.counter)
            start = tz.instant(name, "START_LOCAL", row.get("START_LOCAL"))
            end = tz.instant(name, "END_LOCAL", row.get("END_LOCAL"))
        except SourceTimeError:
            notes.append(Note(name, "AVAILABILITY_EXCEPTION_UNUSABLE", native))
            continue
        if end <= start or row["KIND"] == "LEAVE":
            notes.append(Note(name, "AVAILABILITY_EXCEPTION_UNUSABLE", native))
            continue
        duty.append(
            LockedDuty(content_sha256((name, key)), person, start, end, "OTHER", None, evidence)
        )


def _carry_in(ctx, ids, notes, gaps):
    name = "carry_in"
    capture = ctx.captures.get(name)
    if capture is not None and not capture.captured:
        gaps.append(
            Gap("CARRY_IN_UNAVAILABLE", "DATASET", "INFO", "No locked carry-in supplied", dataset=name)
        )
    for row in _rows(ctx, name):
        start = ctx.tz.instant(name, "START_UTC", row["START_UTC"])
        end = ctx.tz.instant(name, "END_UTC", row["END_UTC"])
        if end <= ctx.cutoff:
            continue
        if end <= start:
            gaps.append(
                Gap("SOURCE_ROW_INVALID", "DATASET", "INFO", "Invalid carry-in range", dataset=name)
            )
            continue
        native = str(row["PERSON_KEY"])
        if native not in ids:
            notes.append(Note(name, "CARRY_IN_PERSON_UNKNOWN", native))
            continue
        kind = row["KIND"]
        if kind not in {"WORK", "TRAVEL", "TOOL", "WAIT", "OTHER"}:
            notes.append(Note(name, "CARRY_IN_KIND_UNKNOWN", native))
            kind = "OTHER"
        yield LockedDuty(
            content_sha256((name, row["CARRY_IN_KEY"])),
            ids[native],
            start,
            end,
            kind,
            row.get("LINE_NUMBER"),
            row.get("EVIDENCE_REF"),
        )


def _overtime(ctx):
    for row in _rows(ctx, "ot_authorizations"):
        start, end = _date(row["DATE_FROM"]), _date(row["DATE_TO"])
        if not _shift(row["SHIFT_NUMBER"]) or end < start or row["MINUTES"] < 0:
            continue
        yield OtAuthorization(
            row["TEAM"],
            row["SHIFT_NUMBER"],
            start,
            end,
            row["MINUTES"],
            row.get("AUTHORITY"),
            row.get("EVIDENCE_REF"),
        )


def _inference(ctx):
    for row in _rows(ctx, "team_inference"):
        typed = InferenceRow.from_row(row)
        if typed.person_key.strip():
            yield typed


def _people(ctx, inference, attendance, notes):
    fixture = ctx.mode == "FIXTURE"
    namespace = "fixture-demo" if fixture else "BEMS"
    origin = "FIXTURE_DEMO" if fixture else "SOURCE"
    sources = defaultdict(set)
    for name, column, evidence in (
        ("shift_roster", "PERSON_KEY", "ROSTER"),
        ("person_team_map", "BEMS_ID", "ASSIGNMENT"),
    ):
        capture = ctx.captures.get(name)
        if capture is not None and capture.status == "ROWS":
            bad_keys = {e["ordinal"] for e in capture.errors if e["column"] == column}
            for ordinal, row in enumerate(capture.rows):
                native = row.get(column)
                if ordinal not in bad_keys and type(native) is str and native.strip():
                    sources[native].add(evidence)
    for native in inference:
        sources[native].add("INFERENCE")
    for row, _ in attendance:
        sources[str(row["BEMS_ID"])].add("ATTENDANCE")
    _numeric_mismatch_notes(ctx, sources, inference, notes)
    people, ids = {}, {}
    for native, sources_for_person in sorted(sources.items()):
        key = PersonKey(native, namespace)
        person = digest_id("PER", key)
        people[person] = Person(
            person, key, native, namespace, origin, False, "ANY", frozenset(sources_for_person)
        )
        ids[native] = person
    return people, ids


def _marks(visible, ids):
    marks = {}
    for row, stamp in visible:
        person = ids[str(row["BEMS_ID"])]
        day = _date(row["PRODUCTION_DAY"])
        number = row["SHIFT_NUMBER"]
        key = (day, number, person)
        hours = Decimal(row["HOURS"]) if row.get("HOURS") is not None else None
        mark = AttendanceMark(person, day, number, row["PRESENT"], hours, row["SOURCE"], stamp)
        if key not in marks or marks[key].present and not mark.present:
            marks[key] = mark
    return marks


class WorkforceStep:
    name = "workforce"
    order = 7
    requires: tuple[str, ...] = ()

    def apply(self, ctx: AdmissionContext) -> StepResult:
        _check_sources(ctx.policy)
        notes, gaps = [], []
        inference = {row.person_key: row for row in _inference(ctx)}
        visible = list(_attendance(ctx))
        people, ids = _people(ctx, inference, visible, notes)
        conflicts = defaultdict(list)
        assignments = tuple(
            _number_and_compare(_assignments(ctx, ids, notes, gaps), conflicts, assignment=True)
        )
        roster = tuple(_number_and_compare(_roster(ctx, ids, notes, gaps), conflicts, assignment=False))
        marks = _marks(visible, ids)
        duty = list(_carry_in(ctx, ids, notes, gaps))
        leave = tuple(_exceptions(ctx, ids, notes, duty))
        facts = WorkforceFacts(
            people=MappingProxyType(people),
            by_native=MappingProxyType({(p.namespace, p.bems_id): p.id for p in people.values()}),
            assignments=assignments,
            roster=roster,
            attendance=MappingProxyType(marks),
            attendance_days=frozenset(day for day, _, _ in marks),
            leave=frozenset((m.person, m.day, m.shift_number) for m in leave),
            locked_duty=tuple(sorted(duty, key=attrgetter("person", "start", "end", "id"))),
            ot=tuple(_overtime(ctx)),
            base_conflicts=MappingProxyType({k: tuple(v) for k, v in conflicts.items()}),
            inference=MappingProxyType(inference),
            org_chart=build_org_chart(assignments),
            production_day=ctx.cutoff.astimezone(ctx.tz.site_zone).date(),
            notes=tuple(notes),
            leave_marks=leave,
        )
        return StepResult({"workforce": facts}, tuple(gaps))
