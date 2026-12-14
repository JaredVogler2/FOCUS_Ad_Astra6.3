"""Choose final plans and replay verified physical output without changing frozen goals."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime
from fractions import Fraction

from focus.calendar import parse_shift_id
from focus.codec import content_sha256
from focus.contracts.events import ActualIntervalFact, LifecycleEvent, OffplanFact, UnitFact
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.data.source_sql import revision_sort_key
from focus.ids import JobKey, PhaseKey, digest_id
from focus.performance.sequence import derive_violations as derive_sequence_violations  # noqa: F401
from focus.performance.sequence import oos_for
from focus.policy import Policy
from focus.timebase import Interval, as_utc


@dataclass(frozen=True, slots=True)
class ShiftKey:
    shift_id: str
    window: Interval
    ot_window: Interval | None = None

    @property
    def production_day(self):
        return parse_shift_id(self.shift_id)[1]

    @property
    def start_utc(self):
        return self.window.start


@dataclass(frozen=True, slots=True)
class PlanHistory:
    plan_id: str
    finalized_at_utc: datetime | None
    goals: tuple[FrozenGoal, ...]
    production_days: tuple[date, ...] = ()
    purpose: str = "EXECUTABLE"
    head_version: int = 0
    source_cutoff: datetime | None = None
    snapshot_id: str | None = None
    source_run_id: str | None = None

    def covers(self, day):
        return day in self.production_days or any(
            parse_shift_id(g.shift_id)[1] == day for g in self.goals
        )


@dataclass(frozen=True, slots=True)
class PlanOfRecord:
    plan: PlanHistory
    stand_in: bool

    @property
    def plan_id(self):
        return self.plan.plan_id


def _policy(policy):
    if (
        policy.str("observations.plan_of_record_rule")
        != "LAST_EXECUTABLE_FINALIZED_AT_OR_BEFORE_SHIFT_START_ELSE_FIRST_FINALIZED_COVERING_DAY"
        or policy.str("observations.planned_credit_window") != "SHIFT_WALL_PLUS_AUTHORIZED_OT"
        or policy.bool("observations.early_credit")
        or policy.str("observations.done_before_shift") != "EXCUSED_IN_E"
    ):
        raise ValueError("UNSUPPORTED_OBSERVATION_POLICY")


class GoalRegistry:
    """Indexed history including proposals. Only shifts selected by D-26 may earn."""

    def __init__(
        self,
        plans: Iterable[PlanHistory],
        policy: Policy,
        *,
        shifts: Iterable[ShiftKey] = (),
        amendments: Mapping[str, tuple[EarningUnit, ...]] | None = None,
    ):
        _policy(policy)
        self.policy = policy
        self.shifts = {s.shift_id: s for s in shifts}
        self.finalized_executable = tuple(
            sorted(
                (p for p in plans if p.purpose == "EXECUTABLE" and p.finalized_at_utc is not None),
                key=lambda p: (as_utc(p.finalized_at_utc), p.head_version, p.plan_id),
            )
        )
        self.plans = {p.plan_id: p for p in self.finalized_executable}
        self.goals = {}
        self._by_day = defaultdict(list)
        self._records = {}
        for p in self.finalized_executable:
            days = set(p.production_days)
            for g in p.goals:
                if g.id in self.goals or g.plan_id != p.plan_id:
                    raise ValueError("GOAL_PLAN_MISMATCH")
                self.goals[g.id] = g
                shift = self.shifts.setdefault(g.shift_id, ShiftKey(g.shift_id, g.window))
                if shift.window != g.window:
                    raise ValueError("SHIFT_WINDOW_MISMATCH")
                days.add(shift.production_day)
            for day in days:
                self._by_day[day].append(p)
        self.amendments = dict(amendments or {})
        self._effective = {}
        self._ordered = sorted(self.shifts.values(), key=lambda s: (s.window.start, s.shift_id))
        self._starts = [s.window.start for s in self._ordered]
        self._ends = []
        for s in self._ordered:
            self._ends.append(max(s.window.end, self._ends[-1]) if self._ends else s.window.end)

    def plan_of_record(self, team: str, shift: str | ShiftKey) -> PlanOfRecord | None:
        # A plan covers the production day, even when this team had zero units.
        if isinstance(shift, str):
            shift = self.shifts.get(shift)
        if shift is None:
            return None
        if shift.shift_id not in self._records:
            plans = self._by_day.get(shift.production_day)
            if not plans:
                return None
            before = next((p for p in reversed(plans) if p.finalized_at_utc <= shift.start_utc), None)
            self._records[shift.shift_id] = PlanOfRecord(before or plans[0], before is None)
        return self._records[shift.shift_id]

    def goal_of_record(self, team: str, shift: str | ShiftKey) -> FrozenGoal | None:
        if isinstance(shift, str):
            shift = self.shifts.get(shift)
        record = self.plan_of_record(team, shift)
        if not record:
            return None
        key = digest_id("GOAL", (record.plan_id, team, shift.shift_id))
        if key not in self.goals:
            self.shifts.setdefault(shift.shift_id, shift)
            self.goals[key] = FrozenGoal(
                key,
                record.plan_id,
                team,
                shift.shift_id,
                shift.window,
                shift.ot_window,
                (),
                Fraction(),
                content_sha256(()),
                self.policy.policy_id,
            )
        return self.goals[key]

    def is_of_record(self, goal: FrozenGoal) -> bool:
        record = self.plan_of_record(goal.team, goal.shift_id)
        return record is not None and record.plan_id == goal.plan_id and self.goals.get(goal.id) == goal

    def later_goal_ids(self, goal: FrozenGoal) -> tuple[str, ...]:
        plans = self._by_day[self.shifts[goal.shift_id].production_day]
        result = []
        for p in reversed(plans):
            if p.plan_id == goal.plan_id:
                break
            candidate = digest_id("GOAL", (p.plan_id, goal.team, goal.shift_id))
            if candidate in self.goals:
                result.append(candidate)
        return tuple(reversed(result))

    def units_for(self, goal: FrozenGoal) -> tuple[EarningUnit, ...]:
        return goal.units + self.amendments.get(goal.id, ())

    def with_amendments(self, amendments) -> GoalRegistry:
        # Never mutate the signed goal or use amendment effort to recompute B0.
        from copy import copy

        from focus.performance.amendments import amendment_unit

        result = copy(self)
        result.goals = dict(self.goals)
        units = {g: list(v) for g, v in self.amendments.items()}
        result._effective = dict(self._effective)
        if isinstance(amendments, Mapping):
            for goal_id, added in amendments.items():
                units.setdefault(goal_id, []).extend(added)
        else:
            for a in amendments:
                goal = result.goal_of_record(a.team, a.shift_id)
                if goal is None or a.goal_id not in (None, goal.id):
                    raise ValueError("AMENDMENT_NOT_OF_RECORD")
                unit = a.unit or amendment_unit(goal.id, a.work, a.standard_person_minutes)
                if (
                    unit.id != digest_id("UNIT", (goal.id, a.work.id, "AMENDMENT"))
                    or unit.phase != a.work
                    or unit.standard_person_minutes != a.standard_person_minutes
                    or unit.segment is not None
                    or unit.tier != "PLAN"
                    or unit.tier_reason != "AMENDMENT"
                    or a.decision_at not in goal.window
                ):
                    raise ValueError("INVALID_AMENDMENT_UNITS")
                units.setdefault(goal.id, []).append(unit)
                result._effective[unit.id] = a.decision_at
        result.amendments = {}
        for gid, values in units.items():
            goal = result.goals[gid]
            occupied = {u.phase for u in goal.units}
            if (
                not result.is_of_record(goal)
                or len({u.phase for u in values}) != len(values)
                or any(
                    u.phase in occupied or u.id != digest_id("UNIT", (goal.id, u.phase.id, "AMENDMENT"))
                    for u in values
                )
            ):
                raise ValueError("INVALID_AMENDMENT_UNITS")
            result.amendments[gid] = tuple(sorted(values, key=lambda u: u.id))
        return result


def credit_deadline(goal):
    return (goal.ot_window or goal.window).end


def select_goal(effective_at: datetime, goals: Iterable[FrozenGoal]) -> FrozenGoal | None:
    """Half-open regular windows take priority over authorized overtime."""

    matches = ((key, g) for g in goals if (key := _window_rank(effective_at, g)) is not None)
    return min(matches, key=lambda item: item[0], default=(None, None))[1]


def _window_rank(effective_at, goal):
    if effective_at in goal.window:
        return (0, goal.window.start, goal.id)
    if goal.ot_window and effective_at in goal.ot_window:
        return (1, goal.ot_window.start, goal.id)
    return None


def _order(e):
    return (
        e.effective_at,
        e.source_sequence is None,
        e.source_sequence or 0,
        revision_sort_key(e.source_revision),
        e.id,
    )


def _latest(facts, key, as_of):
    latest = {}
    for fact in facts:
        if as_of is not None and max(fact.ingested_at, fact.observed_at) > as_of:
            continue
        identity = key(fact)
        rank = (revision_sort_key(fact.source_revision), fact.id)
        if identity not in latest or rank > latest[identity][0]:
            latest[identity] = (rank, fact)
    return [f for _, f in latest.values()]


def effective_events(events, *, as_of=None) -> tuple[LifecycleEvent, ...]:
    """Apply revisions and supersession globally before grouping by phase.

    Resolve leaves first so voiding a void restores its original fact. A superseding
    revision can move the work key, and may itself be backdated.
    """
    latest = _latest(events, lambda e: (e.feed, e.source_key or e.id), as_of)
    if as_of is not None:
        latest = [e for e in latest if e.effective_at <= as_of]
    if not any(e.supersedes or e.supersedes_key for e in latest):
        return tuple(sorted((e for e in latest if e.kind not in ("VOIDED", "CORRECTION")), key=_order))
    by_key = {(e.feed, e.source_key): e.id for e in latest if e.source_key}
    by_id = {e.id: e for e in latest}
    supersedes = {}
    indegree = dict.fromkeys(by_id, 0)
    for e in latest:
        target = by_key.get((e.feed, e.supersedes_key), e.supersedes)
        if target in by_id:
            supersedes[e.id] = target
            indegree[target] += 1
    pending = [key for key, n in indegree.items() if not n]
    removed = set()
    active = []
    while pending:
        key = pending.pop()
        event = by_id[key]
        target = supersedes.get(key)
        if key not in removed:
            if event.kind not in ("VOIDED", "CORRECTION"):
                active.append(event)
            if target:
                removed.add(target)
        if target:
            indegree[target] -= 1
            if not indegree[target]:
                pending.append(target)
    if any(indegree.values()):
        raise ValueError("CYCLIC_SUPERSESSION")
    return tuple(sorted(active, key=_order))


def effective_intervals(intervals, *, as_of=None) -> tuple[ActualIntervalFact, ...]:
    latest = _latest(intervals, lambda i: i.source_key or i.id, as_of)
    return tuple(
        sorted(
            (i for i in latest if not i.is_voided and (as_of is None or i.start <= as_of)),
            key=lambda i: (i.start, i.end, i.id),
        )
    )


def actual_effort(intervals, *, as_of=None, start=None, end=None) -> dict[PhaseKey, Fraction]:
    """Exact person-minutes per phase, coalescing overlapping charges per worker."""
    result = defaultdict(Fraction)
    through = {}
    for i in effective_intervals(intervals, as_of=as_of):
        key = i.work, i.person
        lo = max(i.start, start or i.start, through.get(key, i.start))
        hi = min(i.end, end or i.end, as_of or i.end)
        if lo < hi:
            delta = hi - lo
            result[i.work] += Fraction(
                (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds, 60000000
            )
            through[key] = hi
    return dict(result)


@dataclass(frozen=True, slots=True)
class PhaseLifecycle:
    events: tuple[LifecycleEvent, ...] = ()
    verified_completions: tuple[LifecycleEvent, ...] = ()
    completed_at: datetime | None = None
    started_at: datetime | None = None
    disposition_unknown: bool = False
    withdrawn: bool = False


def _lifecycle_policy(policy):
    if (
        policy.str("lifecycle.cancel_after_verified_completion") != "PRIOR_VERIFIED_COMPLETION_EARNS"
        or policy.str("lifecycle.reopen_after_completion") != "REOPEN_REVOKES_UNTIL_REVERIFIED"
    ):
        raise ValueError("UNSUPPORTED_LIFECYCLE_POLICY")


def _replay(events):
    completed = started = None
    unknown = withdrawn = False
    verified = []
    for event in events:
        if event.origin == "REPORTED":
            continue
        if event.kind == "STARTED" and started is None:
            started = event.effective_at
        elif event.kind == "REOPENED":
            verified.clear()
            completed = None
            unknown = withdrawn = False
        elif event.kind in ("CANCELLED", "DETABBED"):
            withdrawn = True
        elif event.kind in ("TERMINAL_STATUS", "DISAPPEARED"):
            unknown = True
        elif event.origin == "SOURCE" and event.verified and not withdrawn and not completed:
            if event.kind == "COMPLETED":
                verified.append(event)
                completed = event.effective_at
            elif event.kind == "PROGRESS" and event.segments:
                verified.append(event)
    return PhaseLifecycle(
        tuple(events), tuple(verified), completed, started, unknown and completed is None, withdrawn
    )


def phase_lifecycle(events, policy: Policy, *, as_of=None) -> PhaseLifecycle:
    _lifecycle_policy(policy)
    return _replay(effective_events(events, as_of=as_of))


@dataclass(frozen=True, slots=True)
class Credits:
    as_of: datetime
    phases: dict[PhaseKey, PhaseLifecycle]
    earned: dict[str, LifecycleEvent]
    by_phase: dict[PhaseKey, dict[str, list[EarningUnit]]]
    unplanned: tuple[tuple[LifecycleEvent, tuple[int, ...]], ...]


def credit_completions(registry: GoalRegistry, events, *, as_of: datetime, known_phases=()) -> Credits:
    """Resolve each physical phase once across the authoritative plans.

    All goals are indexed before replay. Completion candidates are restricted to
    units planned for this exact phase, including the aircraft identity.
    """
    as_of = as_utc(as_of)
    _lifecycle_policy(registry.policy)
    by_phase = {}
    for goal in registry.goals.values():
        if registry.is_of_record(goal):
            for unit in registry.units_for(goal):
                by_phase.setdefault(unit.phase, {}).setdefault(goal.id, []).append(unit)
    by_job = defaultdict(list)
    grouped = defaultdict(list)
    for e in effective_events(events, as_of=as_of):
        if e.work is not None:
            grouped[e.work].append(e)
        elif e.job is not None:
            by_job[e.job].append(e)
    # Landing NULL PhaseKind applies to every phase of this exact aircraft
    # job. Optional census keys let us locate work even without a frozen unit.
    if by_job:
        for key in by_phase:
            if key.job in by_job:
                grouped.setdefault(key, [])
        for key in known_phases:
            if key.kind != "RELEASE" and key.job in by_job:
                grouped.setdefault(key, [])
    phases = {}
    earned = {}
    unplanned = []
    # A phase with no event stays in by_phase for misses, without a replay.
    for phase, rows in grouped.items():
        if by_job and phase.job in by_job:
            expanded = (replace(e, work=phase) for e in by_job[phase.job])
            rows = sorted((*rows, *expanded), key=_order)
        state = phases[phase] = _replay(rows)
        if not state.verified_completions:
            continue
        candidates = by_phase.get(phase, {})
        # A single final attestation with one possible goal needs neither
        # cross-shift arbitration nor tracking of previously paid segments.
        if len(state.verified_completions) == 1 and len(candidates) == 1:
            event = state.verified_completions[0]
            if event.kind == "COMPLETED":
                gid, units = next(iter(candidates.items()))
                at = event.effective_at
                matched = False
                if _window_rank(at, registry.goals[gid]) is not None:
                    for unit in units:
                        if registry._effective.get(unit.id, at) <= at:
                            earned[unit.id] = event
                            matched = True
                if not matched:
                    unplanned.append((event, ()))
                continue
        done = set()
        for event in state.verified_completions:
            whole = event.kind == "COMPLETED"
            targets = set() if whole else set(event.segments) - done
            if not whole and not targets:
                continue
            eligible = {
                gid: [
                    u
                    for u in units
                    if u.segment not in done
                    and (whole or u.segment in targets)
                    and registry._effective.get(u.id, event.effective_at) <= event.effective_at
                ]
                for gid, units in candidates.items()
            }
            goal = select_goal(
                event.effective_at, (registry.goals[k] for k, v in eligible.items() if v)
            )
            if goal:
                for u in eligible[goal.id]:
                    earned[u.id] = event
                    done.add(u.segment)
            if not whole:
                targets.difference_update(done)
                done.update(targets)
            # A final attestation alone after all segments have earned adds no output.
            if targets or (whole and not goal and (not done or any(eligible.values()))):
                unplanned.append((event, tuple(sorted(targets))))
    return Credits(
        as_of,
        phases,
        earned,
        by_phase,
        tuple(sorted(unplanned, key=lambda pair: (_order(pair[0]), pair[0].work.id))),
    )


def unit_facts(
    registry: GoalRegistry, goal: FrozenGoal, credits: Credits, *, explained=(), approved=()
) -> tuple[UnitFact, ...]:
    if not registry.is_of_record(goal):
        raise ValueError("PLAN_NOT_OF_RECORD")
    relieved = set(approved)
    named = set(explained) | relieved
    added = {u.id for u in registry.amendments.get(goal.id, ())}
    facts = []
    empty = PhaseLifecycle()
    for unit in registry.units_for(goal):
        state = credits.phases.get(unit.phase, empty)
        event = credits.earned.get(unit.id)
        reasons = []
        if event:
            status = "EARNED"
        elif state.completed_at is not None and state.completed_at < goal.window.start:
            status = "DONE_BEFORE_SHIFT"
            reasons.append("VERIFIED_COMPLETE_BEFORE_SHIFT_START")
            event = state.verified_completions[-1]
        elif state.disposition_unknown:
            status = "UNKNOWN"
            reasons.append("DISPOSITION_UNKNOWN")
        elif credits.as_of < credit_deadline(goal):
            status = "PENDING"
            reasons.append("WINDOW_OPEN")
        else:
            status = "MISSED"
            if state.withdrawn:
                reasons.append("WITHDRAWN_WORK_STAYS_IN_B0")
            if state.completed_at is not None or any(
                unit.segment in e.segments for e in state.verified_completions
            ):
                reasons.append("COMPLETION_CREDITED_ELSEWHERE_OR_LATE")
            if unit.id not in named:
                reasons.append("NO_REASON_ON_RECORD")
        facts.append(
            UnitFact(
                goal.id,
                unit.id,
                status,
                unit.standard_person_minutes,
                tuple(reasons),
                event.id if event else None,
                event.effective_at if event else None,
                unit.id in added,
                unit.id in relieved and status == "MISSED",
            )
        )
    return tuple(facts)


def _offplan_window(registry, team, instant):
    # A team without frozen units may have produced work too. Its wall clock
    # window still exists, independent of whether there was a finalized plan.
    # Prefix maxima bound the scan even if adjacent regular shifts overlap.
    first = bisect_right(registry._ends, instant)
    last = bisect_right(registry._starts, instant)
    for i in range(first, last):
        shift = registry._ordered[i]
        if instant in shift.window:
            return shift
    if team:
        goal = select_goal(
            instant, (g for g in registry.goals.values() if g.team == team and registry.is_of_record(g))
        )
        if goal:
            return registry.shifts[goal.shift_id]
    return None


def offplan_facts(
    registry: GoalRegistry,
    credits: Credits,
    *,
    teams: Mapping[PhaseKey, str],
    efforts: Mapping[PhaseKey, Fraction],
    violations=(),
    intervals=(),
    relieved=(),
    attribution=None,
) -> tuple[OffplanFact, ...]:
    """Expose no-plan work separately. A missing standard or OOS diagnosis stays unknown."""

    excluded = set(relieved) | set(credits.earned)
    facts = []
    by_phase = defaultdict(list)
    for violation in violations:
        if violation.detected_at <= credits.as_of:
            by_phase[violation.work].append(violation)
    triggers = defaultdict(list)
    if by_phase:
        for i in effective_intervals(intervals, as_of=credits.as_of):
            triggers[i.work].append(i)
    # Keep the physical segments consumed by earlier attestations, including
    # progress that was not on any plan. A final completion cannot pay them again.
    used = defaultdict(set)
    unplanned_phases = {event.work for event, _ in credits.unplanned}
    for phase in unplanned_phases:
        for units in credits.by_phase.get(phase, {}).values():
            used[phase].update(u.segment for u in units if u.id in excluded)
    for event, segments in credits.unplanned:
        phase = event.work
        at = event.effective_at
        team, standard = (
            attribution(phase, at) if attribution else (teams.get(phase), efforts.get(phase))
        )
        shift = _offplan_window(registry, team, at)
        no_plan = shift is None or registry.plan_of_record(team, shift) is None
        reasons = []
        goals = credits.by_phase.get(phase, {})
        late = [
            registry.goals[gid]
            for gid, units in goals.items()
            if credit_deadline(registry.goals[gid]) <= at
            and any(not segments or u.segment in segments for u in units)
        ]
        basis = max(late, key=lambda g: (credit_deadline(g), g.id), default=None)
        units = ()
        if basis:
            units = tuple(
                u
                for u in goals[basis.id]
                if u.segment not in used[phase] and (not segments or u.segment in segments)
            )
            if not units:
                continue
            reasons.append("LATE_FOR_GOAL:" + basis.id)
            spm = sum((u.standard_person_minutes for u in units), Fraction())
        else:
            reasons.append("NOT_IN_ANY_GOAL_OF_RECORD")
            spm = standard
            if segments:
                # A phase total cannot be apportioned to unknown segment units.
                known = {
                    u.segment: u.standard_person_minutes for group in goals.values() for u in group
                }
                spm = (
                    sum((known[s] for s in segments), Fraction())
                    if all(s in known for s in segments)
                    else None
                )
            elif used[phase]:
                known = {
                    u.segment: u.standard_person_minutes for group in goals.values() for u in group
                }
                if spm is None or not used[phase] <= known.keys():
                    spm = None
                else:
                    spm -= sum(known[s] for s in used[phase])
                    if spm <= 0:
                        continue
        used[phase].update(segments)
        used[phase].update(u.segment for u in units)
        if spm is None:
            reasons.append("STANDARD_EFFORT_UNKNOWN")
        if team is None:
            reasons.append("TEAM_UNKNOWN")
        if no_plan:
            reasons.append("NO_OBLIGATION_PLAN")
        discretionary = False
        if phase in by_phase:
            # A later start cannot retrospectively taint a completed segment.
            discretionary = oos_for(
                phase, (v for v in by_phase[phase] if v.effective_at <= at), triggers.get(phase, ())
            )
            if discretionary is True:
                reasons.append("OUT_OF_SEQUENCE_BY_CHOICE")
            elif discretionary is None:
                reasons.append("OOS_CLASSIFICATION_UNKNOWN")
        credited = (
            False
            if no_plan or discretionary is True
            else (None if discretionary is None or spm is None or team is None else True)
        )
        facts.append(
            OffplanFact(
                event.id,
                phase,
                team,
                shift.shift_id if shift else None,
                spm,
                tuple(reasons),
                credited,
                at,
                basis.id if basis else None,
                tuple(u.id for u in units),
                no_plan,
            )
        )
    return tuple(facts)


def derive_disappearances(
    registry: GoalRegistry, current_jobs, as_of: datetime, *, scope: str, events=()
) -> tuple[LifecycleEvent, ...]:
    """Only call with a known-complete census. Emit one disposition per missing job."""
    as_of = as_utc(as_of)
    present = {job.id if isinstance(job, JobKey) else job for job in current_jobs}
    seen = {e.job for e in events if e.kind == "DISAPPEARED"}
    jobs = {
        u.job
        for g in registry.goals.values()
        if registry.is_of_record(g)
        for u in registry.units_for(g)
        if u.job.id not in present and u.job not in seen
    }
    result = []
    for job in sorted(jobs, key=lambda j: j.id):
        key = "DISAPPEARED:" + job.id
        revision = as_of.isoformat().replace("+00:00", "Z")
        event_id = digest_id("EVT", (scope, f"census:{key}#{revision}"))
        result.append(
            LifecycleEvent(
                event_id,
                "census",
                "DERIVED",
                "DISAPPEARED",
                None,
                None,
                as_of,
                as_of,
                as_of,
                as_of,
                None,
                revision,
                False,
                None,
                (),
                source_key=key,
                job=job,
            )
        )
    return tuple(result)


def oos_facts(registry: GoalRegistry, credits: Credits, violations, intervals=()):
    """Match each start/finish to the work held when it occurred, preserving uncertainty.

    An amendment cannot retrospectively make an earlier start planned. A
    directed or withdrawn trigger never consumes a later charge on the unit.
    """
    from focus.contracts.events import OosFact

    active = {i.id for i in effective_intervals(intervals, as_of=credits.as_of)}
    charged = set()
    facts = []
    for violation in sorted(violations, key=lambda v: (v.effective_at, v.id)):
        if violation.detected_at > credits.as_of:
            continue
        at = violation.effective_at
        units = {
            gid: [u for u in group if registry._effective.get(u.id, at) <= at]
            for gid, group in credits.by_phase.get(violation.work, {}).items()
        }
        goal = select_goal(at, (registry.goals[gid] for gid, group in units.items() if group))
        voided = violation.trigger_source == "INTERVAL" and violation.trigger_id not in active
        discretionary = False if voided else violation.is_discretionary
        for unit in units[goal.id] if goal else (None,):
            charge = bool(unit and discretionary and unit.id not in charged)
            if charge:
                charged.add(unit.id)
            facts.append(
                OosFact(
                    violation.id,
                    violation.work,
                    at,
                    goal.id if goal else None,
                    unit.id if unit else None,
                    unit.standard_person_minutes if unit else Fraction(),
                    discretionary,
                    charge,
                    "TRIGGER_EVIDENCE_VOIDED" if voided else violation.classification,
                )
            )
    return tuple(facts)
