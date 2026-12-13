"""One pure emergency-addition rule for dispatch and evaluator commands.

A proposal is a read-only capacity probe. Only a committed amendment creates
an obligation. The frozen membership and its effort are never rewritten.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import datetime
from fractions import Fraction

from focus.codec import require_hashes, strict_loads
from focus.contracts.events import GoalAmendmentFact
from focus.contracts.planning import EarningUnit, FrozenGoal
from focus.data.addition_store import AdditionAssessment, AdditionStore
from focus.data.durations import standard_effort_basis
from focus.data.observation_store import ObservationHistory
from focus.data.sql import SqlError
from focus.eligibility import Eligibility, HoldingIndex
from focus.engine.crew_selection import choose_crew
from focus.engine.ledger import LedgerError
from focus.engine.max.optimizer.slots import _possible
from focus.engine.model import EngineContext
from focus.ids import PhaseKey, digest_id, require_id
from focus.publication.dispatch import CurrentFacts, _release, assess_action
from focus.timebase import as_utc, ceil_minute, from_minute, to_minute
from focus.valuation.priority import TIER_RULE_VERSION


def amendment_unit(goal_id: str, phase: PhaseKey, standard_person_minutes: Fraction) -> EarningUnit:
    """The S11 membership key is disjoint from every original, including unsegmented units."""
    require_id(goal_id, "GOAL")
    return EarningUnit(
        digest_id("UNIT", (goal_id, phase.id, "AMENDMENT")),
        phase.job,
        phase,
        None,
        standard_person_minutes,
        None,
        None,
        None,
        None,
        "PLAN",
        "AMENDMENT",
        TIER_RULE_VERSION,
    )


def _window(start, end, at):
    if at < start:
        return "SHIFT_NOT_STARTED"
    if at >= end:
        return "SHIFT_ENDED"
    return None


def amend_goal(
    goal: FrozenGoal,
    fact: GoalAmendmentFact,
    *,
    plan_id: str,
    existing=(),
    expected_version=None,
    assessment: AdditionAssessment | None = None,
) -> GoalAmendmentFact:
    """Bind one authorized command or producer assertion before optimistic append."""
    if not goal or (fact.team, fact.shift_id) != (goal.team, goal.shift_id):
        raise ValueError("GOAL_NOT_FOUND")
    if reason := _window(goal.window.start, goal.window.end, fact.decision_at):
        raise ValueError(reason)
    if goal.plan_id != plan_id or fact.goal_id not in (None, goal.id):
        raise ValueError("PLAN_NOT_OF_RECORD")
    if fact.work.kind == "RELEASE" or fact.standard_person_minutes <= 0:
        raise ValueError("OUT_OF_RANGE")
    if fact.decision_at > fact.observed_at:
        raise ValueError("OBSERVED_BEFORE_RECORDED")
    if not fact.reason.strip():
        raise ValueError("REASON_REQUIRED")
    if not fact.authority.strip() or not fact.effort_basis.strip():
        raise ValueError("FIELD_REQUIRED")
    if not fact.feasibility_sha.strip():
        raise ValueError("FEASIBILITY_REQUIRED")
    require_hashes(fact.feasibility_sha)
    unit = amendment_unit(goal.id, fact.work, fact.standard_person_minutes)
    if fact.unit is not None and fact.unit != unit:
        raise ValueError("REVISION_CONTENT_CONFLICT")
    result = replace(fact, goal_id=goal.id, unit=unit)
    if assessment is not None:
        if not assessment.feasible:
            raise ValueError(assessment.reasons[0])
        if (
            assessment.goal_id not in (goal.id, None)
            or assessment.plan_id != plan_id
            or (
                assessment.team,
                assessment.shift_id,
                assessment.work,
                assessment.assessed_at,
                assessment.standard_person_minutes,
                assessment.effort_basis,
                assessment.feasibility_sha,
                assessment.feasibility_basis,
            )
            != (
                fact.team,
                fact.shift_id,
                fact.work,
                fact.decision_at,
                fact.standard_person_minutes,
                fact.effort_basis,
                fact.feasibility_sha,
                fact.feasibility_basis,
            )
            or assessment.end > goal.window.end
        ):
            raise ValueError("FEASIBILITY_REQUIRED")
        result = replace(result, crew=assessment.crew, start=assessment.start, end=assessment.end)
    elif (
        fact.feasibility_basis != "FEED"
        or fact.start
        or fact.end
        or fact.crew
        or expected_version is not None
    ):
        raise ValueError("FEASIBILITY_REQUIRED")
    prior = []
    for item in existing:
        if item.id == result.id:
            if replace(item, ingested_at=result.ingested_at) != result:
                raise ValueError("REVISION_CONTENT_CONFLICT")
            return item
        if item.goal_id == goal.id:
            prior.append(item)
    if expected_version is not None and (
        type(expected_version) is not int or len(prior) != expected_version
    ):
        raise ValueError("STALE_VERSION")
    if any(u.phase == fact.work for u in goal.units):
        raise ValueError("ALREADY_IN_GOAL")
    if any(a.work == fact.work for a in prior):
        raise ValueError("ALREADY_AMENDED")
    return result


def _observations(ctx, history, at):
    """Newer revocations can remove access. They never grant a missing source holding."""
    cut = ctx.snapshot.cutoff
    changes = defaultdict(list)
    for row in history.holdings:
        if cut < row.observed_at <= at:
            changes[row.person.id, row.cert_code].append(row)
    if changes:
        holdings = []
        for h in ctx.snapshot.sections["qualifications"].holdings:
            revoked = None
            intervals = list(h.revoked_windows)
            for event in sorted(
                changes.get((h.person, h.cert), ()), key=lambda e: (e.effective_at, e.observed_at, e.id)
            ):
                if event.event == "REVOKED":
                    revoked = revoked or event.effective_at
                elif revoked and event.effective_at > revoked:
                    intervals.append((revoked, event.effective_at))
                    revoked = None
            if h.revoked_at is not None:
                revoked = min(h.revoked_at, revoked or h.revoked_at)
            holdings.append(replace(h, revoked_at=revoked, revoked_windows=tuple(intervals)))
        base = ctx.eligibility
        ctx.eligibility = Eligibility(
            base.snapshot_id,
            base.policy_sha,
            HoldingIndex(holdings),
            base.requirements,
            base.team_demand,
        )
    latest = {}
    for row in history.attendance:
        if cut < row.observed_at <= at:
            key = row.shift_id, row.person.id
            old = latest.get(key)
            if old is None or (row.recorded_at, row.observed_at, row.id) > (
                old.recorded_at,
                old.observed_at,
                old.id,
            ):
                latest[key] = row
    return {k for k, v in latest.items() if not v.present}


class AdditionIndex:
    """Isolate the immutable duties and current pool from speculative additions."""

    def __init__(self, current: CurrentFacts, *, existing=(), history=None, authority_plan_id=None):
        from focus.performance.lifecycle import effective_events

        self.current = current
        self.authority_plan_id = authority_plan_id or current.plan_id
        self.ctx = ctx = EngineContext.from_snapshot(current.current, "EXECUTABLE")
        self.ledger = ctx.new_ledger()
        self.assigned = defaultdict(list)
        self.added = set()
        self.unresolved = set()
        self.history = history or ObservationHistory()
        self.original = {}
        self.unavailable = set()
        self.unavailable_jobs = set()
        # A command cannot retroactively adopt already-done work or turn
        # fresh adverse lifecycle evidence into permission to continue.
        for event in effective_events(self.history.events, as_of=current.at):
            if event.origin == "REPORTED" or event.observed_at <= current.current.cutoff:
                continue
            if event.kind in {
                "CANCELLED",
                "DETABBED",
                "TERMINAL_STATUS",
                "DISAPPEARED",
                "REOPENED",
            } or (event.verified and event.kind in {"COMPLETED", "PROGRESS"}):
                if event.work:
                    self.unavailable.add(event.work.id)
                elif event.job:
                    self.unavailable_jobs.add(event.job.id)
        self.absent = _observations(ctx, self.history, current.at)
        if self.absent:
            # Preserve existing cap and duty accounting. An absence can only
            # remove availability, never add headroom by changing the denominator.
            pools = dict(ctx.pools)
            for stable_id, pool in pools.items():
                members = pool.purpose_members["EXECUTABLE"]
                remaining = frozenset(p for p in members if (pool.shift_id, p) not in self.absent)
                if members != remaining:
                    pools[stable_id] = replace(
                        pool, purpose_members={**pool.purpose_members, "EXECUTABLE": remaining}
                    )
            ctx.pools = pools
        for a in current.plan.assignments:
            self.assigned[a.pool.team, a.shift_id, a.phase.id].append(a)
        # Rebuild travel around fixed planned duties. Both incoming and
        # outgoing transfers must still be possible for the full crew.
        for i, d in enumerate(current.plan.duties):
            if d.kind in ("TRAVEL", "CARRY_IN"):
                continue
            self._reserve(
                f"planned:{i}",
                (d.person.id,),
                d.shift_id,
                d.to_line,
                d.kind,
                ((to_minute(d.start), ceil_minute(d.end), bool(d.ot_minutes)),),
            )
        for a in existing:
            if a.decision_at > current.at:
                continue
            self.added.add((a.team, a.shift_id, a.work.id))
            if (
                a.feasibility_basis == "ASSIGNED_IN_ACCEPTED_PLAN"
                and (a.team, a.shift_id, a.work.id) in self.assigned
            ):
                continue
            if not (a.crew and a.start and a.end and a.shift_id in ctx.shifts):
                # An external assertion gives no named duty to subtract.
                self.unresolved.add((a.team, a.shift_id))
                continue
            left, right = to_minute(a.start), ceil_minute(a.end)
            segments = tuple(
                (max(left, l), min(right, r), False)
                for l, r in ctx.shifts[a.shift_id].regular_windows
                if left < r and right > l
            )
            self._reserve(a.id, a.crew, a.shift_id, a.work.job.line, "WORK", segments)

    def _reserve(self, ident, crew, shift_id, line, kind, segments):
        for person in crew:
            window = self.ctx.windows.get((person, shift_id))
            if not window:
                # Even a withdrawn worker's locked duty can cross shift boundaries.
                for start, end, _ in segments:
                    self.ledger.add_locked(ident, person, start, end, kind, line, shift_id, None)
                continue
            try:
                self.ledger.book(
                    ident + ":" + person, (person,), line, shift_id, window.pool_id, segments, kind
                )
            except LedgerError:
                self.unresolved.add((self.ctx.pools[window.pool_id].team, shift_id))
                for start, end, _ in segments:
                    self.ledger.add_locked(
                        ident, person, start, end, kind, line, shift_id, window.pool_id
                    )

    def available(self, shift, pool, person, role, start, end):
        if (shift.id, person) in self.absent:
            return False
        wf = self.current.current.sections["workforce"]
        mark = wf.attendance.get((shift.start_date, shift.number, person))
        return (
            person in self.ctx.pool_members(pool.id)
            and (person, shift.start_date, shift.number) not in wf.leave
            and (not mark or mark.present)
            and self.ctx.qualifies(person, role.bundle, start, end)
        )

    def original_phases(self, goal):
        if goal.id not in self.original:
            self.original[goal.id] = frozenset(unit.phase.id for unit in goal.units)
        return self.original[goal.id]


def assess_addition(
    current: CurrentFacts,
    team: str,
    shift_id: str,
    phase_id: str,
    *,
    goal: FrozenGoal | None,
    existing=(),
    plan_id=None,
    index: AdditionIndex | None = None,
) -> AdditionAssessment:
    """Test one whole phase. Only an actual observed release opens a predecessor gate."""
    snap = current.current
    at = current.at
    phase = current.phases.get(phase_id)
    if (
        not phase
        or phase.kind == "RELEASE"
        or not phase.role_demands
        or phase.role_demands[0].team != team
    ):
        raise ValueError("OUT_OF_SCOPE")
    authority = index.authority_plan_id if index is not None else current.plan_id
    goal_id = goal.id if goal and goal.plan_id == authority and goal.units else None

    def answer(code=None, *, basis=None, crew=(), start=None, end=None, evidence=()):
        return AdditionAssessment(
            authority,
            goal_id,
            snap.source_run_id,
            snap.scope,
            team,
            shift_id,
            phase.key,
            Fraction(phase.standard_person_minutes),
            standard_effort_basis(snap.policy),
            at,
            (code,) if code else (),
            basis,
            crew,
            start,
            end,
            tuple(evidence),
        )

    shift = current.shifts.get(shift_id)
    if not shift:
        return answer("BAD_SHIFT")
    if reason := _window(from_minute(shift.start), from_minute(shift.end), at):
        return answer(reason)
    if plan_id is not None and authority != plan_id or goal and goal.plan_id != authority:
        return answer("PLAN_NOT_OF_RECORD")
    if goal and (goal.team, goal.shift_id) != (team, shift_id):
        raise ValueError("OUT_OF_SCOPE")
    if goal and (
        phase.id in index.original_phases(goal)
        if index
        else any(unit.phase == phase.key for unit in goal.units)
    ):
        return answer("ALREADY_IN_GOAL")
    if (
        current.plan.purpose != "EXECUTABLE"
        or current.plan.snapshot_id != current.snapshot.id
        or current.snapshot.scope != snap.scope
    ):
        return answer("NOT_EXECUTABLE_CAPABILITY")
    if not current.snapshot.cutoff <= snap.cutoff <= at:
        return answer("SOURCE_CLOCK_MISMATCH")
    if at - snap.cutoff > current.max_age:
        return answer("SOURCE_STALE")
    if current.blockers:
        return answer(min(current.blockers))
    if phase.standard_person_minutes <= 0 or phase.elapsed_minutes <= 0:
        return answer("STANDARD_EFFORT_UNKNOWN")
    if index is None:
        index = AdditionIndex(current, existing=existing)
    if index.current is not current:
        raise ValueError("SOURCE_CLOCK_MISMATCH")
    key = team, shift_id, phase.id
    if key in index.added:
        return answer("ALREADY_AMENDED")
    if phase.id in index.unavailable or phase.job in index.unavailable_jobs:
        return answer("NOT_EXECUTABLE_CAPABILITY")
    ctx = index.ctx
    if ctx.calendar.eligible(phase.line, shift).status != "allowed":
        return answer("CALENDAR_NOT_WORKING")
    first = shift.next_open(max(ceil_minute(at), ctx.job_floor(phase.job)[0]))
    if first is None or not shift.valid_start(first):
        return answer("SHIFT_WINDOW_CLOSED")
    fit = shift.advance(first, phase.elapsed_minutes)
    if not fit:
        return answer("INSUFFICIENT_REMAINING_TIME")
    latest = ctx.job_latest(phase.job)
    if latest is not None and fit[0] > latest:
        return answer("CS_WINDOW_CLOSED")

    def check_release(start, end):
        blocked = _release(phase, from_minute(start), from_minute(end), current)
        if blocked:
            return answer(
                blocked.code,
                evidence=(e.dataset_id for e in blocked.evidence if hasattr(e, "dataset_id")),
            )

    if denied := check_release(first, fit[0]):
        return denied
    state = ctx.placeability(phase.job)
    if phase.status != "OPEN" or not state.placeable or state.conditional:
        return answer("NOT_EXECUTABLE_CAPABILITY")
    role = phase.role_demands[0]
    pool = ctx.pool_for(team, shift)
    if not pool or role.count <= 0 or not role.bundle or role.bundle.census == "unknown":
        return answer("CREW_UNAVAILABLE")
    if key in index.assigned:
        group = sorted(index.assigned[key], key=lambda a: a.segment)
        action = group[0]
        if action.id not in current.actions:
            return answer("NOT_EXECUTABLE_CAPABILITY")
        ruling = assess_action(action, current)
        if ruling.status != "allowed":
            return answer(ruling.code)
        crew = tuple(s.person.id for s in action.crew)
        left = max(action.start, from_minute(first))
        right = group[-1].end
        if (
            right > from_minute(shift.end)
            or right <= left
            or not all(
                index.available(shift, pool, p, role, ceil_minute(left), to_minute(right)) for p in crew
            )
        ):
            return answer("CREW_UNAVAILABLE")
        return answer(
            basis="ASSIGNED_IN_ACCEPTED_PLAN",
            crew=crew,
            start=left,
            end=right,
            evidence=tuple(a.id for a in group),
        )
    if phase.retained_crew_from:
        return answer("WAIT_DUTY_INFEASIBLE")
    if (team, shift_id) in index.unresolved:
        return answer("CREW_UNAVAILABLE")
    for start in _possible(ctx, index.ledger, phase, shift, pool.id, first, shift.cutoff_instant):
        fit = shift.advance(start, phase.elapsed_minutes)
        if not fit or latest is not None and fit[0] > latest:
            break
        end, segments = fit
        choice, _ = choose_crew(
            ctx,
            index.ledger,
            phase_id=phase.id,
            assignment_id=phase.id,
            line=phase.line,
            team=team,
            shift_id=shift.id,
            pool_id=pool.id,
            count=role.count,
            bundle=role.bundle,
            segments=segments,
        )
        if choice and all(index.available(shift, pool, p, role, start, end) for p in choice.crew):
            # A free crew can move the slot past a required same start or overlap.
            if start != first and (denied := check_release(start, end)):
                return denied
            return answer(
                basis="QUALIFIED_POOL_HEADROOM",
                crew=choice.crew,
                start=from_minute(start),
                end=from_minute(end),
                evidence=(pool.id,),
            )
    return answer("CREW_UNAVAILABLE")


def _current(services, source, original):
    from focus.performance.context import snapshot_for

    if original.source_run_id == source.run_id:
        snap = original
    else:
        evidence = services.repositories.sources.read_evidence(source.run_id)
        try:
            ident = "SNP-" + strict_loads(evidence.manifest)["snapshot"]["content_sha"]
        except (KeyError, TypeError, ValueError):
            raise SqlError("CURRENT_SOURCE_INVALID") from None
        snap = snapshot_for(services, ident)
    if source.run_id != snap.source_run_id or source.cutoff_utc != snap.cutoff:
        raise SqlError("CURRENT_SOURCE_INVALID")
    return snap


def current_addition(
    services, goal, phase_id, *, existing=(), now: datetime | None = None, history=None
):
    """Re-assess at the command instant, never authorize from a stale proposal."""
    from focus.performance.context import plan_inputs, registry_with_history
    from focus.performance.registry import load_registry

    if services.settings.role != "evaluator":
        raise SqlError("EVALUATOR_ROLE_REQUIRED")
    at = as_utc(now or services.clock.now())
    if reason := _window(goal.window.start, goal.window.end, at):
        raise ValueError(reason)
    if history is None:
        registry, history = registry_with_history(services, at)
    else:
        registry = load_registry(services, at)
    if registry.goal_of_record(goal.team, goal.shift_id) != goal:
        raise ValueError("PLAN_NOT_OF_RECORD")
    scope = services.settings.scope_key
    source = services.repositories.sources.head(scope)
    if not source:
        raise SqlError("SOURCE_HEAD_REQUIRED")
    head = services.repositories.plans.head(scope, "EXECUTABLE")
    if not head:
        raise SqlError("PLAN_NOT_OF_RECORD")
    base, original = plan_inputs(services, goal.plan_id)
    snap = _current(services, source, original)
    # The active plan may already dispatch this phase. Its duties consume the
    # spare capacity, while the historical plan remains the goal authority.
    if head.plan_id != goal.plan_id:
        base, original = plan_inputs(services, head.plan_id)
    facts = CurrentFacts(
        head.plan_id,
        base,
        original,
        snap,
        at,
        targets=[
            a.id for a in base.assignments if (a.pool.team, a.shift_id) == (goal.team, goal.shift_id)
        ],
    )
    index = AdditionIndex(
        facts, existing=existing or history.amendments, history=history, authority_plan_id=goal.plan_id
    )
    result = assess_addition(facts, goal.team, goal.shift_id, phase_id, goal=goal, index=index)
    if services.repositories.sources.head(scope) != source:
        raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
    if services.repositories.plans.head(scope, "EXECUTABLE") != head:
        raise SqlError("PLAN_HEAD_MOVED")
    return result


def dispatch_proposals(services, current: CurrentFacts, head, source):
    """Assess only authorized target teams in their open shift. Record both outcomes."""
    from focus.performance.context import registry_with_history

    if services.settings.role != "app":
        raise SqlError("APP_ROLE_REQUIRED")
    active = [
        (team, shift_id)
        for team, shift_id in current.teams
        if (shift := current.shifts.get(shift_id)) and shift.start <= to_minute(current.at) < shift.end
    ]
    if not active:
        return
    registry, history = registry_with_history(services, current.at)
    store = AdditionStore(services.repositories.plans.store, services.settings.scope_key)
    indexes = {}
    for team, shift_id in active:
        goal = registry.goal_of_record(team, shift_id)
        if not goal:
            continue
        # A later executable plan is a proposal for this shift. Bind ADP to
        # the actual obligation plan while checking the latest dispatch crew.
        if goal.plan_id not in indexes:
            indexes[goal.plan_id] = AdditionIndex(
                current, existing=history.amendments, history=history, authority_plan_id=goal.plan_id
            )
        index = indexes[goal.plan_id]
        original = index.original_phases(goal)
        rows = []
        for phase in current.phases.values():
            if (
                phase.id in original
                or (team, shift_id, phase.id) in index.added
                or not phase.role_demands
                or phase.status != "OPEN"
                or phase.role_demands[0].team != team
                or phase.standard_person_minutes <= 0
            ):
                continue
            rows.append(assess_addition(current, team, shift_id, phase.id, goal=goal, index=index))
        store.record(rows, head, source)
