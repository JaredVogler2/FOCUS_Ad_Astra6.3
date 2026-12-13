"""Join accepted, historical plan facts to physical evidence for team recognition.

The caller resolves the exact signed candidate, snapshot and as-of registry. A
published slot alone proves neither physical completion nor downstream release.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import timedelta

from focus.analytics.progression import skill_steward_max_holders
from focus.contracts.planning import CommitmentResult
from focus.data.qualifications import bundle_id, inspector_groups
from focus.eligibility import Eligibility, HoldingIndex, qualification_sha
from focus.performance import lifecycle
from focus.timebase import as_utc, ceil_minute, to_minute


def _completed_units(credits):
    """Only the final attestation can remove a hard finish gate.

    One attestation may earn several segments. Anchor the release on the last
    segment it earned. Earlier progress, reported work and off-plan output do
    not produce a release award.
    """
    winners = {}
    for key, groups in credits.by_phase.items():
        state = credits.phases.get(key)
        if state is None or state.completed_at is None:
            continue
        final = state.verified_completions[-1]
        unit = max(
            (u for units in groups.values() for u in units if credits.earned.get(u.id) is final),
            key=lambda u: u.segment or 0,
            default=None,
        )
        if unit:
            winners[key] = unit.id
    return winners


def _last(gates):
    """Return the binding instant, withholding attribution for simultaneous gates."""
    latest = winner = None
    for instant, owner in gates:
        if instant is None:
            return None, None
        if latest is None or instant > latest:
            latest, winner = instant, owner
        elif instant == latest and winner != owner:
            winner = None
    return latest, winner


def _unlocks(registry, history, snapshot, as_of, phases):
    graph = snapshot.sections["graph"]
    credits = lifecycle.credit_completions(
        registry, history.events, as_of=as_of, known_phases=(p.key for p in phases.values())
    )
    units = _completed_units(credits)
    if not units:
        return {}

    starts = {}
    for interval in lifecycle.effective_intervals(history.intervals, as_of=as_of):
        starts.setdefault(interval.work, interval.start)
    finished = {}
    verified_jobs = set()
    unavailable = set()
    first_activity = {}
    for phase in phases.values():
        state = credits.phases.get(phase.key)
        if state:
            if state.withdrawn or state.disposition_unknown:
                unavailable.add(phase.job)
            if phase.kind != "RELEASE" and state.completed_at:
                finished[phase.id] = state.completed_at
                verified_jobs.add(phase.job)
            for event in state.events:
                if event.origin == "SOURCE" and (
                    event.kind in {"STARTED", "SEQUENCE_VIOLATION"}
                    or (event.kind in {"PROGRESS", "COMPLETED"} and event.verified)
                ):
                    starts[phase.key] = min(starts.get(phase.key, as_of), event.effective_at)
        if phase.actual_start is not None and phase.actual_start <= as_of:
            starts[phase.key] = min(starts.get(phase.key, as_of), phase.actual_start)
        if phase.key in starts:
            first_activity[phase.job] = min(first_activity.get(phase.job, as_of), starts[phase.key])
        if phase.status == "COMPLETE":
            unavailable.add(phase.job)
            if not state and phase.actual_end is not None and phase.actual_end <= as_of:
                finished[phase.id] = phase.actual_end

    # Collapse only AND leaves, never infer a QA buyoff from production labor.
    # Release phases are zero-duration graph nodes and have no earning unit.
    leaves = defaultdict(list)
    for edge in graph.edges:
        if edge.hard and edge.rule == "AND_RELEASE":
            pred, succ = phases[edge.pred], phases[edge.succ]
            if pred.job != succ.job:
                raise ValueError("INVALID_RELEASE_GATE")
            # Most future work has no physical completions. Allocate a gate
            # list only when at least one phase has verified finish evidence.
            if succ.job in verified_jobs:
                leaves[succ.id].append((finished.get(pred.id), units.get(pred.key)))
    winners = {}
    for pid, gates in leaves.items():
        when, uid = _last(gates)
        if when:
            finished[pid] = when
            if uid:
                winners[pid] = uid
    if not winners:
        return {}

    # Only retain incoming gates for successors of an actual planned release.
    # A distinct hard gate with missing evidence blocks attribution entirely.
    targets = {
        phases[e.succ].job for e in graph.edges if e.hard and e.pred in winners and e.type == "FS"
    } - unavailable
    materials = {m.id: m for m in graph.release_milestones}
    gates = defaultdict(list)
    for edge in graph.edges:
        if not edge.hard:
            continue
        succ = phases[edge.succ]
        if succ.job not in targets:
            continue
        pred = phases.get(edge.pred)
        owner = at = None
        if edge.rule == "PART_RELEASE":
            part = materials.get(edge.pred)
            if part and part.status == "CONFIRMED" and part.line == succ.line:
                at = part.ready_at
        elif pred:
            if pred.line != succ.line:
                raise ValueError("CROSS_AIRCRAFT_PRECEDENCE")
            if pred.job == succ.job:
                continue
            if edge.type in {"FS", "FF"}:
                at = finished.get(pred.id)
                if edge.type == "FS" and pred.id in winners:
                    owner = pred.id
            elif edge.type in {"SS", "SF"}:
                at = starts.get(pred.key)
            # Overlap rules are not finish evidence. Unknown stays unknown.
        if at and edge.lag_minutes:
            at += timedelta(minutes=edge.lag_minutes)
        gates[succ.job].append((at, owner))

    jobs = defaultdict(set)
    for job, requirements in gates.items():
        when, owner = _last(requirements)
        census = snapshot.job_facts.get(job)
        started = first_activity.get(job, as_of)
        if census and census.actual_start:
            started = min(started, census.actual_start)
        if owner and when <= as_of and when <= started:
            jobs[owner].add(job)
    return {
        winners[pid]: (pid, snapshot.id, tuple(sorted(downstream))) for pid, downstream in jobs.items()
    }


def _defended(candidate):
    """Mirror validation's commitments_defended count.

    MOVED lost its protected slot. DEFERRED and UNSAFE have no new assignment.
    Only KEPT and CREW_CHANGED can be eligible defended original units.
    """
    links = {}
    for row in candidate.commitment_results:
        result = CommitmentResult(**row) if isinstance(row, Mapping) else row
        if result.outcome in {"KEPT", "CREW_CHANGED"} and result.new_assignment_id:
            links[result.new_assignment_id] = result
    return links


def _scarce(snapshot, threshold):
    """Count eligible holders in the executable pool for the entire booking."""
    facts = snapshot.sections["qualifications"]
    authority = Eligibility(
        snapshot.id, snapshot.policy.semantic_sha, HoldingIndex(facts.holdings), facts.requirements, {}
    )
    book = snapshot.sections["pools"].book
    pools = {p.key: p for p in book.pool_rows}
    people = snapshot.sections["workforce"].people

    def staffed(phase, group):
        first = group[0]
        pool = pools.get(first.pool)
        if not pool or pool.synthetic or pool.unknown_availability or pool.shift_id != first.shift_id:
            return False
        (role,) = phase.role_demands
        if (
            role.team != pool.team
            or role.count != len(first.crew)
            or not role.bundle
            or role.bundle.census == "unknown"
        ):
            return False
        start, end = to_minute(first.start), ceil_minute(group[-1].end)
        holders = authority.rare_holders(
            pool.purpose_members["EXECUTABLE"], role.bundle, (start, end), threshold
        )
        if not holders:
            return False
        source = (
            facts.requirements[phase.job].bundle_id
            if role.role == "MECHANIC"
            else bundle_id("QA_POLICY", inspector_groups(facts.inspector))
        )
        for seat in first.crew:
            person = seat.person.id
            member = book.member(pool.id, person)
            if (
                person not in people
                or person not in holders
                or seat.role != role.role
                or not member
                or not member.executable
                or member.availability_id != seat.availability_id
            ):
                return False
            evidence = authority.evidence(person, role.bundle, start, end)
            decision = authority.check_bundle(person, role.bundle, start, end)
            if seat.qualification_sha != qualification_sha(
                person, source, start, end, evidence, decision.code
            ):
                return False
        return True

    return staffed


def _assignments(registry, candidate, snapshot, phases):
    # Ignore the through-delivery tail outside the signed obligations. Amendments
    # have no accepted assignment or incumbent link in the frozen plan.
    originals = {}
    for plan in registry.finalized_executable:
        if (plan.snapshot_id, plan.source_run_id) != (snapshot.id, snapshot.source_run_id):
            continue
        for goal in plan.goals:
            if registry.is_of_record(goal):
                for unit in goal.units:
                    originals.setdefault(unit.phase, {})[unit.segment] = (
                        unit.id,
                        goal.team,
                        goal.shift_id,
                    )
    groups = defaultdict(list)
    for a in candidate.assignments:
        if a.phase in originals:
            groups[a.phase].append(a)
    defended = _defended(candidate)
    staffed = _scarce(snapshot, skill_steward_max_holders(registry.policy))
    scarce, kept = set(), {}
    for key, group in groups.items():
        group.sort(key=lambda a: a.segment)
        first = group[0]
        if any(
            a.purpose != "EXECUTABLE"
            or a.crew != first.crew
            or a.pool != first.pool
            or a.shift_id != first.shift_id
            or a.segment != i
            for i, a in enumerate(group, 1)
        ):
            continue
        rows = originals[key]
        ids = []
        for a in group:
            row = rows.get(a.segment if len(group) > 1 else None)
            if row and row[1:] == (a.pool.team, a.shift_id):
                ids.append(row[0])
        if len(ids) != len(group):
            continue
        phase = phases[key.id]
        if staffed(phase, group):
            scarce.update(ids)
        result = defended.get(first.id)
        if result and (result.phase, result.job) == (phase.id, phase.job):
            kept.update(dict.fromkeys(ids, result.incumbent_assignment_id))
    return kept, scarce


def prepare_inputs(registry, events, candidate, snapshot, as_of):
    """Build once per accepted plan and knowledge cut, then project by goal."""
    as_of = as_utc(as_of)
    if candidate.purpose != "EXECUTABLE" or candidate.snapshot_id != snapshot.id:
        raise ValueError("ACCEPTED_PLAN_MISMATCH")
    phases = {p.id: p for p in snapshot.sections["phases"]}
    unlocks = _unlocks(registry, events, snapshot, as_of, phases)
    kept, scarce = _assignments(registry, candidate, snapshot, phases)
    admitted = snapshot.id, snapshot.source_run_id

    def for_goal(goal):
        plan = registry.plans.get(goal.plan_id)
        if (
            not plan
            or plan.finalized_at_utc > as_of
            or (plan.snapshot_id, plan.source_run_id) != admitted
            or not registry.is_of_record(goal)
            or goal.grading_policy_id != registry.policy.policy_id
        ):
            raise ValueError("PLAN_NOT_OF_RECORD")
        units = registry.units_for(goal)
        protected = {u.id: kept[u.id] for u in goal.units if u.id in kept}
        return {
            "unlocks": {u.id: unlocks[u.id] for u in units if u.id in unlocks},
            "kept": protected,
            "eligible": frozenset(protected),
            "scarce": frozenset(u.id for u in goal.units if u.id in scarce),
        }

    return for_goal


def inputs(registry, events, candidate, snapshot, goal, as_of):
    return prepare_inputs(registry, events, candidate, snapshot, as_of)(goal)
