"""Exact team/shift pools, availability evidence and integer activation limits (C06, C17)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Protocol

from focus.contracts.planning import Purpose
from focus.data.eligibility_projection import eligibility_projection_end
from focus.data.readiness import Gap
from focus.data.scope import Census
from focus.data.snapshot_builder import AdmissionContext, StepResult
from focus.data.workforce import (
    Note,
    TeamAuthority,
    WorkforceConflict,
    WorkforceFacts,
    active_assignment,
    availability_bases,
    inference_stale_after_days,
    requires_attendance,
)
from focus.ids import PoolKey, digest_id
from focus.policy import Policy
from focus.timebase import as_utc, from_minute, to_minute

if TYPE_CHECKING:
    from focus.data.team_inference import InferenceRow
    from focus.simulation.pools import VirtualSupport

type Window = tuple[int, int]
type Exclusion = tuple[str, str, str | None]


class ShiftLike(Protocol):
    id: str
    site: str
    start_date: date
    number: int
    start: int
    end: int
    regular_windows: tuple[Window, ...]
    ot_windows: tuple[Window, ...]
    regular_cap: int


class RequirementsView(Protocol):
    def required_codes(self) -> Mapping[str, frozenset[str]]: ...


@dataclass(frozen=True, slots=True)
class PoolMember:
    person: str
    pool_id: str
    shift_id: str
    availability_id: str
    how: str
    basis: str
    admitted_presence: bool
    executable: bool
    forecast: bool
    regular_windows: tuple[Window, ...]
    regular_cap: int
    ot_window: Window | None
    ot_cap: int
    evidence: str


@dataclass(frozen=True, slots=True)
class Pool:
    id: str
    key: PoolKey
    shift_id: str
    team: str
    is_production_day: bool
    members: tuple[str, ...]
    purpose_members: Mapping[Purpose, frozenset[str]]
    cap_denominator_n: Mapping[Purpose, int]
    activation_cap: Mapping[Purpose, int]
    excluded: tuple[Exclusion, ...]
    unknown_availability: int
    basis: str
    synthetic: bool


def _team_bytes(team: str) -> bytes:
    return team.encode("utf-16-le")


def _order(pool: Pool):
    return pool.key.shift_date, pool.key.shift_number, _team_bytes(pool.team)


@dataclass(frozen=True, slots=True)
class PoolBook:
    """Immutable pool rows with derived, non-serialized lookup indexes."""

    pool_rows: tuple[Pool, ...]
    member_rows: tuple[PoolMember, ...]
    _pools: Mapping[str, Pool] = field(init=False, repr=False, compare=False)
    _teams: Mapping[tuple[str, str, date, int], Pool] = field(init=False, repr=False, compare=False)
    _members: Mapping[tuple[str, str], PoolMember] = field(init=False, repr=False, compare=False)
    _people: Mapping[tuple[str, str], str] = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        ordered = tuple(sorted(self.pool_rows, key=_order))
        pools = {pool.id: pool for pool in ordered}
        teams = {(p.key.site, p.team, p.key.shift_date, p.key.shift_number): p for p in ordered}
        if len(pools) != len(ordered) or len(teams) != len(ordered):
            raise ValueError("DUPLICATE_POOL")
        members, people = {}, {}
        for member in self.member_rows:
            pool = pools.get(member.pool_id)
            if pool is None or pool.shift_id != member.shift_id:
                raise ValueError("POOL_MEMBER_MISMATCH")
            person_shift = member.person, member.shift_id
            if person_shift in people:
                raise ValueError("POOL_DOUBLE_MEMBERSHIP")
            people[person_shift] = member.pool_id
            members[member.pool_id, member.person] = member
        try:
            rows = tuple(members[p.id, person] for p in ordered for person in p.members)
        except KeyError:
            raise ValueError("POOL_MEMBER_MISMATCH") from None
        if len(rows) != len(members):
            raise ValueError("POOL_MEMBER_MISMATCH")
        object.__setattr__(self, "pool_rows", ordered)
        object.__setattr__(self, "member_rows", rows)
        object.__setattr__(self, "_pools", MappingProxyType(pools))
        object.__setattr__(self, "_teams", MappingProxyType(teams))
        object.__setattr__(self, "_members", MappingProxyType(members))
        object.__setattr__(self, "_people", MappingProxyType(people))

    def pool_for(self, team: str, shift: ShiftLike) -> Pool | None:
        return self._teams.get((shift.site, team, shift.start_date, shift.number))

    def members(self, pool_id: str, purpose: Purpose) -> frozenset[str]:
        return self._pools[pool_id].purpose_members[purpose]

    def member(self, pool_id: str, person: str) -> PoolMember | None:
        return self._members.get((pool_id, person))

    def person_pool(self, person: str, shift_id: str) -> str | None:
        return self._people.get((person, shift_id))

    def pools(self) -> tuple[Pool, ...]:
        return self.pool_rows


@dataclass(frozen=True, slots=True)
class PoolsResult:
    book: PoolBook
    support: VirtualSupport
    conflicts: Mapping[str, tuple[WorkforceConflict, ...]]
    authority: Mapping[str, TeamAuthority]
    gaps: tuple[Gap, ...]
    executable_only: tuple[tuple[str, str], ...]
    notes: tuple[Note, ...]
    activation_numerator: int = 0
    activation_denominator: int = 0
    eligibility_end: datetime | None = None
    shift_starts: Mapping[str, int] = field(default_factory=dict)


def activation_cap(n: int, numerator: int, denominator: int) -> int:
    if n < 0 or not 0 <= numerator <= denominator or not denominator:
        raise ValueError("INVALID_ACTIVATION_CAP")
    return numerator * n // denominator


def make_pool(
    key: PoolKey,
    shift_id: str,
    is_production_day: bool,
    members: Sequence[PoolMember],
    excluded: Sequence[Exclusion],
    unknown_availability: int,
    basis: str,
    synthetic: bool,
    policy: Policy,
) -> Pool:
    """Use the same distinct-person denominator before and after adding virtual support."""
    from focus.engine.ledger import activation_fraction

    executable = frozenset(m.person for m in members if m.executable)
    forecast = frozenset(m.person for m in members if m.forecast)
    if not executable <= forecast or any(
        m.executable
        and (m.how != "ASSIGNED" or m.basis not in ("SCHEDULED_ROSTER", "ATTENDANCE_CONFIRMED"))
        for m in members
    ):
        raise ValueError("INVALID_EXECUTABLE_MEMBER")
    by_purpose = {"EXECUTABLE": executable, "FORECAST": forecast, "SCENARIO": forecast}
    counts = {purpose: len(people) for purpose, people in by_purpose.items()}
    fraction = activation_fraction(policy)
    caps = {purpose: activation_cap(n, *fraction) for purpose, n in counts.items()}
    return Pool(
        key.id,
        key,
        shift_id,
        key.team,
        is_production_day,
        tuple(sorted({member.person for member in members})),
        MappingProxyType(by_purpose),
        MappingProxyType(counts),
        MappingProxyType(caps),
        tuple(sorted(excluded)),
        unknown_availability,
        basis,
        synthetic,
    )


def roster_assignment_mismatches(
    facts: WorkforceFacts, shifts: Sequence[ShiftLike]
) -> Mapping[str, tuple[WorkforceConflict, ...]]:
    """Check *all* active assignment teams at each covered shift, including conflicted people."""
    starts = defaultdict(list)
    for shift in shifts:
        starts[shift.number].append((shift.start_date, from_minute(shift.start)))
    assignments = defaultdict(list)
    for a in facts.assignments:
        assignments[a.person].append(a)
    mismatches = defaultdict(set)
    for span in facts.roster:
        for a in assignments.get(span.person, ()):
            if a.team == span.team:
                continue
            for day, instant in starts[span.shift_number]:
                if (
                    span.from_date <= day
                    and (span.to_date is None or day < span.to_date)
                    and a.start <= instant
                    and (a.end is None or instant < a.end)
                ):
                    detail = f"roster {span.team} vs assignment {a.team} at {day} S{span.shift_number}"
                    mismatches[span.person].add((day, span.shift_number, detail))
    return {
        person: tuple(
            WorkforceConflict(person, i, "ROSTER_ASSIGNMENT_MISMATCH", day, n, detail)
            for i, (day, n, detail) in enumerate(sorted(rows), 1)
        )
        for person, rows in sorted(mismatches.items())
    }


def _conflicts(facts: WorkforceFacts, shifts: Sequence[ShiftLike]):
    mismatches = roster_assignment_mismatches(facts, shifts)
    combined = {}
    for person in sorted(facts.base_conflicts.keys() | mismatches.keys()):
        base = facts.base_conflicts.get(person, ())
        combined[person] = base + tuple(
            replace(row, seq=len(base) + row.seq) for row in mismatches.get(person, ())
        )
    return MappingProxyType(combined)


def inference_is_stale(row: InferenceRow | None, cutoff: datetime, policy: Policy) -> bool:
    """An absent row is not a stale label. Coverage exactly on the threshold is current."""
    return row is not None and (
        row.evidence_covered_through is None
        or as_utc(cutoff) - row.evidence_covered_through
        > timedelta(days=inference_stale_after_days(policy))
    )


def team_authority(
    facts: WorkforceFacts,
    conflicts: Mapping[str, tuple[WorkforceConflict, ...]],
    policy: Policy,
    cutoff: datetime,
) -> Mapping[str, TeamAuthority]:
    """Review labels describe the cut. Membership uses the shift start independently."""
    cut = as_utc(cutoff)
    assignments = {
        a.person: a.team for a in facts.assignments if a.start <= cut and (a.end is None or cut < a.end)
    }
    labels = {}
    for person, record in sorted(facts.people.items()):
        row = facts.inference.get(record.bems_id)
        stale = inference_is_stale(row, cut, policy)
        inferred = row.inferred_team if row else None
        tied = row is not None and row.is_tie
        if person in conflicts:
            effective, basis = None, "CONFLICTED"
        elif person in assignments:
            effective, basis = assignments[person], "EFFECTIVE_ASSIGNMENT"
        elif inferred and not stale:
            effective, basis = inferred, "INFERRED_NOMINAL"
        else:
            effective, basis = None, "NONE"
        review = None
        if person in conflicts:
            review = "CONFLICTED"
        elif tied:
            review = "TIE"
        elif stale:
            review = "STALE"
        elif effective is None:
            review = "NO_EFFECTIVE_TEAM"
        elif inferred not in (None, effective):
            review = "ASSIGNMENT_DISAGREES_WITH_INFERENCE"
        labels[person] = TeamAuthority(
            person, inferred, row.basis if row else None, tied, stale, effective, basis, review
        )
    return MappingProxyType(labels)


def _overtime(authorizations, shift: ShiftLike, maximum: int) -> tuple[int, Window | None]:
    if not shift.ot_windows:
        return 0, None
    covered = (a.minutes for a in authorizations if a.from_date <= shift.start_date <= a.to_date)
    start, end = shift.ot_windows[0]
    cap = min(maximum, max(covered, default=0), end - start)
    return cap, (start, start + cap) if cap else None


def _rostered_pools(facts, shifts, policy, run_id, site, conflicts, authority, gaps, maximum):
    from focus.simulation.pools import is_synthetic_person

    # Older policies gated executable crews on a day-level attendance feed.
    # Keep their membership, gap and basis rules for deterministic replay.
    attendance_required = requires_attendance(policy)
    exec_bases, forecast_bases = availability_bases(policy)
    roster = defaultdict(list)
    for span in facts.roster:
        roster[span.shift_number].append(span)
    overtime = defaultdict(list)
    for authorization in facts.ot:
        overtime[authorization.team, authorization.shift_number].append(authorization)
    leave_evidence = {(m.person, m.day, m.shift_number): m.evidence for m in facts.leave_marks}
    missing = set()
    pools, rows = [], []
    for shift in shifts:
        day, number = shift.start_date, shift.number
        is_today = day == facts.production_day
        day_ok = not attendance_required or day > facts.production_day or day in facts.attendance_days
        instant = from_minute(shift.start)
        teams = defaultdict(dict)
        for span in roster[number]:
            if span.from_date <= day and (span.to_date is None or day < span.to_date):
                teams[span.team].setdefault(span.person, span.evidence)

        for team, people in teams.items():
            key = PoolKey(site, team, day, number, run_id)
            pool_id = key.id
            members, excluded = [], []
            unknown = 0
            used_attendance = False
            if not day_ok:
                missing.add((day, team))
            ot_cap, window = _overtime(overtime[team, number], shift, maximum)
            for person, evidence in people.items():
                if person in conflicts:
                    continue
                leave_key = person, day, number
                if leave_key in facts.leave:
                    excluded.append((person, "LEAVE", leave_evidence.get(leave_key)))
                    continue
                mark = facts.attendance.get((day, number, person))
                if mark is not None and mark.present is False:
                    used_attendance = True
                    excluded.append((person, "ABSENT", mark.source))
                    continue
                if active_assignment(facts, person, instant) is not None:
                    how = "ASSIGNED"
                    if mark is not None and mark.present is True:
                        used_attendance = True
                        basis = "ATTENDANCE_CONFIRMED"
                    else:
                        basis = "SCHEDULED_ROSTER"
                else:
                    label = authority[person]
                    inferred = label.inferred_team == team and not label.is_stale
                    how = "INFERRED" if inferred else "ROSTER_ONLY"
                    basis = "INFERRED_NOMINAL"
                real = not is_synthetic_person(facts.people[person])
                eligible = real and how == "ASSIGNED" and basis in exec_bases
                if eligible and not day_ok:
                    unknown += 1
                members.append(
                    PoolMember(
                        person,
                        pool_id,
                        shift.id,
                        digest_id("AVL", (pool_id, person)),
                        how,
                        basis,
                        basis == "ATTENDANCE_CONFIRMED",
                        eligible and day_ok,
                        basis in forecast_bases,
                        shift.regular_windows,
                        shift.regular_cap,
                        window if real else None,
                        ot_cap if real else 0,
                        evidence or "ROSTER",
                    )
                )
            attendance_basis = is_today if attendance_required else used_attendance
            pools.append(
                make_pool(
                    key,
                    shift.id,
                    is_today,
                    members,
                    excluded,
                    unknown,
                    "ROSTER+ATTENDANCE" if attendance_basis else "ROSTER",
                    False,
                    policy,
                )
            )
            rows.extend(members)
    for day, team in sorted(missing):
        gaps.append(
            Gap(
                "ATTENDANCE_FEED_EMPTY",
                "TEAM",
                "BLOCKS_EXECUTABLE",
                f"No attendance rows for {day}",
                entity_key=team,
            )
        )
    return PoolBook(tuple(pools), tuple(rows))


def build_pools(
    facts: WorkforceFacts,
    shifts: Sequence[ShiftLike],
    horizon_end: date | None,
    requirements: RequirementsView,
    census: Census,
    policy: Policy,
    *,
    cutoff: datetime,
    run_id: str,
    site: str,
) -> PoolsResult:
    """Seal conflicts across the horizon before admitting anyone to an individual shift."""
    from focus.engine.ledger import activation_fraction, maximum_ot_minutes
    from focus.simulation.pools import (
        VirtualSupport,
        build_virtual_support,
        merge_virtual_pools,
        support_resource_flags,
    )

    cut = to_minute(cutoff)
    projected = tuple(
        shift
        for shift in shifts
        if horizon_end is not None
        and shift.start_date <= horizon_end
        and shift.site == site
        and (shift.end > cut or any(end > cut for _, end in shift.ot_windows))
    )
    gaps = []
    if horizon_end is None:
        gaps.append(Gap("HORIZON_UNKNOWN", "RUN", "BLOCKS_ALL_PLANS", "No admitted calendar"))
    conflicts = _conflicts(facts, projected)
    for person, problems in conflicts.items():
        detail = ", ".join(sorted({problem.code for problem in problems}))
        gaps.append(Gap("WORKFORCE_CONFLICT", "PERSON", "BLOCKS_EXECUTABLE", detail, entity_key=person))
    authority = team_authority(facts, conflicts, policy, cutoff)
    if any(label.is_stale for label in authority.values()):
        gaps.append(Gap("TEAM_INFERENCE_STALE", "RUN", "INFO", "Stale team inference evidence"))
    maximum = maximum_ot_minutes(policy)
    notes = tuple(
        Note("ot_authorizations", "OT_MINUTES_CAPPED", a.team) for a in facts.ot if a.minutes > maximum
    )
    book = _rostered_pools(facts, projected, policy, run_id, site, conflicts, authority, gaps, maximum)
    if projected:
        job_teams = {job: j.team for job, j in census.by_id.items() if j.team is not None}
        support = build_virtual_support(
            job_teams,
            requirements.required_codes(),
            min(s.start_date for s in projected),
            horizon_end,
            policy,
        )
        book = merge_virtual_pools(
            book,
            support,
            projected,
            run_id=run_id,
            site=site,
            policy=policy,
            production_day=facts.production_day,
        )
    else:
        support = VirtualSupport((), MappingProxyType({}), (cutoff, cutoff))
    flags = tuple(support_resource_flags(book, census, policy))
    return PoolsResult(
        book,
        support,
        conflicts,
        authority,
        tuple(gaps),
        flags,
        notes,
        *activation_fraction(policy),
        eligibility_projection_end(cutoff, policy),
        MappingProxyType({shift.id: shift.start for shift in projected}),
    )


class PoolsStep:
    name = "pools"
    order = 11
    requires = ("workforce", "qualifications", "calendars_cs")

    def apply(self, ctx: AdmissionContext) -> StepResult:
        if not {"workforce", "qualifications", "calendars"} <= ctx.sections.keys():
            return StepResult({})
        section = ctx.sections["calendars"]
        if isinstance(section, Mapping):
            calendars, shifts = section["calendars"], section["shifts"]
        else:
            calendars, shifts = section.calendars, section.shifts
        lines = calendars.values() if isinstance(calendars, Mapping) else calendars
        horizon = max(
            (
                line.max_date
                for line in lines
                if line.status == "ADMITTED" and line.max_date is not None
            ),
            default=None,
        )
        result = build_pools(
            ctx.sections["workforce"],
            shifts,
            horizon,
            ctx.sections["qualifications"],
            ctx.census,
            ctx.policy,
            cutoff=ctx.cutoff,
            run_id=ctx.run.id,
            site=ctx.scope.site,
        )
        for job, reason in result.executable_only:
            ctx.book.flag_executable_only(job, reason)
            ctx.book.flag_conditional(job, "VIRTUAL_SUPPORT_POOL")
        return StepResult({"pools": result}, result.gaps)
