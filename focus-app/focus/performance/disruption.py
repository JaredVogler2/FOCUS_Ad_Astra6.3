"""Evaluate evidence against frozen obligations. Separate source-confirmed blockers from reports."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from hashlib import sha256
from typing import TYPE_CHECKING

from focus.codec import content_sha256
from focus.contracts.events import DisruptionClaim, ExcusalDecision
from focus.contracts.planning import CandidatePlan, EarningUnit, FrozenGoal
from focus.ids import digest_id
from focus.policy import Policy

if TYPE_CHECKING:
    from focus.data.observation_store import ObservationHistory
    from focus.data.snapshot_builder import Snapshot

TAXONOMY = frozenset(
    {
        "LATE_PART",
        "CROSS_TEAM_PREDECESSOR",
        "SAME_TEAM_PREDECESSOR",
        "CAPACITY_SHORTAGE",
        "SKILL_SHORTAGE",
        "DURATION_OVERRUN",
        "REWORK_INJECTION",
        "PLAN_CHURN",
    }
)
NOMINALLY_EXCUSABLE = frozenset(
    {
        "LATE_PART",
        "CROSS_TEAM_PREDECESSOR",
        "CAPACITY_SHORTAGE",
        "SKILL_SHORTAGE",
        "REWORK_INJECTION",
    }
)
_NOTES = {"SAME_TEAM_PREDECESSOR", "DURATION_OVERRUN"}
_PREDECESSORS = {"SAME_TEAM_PREDECESSOR", "CROSS_TEAM_PREDECESSOR"}


def automatic_relief_enabled(policy: Policy) -> bool:
    """The original bundle keeps its independent review workflow."""
    return (
        "disruption.relief_mode" in policy.values
        and policy.str("disruption.relief_mode") == "VERIFIED_BLOCKERS"
    )


# A-95. A claim describes evidence, never a blanket allowance for the shift.
_VERIFIABLE = {
    "CAPACITY_SHORTAGE": "ATTENDANCE:",
    "SKILL_SHORTAGE": "HOLDING:",
    "SAME_TEAM_PREDECESSOR": "PREDECESSOR:",
    "CROSS_TEAM_PREDECESSOR": "PREDECESSOR:",
    "LATE_PART": "ETRAC_CORRECTION:",
    "PLAN_CHURN": "EVENT:",
}


def automatic_links(goal, claims, unit_facts, run):
    """Bind distinct verified causes to missed obligations at a sealed observation cut.

    Only collection derives AUTO records. Manual evidence, forecasts, generic
    rework on the same shift and labor overruns cannot excuse unrelated misses.
    """
    if run is None:
        return ()
    deadline = (goal.ot_window or goal.window).end
    usable = {
        r.feed
        for r in run.receipts
        if r.complete
        and (not r.quarantined or r.feed == "lifecycle_events")
        and r.status in ("ROWS", "CERTIFIED_EMPTY")
        and r.covered_through_utc
        and r.covered_through_utc >= deadline
    }
    if "lifecycle_events" not in usable:
        return ()
    missed = {u for u, f in _facts(goal, unit_facts).items() if f.status == "MISSED"}
    # A rejected lifecycle row can mask a predecessor finish. It cannot
    # invalidate an independent positive attendance or certification event.
    clean = {r.feed for r in run.receipts if r.feed in usable and not r.quarantined}
    required = {"CAPACITY_SHORTAGE": "attendance_evidence", "SKILL_SHORTAGE": "holding_evidence"}
    links = set()
    for c in effective_claims(claims, as_of=run.as_of):
        prefix = _VERIFIABLE.get(c.cause)
        if (
            not prefix
            or c.attribution != "AUTO"
            or c.reported_by != "FOCUS_AUTO"
            or c.goal_id != goal.id
            or c.goal_team != goal.team
            or c.status != ("PROPOSED" if c.cause == "SAME_TEAM_PREDECESSOR" else "SUBMITTED")
            or not c.source_key
            or not c.source_key.startswith("AUTO:")
            or c.id != digest_id("CLM", (run.scope, c.source_key, c.source_revision))
            or required.get(c.cause, "lifecycle_events") not in clean
            or not any(ref.startswith(prefix) and len(ref) > len(prefix) for ref in c.evidence)
        ):
            continue
        links.update((u, c.id) for u in c.units if u in missed)
    return tuple(sorted(links))


def _corrected_etracs(snapshot, current):
    """Require a before/after reassignment, same aircraft, record and part."""
    before, after = (s.sections.get("parts") for s in (snapshot, current))
    if not before or not after or current.cutoff <= snapshot.cutoff:
        return {}
    prior = {(s.line, s.record_id): s for s in before.shortages}
    corrected = {}
    for row in after.shortages:
        old = prior.get((row.line, row.record_id))
        if (
            old
            and old.used_on_job
            and row.used_on_job
            and old.used_on_job != row.used_on_job
            and row.item_number
            and old.item_number == row.item_number
            and row.release_id
            and old.release_id == row.release_id
        ):
            # A shared root that was already constrained has no new obstruction.
            corrected[row.release_id] = frozenset(row.scope_keys).difference(old.scope_keys)
    return corrected


def taxonomy_errors(policy: Policy) -> tuple[str, ...]:
    """Do not let a policy override the eight causes or the review safeguards."""
    for values, required in (
        (policy.seq("disruption.causes"), TAXONOMY),
        (policy.seq("disruption.nominally_excusable"), NOMINALLY_EXCUSABLE),
        (policy.seq("disruption.notes_required"), _NOTES),
        (policy.seq("disruption.separate_review"), {"PLAN_CHURN"}),
        (policy.seq("disruption.reviewer_roles"), {"excusal_decider"}),
    ):
        if len(values) != len(required) or set(values) != required:
            return ("POLICY_TAXONOMY_MISMATCH",)
    if (
        policy.bool("disruption.self_review_allowed")
        or policy.str("disruption.overrun_auto_excuse") != "NEVER"
        or policy.int("disruption.notes_min_chars") < 10
    ):
        return ("POLICY_TAXONOMY_MISMATCH",)
    return ()


def _require_policy(policy):
    if errors := taxonomy_errors(policy):
        raise ValueError(errors[0])


def _effective(rows, as_of):
    by_id = {}
    for row in rows:
        instant = row.reported_at if isinstance(row, DisruptionClaim) else row.decided_at
        if as_of is not None and any(
            t is not None and t > as_of for t in (instant, row.observed_at, row.ingested_at)
        ):
            continue
        by_id[row.id] = row
    superseded = {row.supersedes for row in by_id.values() if row.supersedes}
    return tuple(by_id[key] for key in sorted(by_id.keys() - superseded))


def effective_claims(claims, *, as_of=None) -> tuple[DisruptionClaim, ...]:
    """Include withdrawal heads so callers can see the correction, never the withdrawn claim."""
    return _effective(claims, as_of)


def effective_decisions(decisions, *, as_of=None) -> tuple[ExcusalDecision, ...]:
    return _effective(decisions, as_of)


def _units(goal, amendments):
    units = {unit.id: unit for unit in goal.units}
    for row in amendments:
        if isinstance(row, EarningUnit):
            if row.id == digest_id("UNIT", (goal.id, row.phase.id, "AMENDMENT")):
                units.setdefault(row.id, row)
        elif row.goal_id == goal.id:
            from focus.performance.amendments import amendment_unit

            added = amendment_unit(goal.id, row.work, row.standard_person_minutes)
            units.setdefault(added.id, added)
    return units


def _facts(goal, facts):
    rows = facts.values() if isinstance(facts, Mapping) else facts
    return {f.unit_id: f for f in rows if f.goal_id == goal.id}


def _resolve_units(goal, refs, amendments):
    units = _units(goal, amendments)
    phases = defaultdict(list)
    for unit in units.values():
        phases[unit.phase].append(unit)
    picked = set()
    for ref in refs:
        selected = {u.id for u in phases[ref.phase] if ref.segment is None or u.segment == ref.segment}
        if not selected:
            raise ValueError("UNIT_NOT_IN_GOAL")
        picked.update(selected)
    return tuple(sorted(picked))


def _source_id(rows, key, otherwise):
    if key is None:
        return None
    # A feed references a producer key. An automatic claim can also be
    # addressed by the exact revision id displayed in the review queue.
    found = {row.id for row in rows if row.id == key or row.source_key == key}
    if len(found) != 1:
        raise ValueError(otherwise)
    return found.pop()


def claim_from_fact(fact, goal: FrozenGoal, *, claims=(), amendments=()) -> DisruptionClaim:
    if (fact.team, fact.shift_id) != (goal.team, goal.shift_id):
        raise ValueError("GOAL_NOT_FOUND")
    if fact.status not in ("SUBMITTED", "WITHDRAWN"):
        raise ValueError("BAD_CLAIM_STATUS")
    return DisruptionClaim(
        id=fact.id,
        goal_id=goal.id,
        units=_resolve_units(goal, fact.work_refs, amendments),
        cause=fact.cause,
        status=fact.status,
        attribution="MANUAL",
        origin_team=fact.origin_team,
        executing_team=fact.executing_team,
        notes=fact.notes,
        reported_by=fact.reported_by,
        reported_at=fact.reported_at,
        evidence=fact.evidence_shas,
        supersedes=_source_id(claims, fact.supersedes_key, "SUPERSEDED_CLAIM_NOT_FOUND"),
        source_key=fact.source_key,
        source_revision="",
        observed_at=fact.observed_at,
        ingested_at=fact.ingested_at,
        goal_team=goal.team,
    )


def decision_from_fact(
    fact, goal: FrozenGoal, *, claims, decisions=(), amendments=()
) -> ExcusalDecision:
    if (fact.team, fact.shift_id) != (goal.team, goal.shift_id):
        raise ValueError("GOAL_NOT_FOUND")
    claim_ids = tuple(_source_id(claims, key, "CLAIMS_ACROSS_GOALS") for key in fact.claim_keys)
    churn = any(c.id in claim_ids and c.cause == "PLAN_CHURN" for c in claims)
    track = fact.review_track or ("PLAN_CHURN" if churn else "STANDARD")
    if track not in ("STANDARD", "PLAN_CHURN"):
        raise ValueError("PLAN_CHURN_SEPARATE_REVIEW")
    if fact.authority_role != "excusal_decider":
        raise ValueError("AUTHORITY_NOT_REVIEWER")
    if fact.decision not in ("APPROVED", "PENDING", "REJECTED"):
        raise ValueError("BAD_DECISION")
    if bool(fact.approved_work_refs) != (fact.decision == "APPROVED"):
        raise ValueError("APPROVAL_UNITS_INVALID")
    return ExcusalDecision(
        id=fact.id,
        goal_id=goal.id,
        claim_ids=claim_ids,
        approved_units=_resolve_units(goal, fact.approved_work_refs, amendments),
        decision=fact.decision,
        review_track=track,
        authority=fact.authority,
        authority_role=fact.authority_role,
        decided_at=fact.decision_at,
        supersedes=_source_id(decisions, fact.supersedes_key, "SUPERSEDED_DECISION_NOT_FOUND"),
        reason=fact.reason,
        source_key=fact.source_key,
        source_revision="",
        observed_at=fact.observed_at,
        ingested_at=fact.ingested_at,
    )


def _check_units(refs, units, facts):
    if not set(refs) <= units.keys() or len(set(refs)) != len(refs):
        raise ValueError("UNIT_NOT_IN_GOAL")
    if any(facts[u].status in ("EARNED", "DONE_BEFORE_SHIFT") for u in refs if u in facts):
        raise ValueError("UNIT_ALREADY_EARNED")


def _classification_origins(snapshot):
    if snapshot is None:
        return
    graph = snapshot.sections["graph"]
    for link in graph.rework_links:
        ref = graph.classification_refs.get(link.child_job)
        if link.defect_origin_team and ref and ref.strip() and link.link_status == "LINKED":
            yield link.child_job, (link.defect_origin_team, sha256(ref.encode()).hexdigest())


def _verify_origin(claim, defects, snapshot):
    if claim.cause != "REWORK_INJECTION" or claim.origin_team is None:
        return
    for row in defects:
        if row.origin_team != claim.origin_team or not row.evidence_sha:
            continue
        if row.observed_at > (claim.observed_at or claim.reported_at):
            continue
        if set(claim.evidence).intersection(
            (row.evidence_sha, "DEFECT:" + row.evidence_sha, "DEFECT:" + row.id)
        ):
            return
    for _, (team, ref) in _classification_origins(snapshot):
        if team == claim.origin_team and {ref, "DEFECT:" + ref}.intersection(claim.evidence):
            return
    raise ValueError("ORIGIN_TEAM_UNEVIDENCED")


def _predecessor(claim, goal, units, job, lines, teams):
    if not job or not lines or job not in lines or not teams or job not in teams:
        raise ValueError("PREDECESSOR_REQUIRED")
    if any(units[u].job.line != lines[job] or units[u].job.id == job for u in claim.units):
        raise ValueError("PREDECESSOR_NOT_ON_AIRCRAFT")
    if teams[job] != (claim.origin_team or goal.team):
        raise ValueError("ORIGIN_TEAM_UNEVIDENCED")
    return replace(claim, evidence=tuple(dict.fromkeys((*claim.evidence, "PREDECESSOR:" + job))))


def _replay(fact, history):
    """Preserve the original ingestion clock and the result of first admission.

    A later completion or a withdrawn claim cannot invalidate a *historical*
    receipt. Only ingestion time and server-derived decision markings may be
    absent from an otherwise identical producer replay.
    """
    for stored in history:
        if stored.id != fact.id:
            continue
        submitted = replace(fact, ingested_at=stored.ingested_at)
        if isinstance(fact, ExcusalDecision) and not fact.unit_claims and not fact.is_exception:
            submitted = replace(
                submitted, unit_claims=stored.unit_claims, is_exception=stored.is_exception
            )
        if stored != submitted:
            raise ValueError("REVISION_CONTENT_CONFLICT")
        return stored
    return None


def check_claim_support(cause, notes, evidence, policy):
    """Minimum support for a submission, shared by the web and final evaluator."""
    if cause in _NOTES:
        if len((notes or "").strip()) < policy.int("disruption.notes_min_chars"):
            raise ValueError("NOTES_REQUIRED")
    elif not evidence or not all(e.strip() for e in evidence):
        raise ValueError("EVIDENCE_REQUIRED")


def admit_claim(
    claim: DisruptionClaim,
    goal: FrozenGoal,
    policy: Policy,
    *,
    claims=(),
    unit_facts=(),
    defects=(),
    amendments=(),
    predecessor_job_id=None,
    predecessor_lines=None,
    predecessor_teams=None,
    snapshot=None,
) -> DisruptionClaim:
    _require_policy(policy)
    if claim.goal_id != goal.id or claim.goal_team not in (None, goal.team):
        raise ValueError("GOAL_NOT_FOUND")
    units = _units(goal, amendments)
    claim = replace(claim, goal_team=goal.team)
    if (
        claim.status == "SUBMITTED"
        and claim.cause in _PREDECESSORS
        and any(x is not None for x in (predecessor_job_id, predecessor_lines, predecessor_teams))
    ):
        _check_units(claim.units, units, {})
        claim = _predecessor(
            claim, goal, units, predecessor_job_id, predecessor_lines, predecessor_teams
        )
    if stored := _replay(claim, claims):
        return stored
    if claim.cause not in TAXONOMY:
        raise ValueError("BAD_CAUSE")
    if not claim.units:
        raise ValueError("CLAIM_UNITS_REQUIRED")
    if claim.status == "WITHDRAWN" and claim.supersedes is None:
        raise ValueError("SUPERSEDES_REQUIRED")
    if claim.supersedes:
        prior = next((c for c in claims if c.id == claim.supersedes and c.goal_id == goal.id), None)
        if prior is None or prior.id == claim.id or prior.reported_at > claim.reported_at:
            raise ValueError("SUPERSEDED_CLAIM_NOT_FOUND")
        if (
            automatic_relief_enabled(policy)
            and prior.attribution == "AUTO"
            and claim.attribution != "AUTO"
        ):
            raise ValueError("AUTOMATIC_CLAIM_IMMUTABLE")
        if any(c.supersedes == prior.id and c.id != claim.id for c in claims):
            raise ValueError("CLAIM_NOT_EFFECTIVE")
    facts = {} if claim.status == "WITHDRAWN" else _facts(goal, unit_facts)
    _check_units(claim.units, units, facts)
    if claim.cause == "SAME_TEAM_PREDECESSOR" and claim.origin_team not in (None, goal.team):
        raise ValueError("ORIGIN_TEAM_UNEVIDENCED")
    if claim.status == "SUBMITTED":
        if claim.cause == "CROSS_TEAM_PREDECESSOR" and (
            not claim.origin_team
            or not claim.origin_team.strip()
            or claim.origin_team in (goal.team, "?")
        ):
            raise ValueError("ORIGIN_TEAM_UNEVIDENCED")
        check_claim_support(claim.cause, claim.notes, claim.evidence, policy)
        _verify_origin(claim, defects, snapshot)
    return claim


def admit_decision(
    decision: ExcusalDecision,
    goal: FrozenGoal,
    policy: Policy,
    *,
    claims,
    decisions=(),
    unit_facts=(),
    amendments=(),
    reviewer_granted=None,
) -> ExcusalDecision:
    _require_policy(policy)
    if (
        decision.authority_role != "excusal_decider"
        or reviewer_granted is False
        or (policy.mode != "fixture" and reviewer_granted is not True)
    ):
        raise ValueError("AUTHORITY_NOT_REVIEWER")
    if decision.goal_id != goal.id or not decision.claim_ids:
        raise ValueError("CLAIMS_ACROSS_GOALS")
    by_id = {c.id: c for c in claims if c.goal_id == goal.id}
    if not set(decision.claim_ids) <= by_id.keys() or len(set(decision.claim_ids)) != len(
        decision.claim_ids
    ):
        raise ValueError("CLAIMS_ACROSS_GOALS")
    reviewed = [by_id[k] for k in decision.claim_ids]
    if any(c.reported_by == decision.authority for c in reviewed):
        raise ValueError("SELF_REVIEW")
    if stored := _replay(decision, decisions):
        return stored
    live = {c.id for c in effective_claims(claims) if c.status == "SUBMITTED"}
    if not set(decision.claim_ids) <= live or any(
        c.reported_at > decision.decided_at for c in reviewed
    ):
        raise ValueError("CLAIM_NOT_EFFECTIVE")
    if any((c.cause == "PLAN_CHURN") != (decision.review_track == "PLAN_CHURN") for c in reviewed):
        raise ValueError("PLAN_CHURN_SEPARATE_REVIEW")
    if bool(decision.approved_units) != (decision.decision == "APPROVED"):
        raise ValueError("APPROVAL_UNITS_INVALID")
    if decision.supersedes:
        if not any(
            d.id == decision.supersedes
            and d.goal_id == goal.id
            and d.decided_at <= decision.decided_at
            and d.id != decision.id
            for d in decisions
        ):
            raise ValueError("SUPERSEDED_DECISION_NOT_FOUND")
        if any(d.supersedes == decision.supersedes and d.id != decision.id for d in decisions):
            raise ValueError("DECISION_ALREADY_SUPERSEDED")
    _check_units(decision.approved_units, _units(goal, amendments), _facts(goal, unit_facts))
    # Persist exactly one causal link per unit. An approval of an exception
    # cannot be disguised by citing an unrelated nominally excusable claim.
    requested = dict(decision.unit_claims)
    remaining = set(decision.approved_units)
    if requested and (requested.keys() != remaining or len(requested) != len(decision.unit_claims)):
        raise ValueError("UNIT_NOT_IN_REVIEWED_CLAIMS")
    # Visit each reviewed membership at most once. Preserve the first claim in
    # review order unless the reviewer explicitly linked a different one.
    links = {}
    exception = False
    for claim in reviewed:
        if not remaining:
            break
        for unit in claim.units:
            if unit in remaining and requested.get(unit, claim.id) == claim.id:
                links[unit] = claim.id
                remaining.remove(unit)
                exception |= claim.cause not in NOMINALLY_EXCUSABLE
    if remaining:
        raise ValueError("UNIT_NOT_IN_REVIEWED_CLAIMS")
    minimum = (
        policy.int("disruption.notes_min_chars") if exception or decision.decision == "REJECTED" else 1
    )
    if len((decision.reason or "").strip()) < minimum:
        raise ValueError("REASON_REQUIRED")
    return replace(decision, is_exception=exception, unit_claims=tuple(sorted(links.items())))


def approved_units(goal, decisions, claims, unit_facts, *, as_of=None) -> frozenset[str]:
    """Return distinct missed unit IDs. Frozen effort is counted once per ID."""
    missed = {u for u, f in _facts(goal, unit_facts).items() if f.status == "MISSED"}
    submitted = {
        c.id: c
        for c in effective_claims(claims, as_of=as_of)
        if c.goal_id == goal.id and c.status == "SUBMITTED"
    }
    relief = set()
    members = {}
    for d in effective_decisions(decisions, as_of=as_of):
        if d.goal_id != goal.id or d.decision != "APPROVED" or not d.unit_claims:
            continue
        approved = set(d.approved_units)
        reviewed = set(d.claim_ids)
        for unit, claim in d.unit_claims:
            cause = submitted.get(claim)
            if (
                cause
                and unit in missed
                and unit in approved
                and claim in reviewed
                and cause.reported_by != d.authority
            ):
                if claim not in members:
                    members[claim] = set(cause.units)
                if unit in members[claim]:
                    relief.add(unit)
    return frozenset(relief)


def explained_units(goal, claims, *, as_of=None) -> frozenset[str]:
    return frozenset(
        unit
        for c in effective_claims(claims, as_of=as_of)
        if c.goal_id == goal.id and c.status != "WITHDRAWN"
        for unit in c.units
    )


def culpable_blockers(phase_id, incoming, phases, *, start, end, satisfied, late_parts=()):
    """Walk hard edges inside one aircraft, passing release gates back to actual work.

    `satisfied(pred, side, due)` is tri-state. Unknown chronology is not proof
    of a delay. A zero-duration RELEASE is never itself a culpable party.
    """
    line = phases[phase_id].line
    todo = [(phase_id, start, end)]
    seen = {}
    result = set()
    while todo:
        node, opened, closed = todo.pop()
        if node in seen and seen[node] <= opened:
            continue
        seen[node] = opened
        for edge in incoming.get(node, ()):
            if not edge.hard or edge.type not in ("FS", "SS", "FF", "SF"):
                continue
            due = (opened if edge.type[1] == "S" else closed) - timedelta(minutes=edge.lag_minutes)
            if edge.rule == "PART_RELEASE":
                if edge.pred in late_parts:
                    milestone = late_parts[edge.pred]
                    if milestone.line == line and (
                        milestone.ready_at is None or milestone.ready_at > due
                    ):
                        result.add(edge.pred)
                continue
            pred = phases.get(edge.pred)
            if pred is None or pred.line != line or pred.status == "COMPLETE":
                continue
            if pred.kind == "RELEASE":
                todo.append((pred.id, due, due))
            elif satisfied(pred, edge.type[0], due) is False:
                result.add(pred.id)
    return tuple(sorted(result))


def _active_revocations(holdings, start, end):
    """A reinstatement after work starts does not repair the initial gap."""
    for row in holdings:
        if row.event != "REVOKED" or row.effective_at >= end:
            continue
        if any(
            r.event == "REINSTATED" and row.effective_at < r.effective_at <= start for r in holdings
        ):
            continue
        yield row


def _attendance(rows, as_of):
    latest = {}
    for row in rows:
        if max(row.observed_at, row.ingested_at) > as_of:
            continue
        key = (row.shift_id, row.person)
        old = latest.get(key)
        if old is None or (row.recorded_at, row.observed_at, row.id) > (
            old.recorded_at,
            old.observed_at,
            old.id,
        ):
            latest[key] = row
    return latest


def _role_certs(phase, crew_role):
    return {
        cert
        for demand in phase.role_demands
        if demand.role == crew_role and demand.bundle
        for group in demand.bundle.groups
        for cert in group
    }


def _plan_groups(plan):
    assigned = defaultdict(list)
    for a in plan.assignments:
        assigned[a.phase.id].append(a)
    return assigned


def _chronology(history, policy, as_of, work):
    from focus.performance.lifecycle import effective_events, effective_intervals, phase_lifecycle

    events = defaultdict(list)
    by_job = defaultdict(list)
    for row in effective_events(history.events, as_of=as_of):
        if row.work:
            events[row.work.id].append(row)
        elif row.job:
            by_job[row.job].append(row)
    if by_job:
        for phase in work:
            if phase.job in by_job:
                events[phase.id].extend(replace(row, work=phase) for row in by_job[phase.job])
    life = {key: phase_lifecycle(rows, policy, as_of=as_of) for key, rows in events.items()}
    intervals = effective_intervals(history.intervals, as_of=as_of)
    return life, intervals


@dataclass(slots=True)
class AttributionIndex:
    """One verified plan and observation cut. Discard before switching plans."""

    plan: CandidatePlan
    snapshot: Snapshot
    current: Snapshot
    history: ObservationHistory
    as_of: datetime
    policy_id: str
    phases: dict
    assigned: dict
    incoming: dict
    late_parts: dict
    corrections: dict
    life: dict
    intervals: tuple
    actual_starts: dict
    attendance: dict
    holdings: dict
    origins: dict
    claims: dict
    amendments: dict
    windows: dict = field(default_factory=dict)

    def window(self, start, end):
        """Compute physical burn only once per distinct credit window."""
        from focus.performance.lifecycle import actual_effort

        if (start, end) not in self.windows:
            cutoff = self.snapshot.cutoff
            active = [
                i for i in self.intervals if i.observed_at > cutoff and i.start < end and i.end > start
            ]
            burn = actual_effort(active, as_of=self.as_of, start=start, end=end)
            worked = defaultdict(set)
            for row in active:
                worked[row.work].add("INTERVAL:" + row.id)
            for state in self.life.values():
                for e in state.verified_completions:
                    if e.work and e.observed_at > cutoff and start <= e.effective_at < end:
                        worked[e.work].add("EVENT:" + e.id)
            self.windows[start, end] = burn, worked
        return self.windows[start, end]


def attribution_index(
    plan, snapshot, history, *, as_of, policy, current_snapshot=None
) -> AttributionIndex:
    """Build time and graph indexes once, outside the loop over teams."""
    current = current_snapshot or snapshot
    if plan.purpose != "EXECUTABLE" or plan.snapshot_id != snapshot.id:
        raise ValueError("PLAN_NOT_OF_RECORD")
    if snapshot.scope != current.scope or not snapshot.cutoff <= current.cutoff <= as_of:
        raise ValueError("SCOPE_MISMATCH")
    phases = {p.id: p for p in snapshot.sections["phases"]}
    graph = snapshot.sections["graph"]
    incoming = defaultdict(list)
    for edge in graph.edges:
        if edge.hard:
            incoming[edge.succ].append(edge)
    late_parts = {}
    if current.cutoff > snapshot.cutoff:
        baseline = {r.id: r for r in graph.release_milestones}
        for row in current.sections["graph"].release_milestones:
            if row.kind == "PART" and row != baseline.get(row.id):
                late_parts[row.id] = row
        # A later admission can introduce a new shortage on an existing phase.
        for edge in current.sections["graph"].edges:
            if (
                edge.hard
                and edge.rule == "PART_RELEASE"
                and edge.pred in late_parts
                and edge not in incoming[edge.succ]
            ):
                incoming[edge.succ].append(edge)
    assigned = _plan_groups(plan)

    def work():
        for group in assigned.values():
            yield group[0].phase
        for item in history.amendments:
            yield item.phase

    life, intervals = _chronology(history, policy, as_of, work())
    actual_starts = {}
    for interval in intervals:
        actual_starts.setdefault(interval.work.id, interval.start)
    holdings = defaultdict(list)
    for row in history.holdings:
        if snapshot.cutoff < row.observed_at <= row.ingested_at <= as_of:
            holdings[row.person, row.cert_code].append(row)
    origins = dict(_classification_origins(current))
    for d in sorted(history.defects, key=lambda d: (d.observed_at, d.id)):
        if (
            snapshot.cutoff < d.observed_at <= d.ingested_at <= as_of
            and d.origin_team
            and d.evidence_sha
        ):
            origins[d.job.id] = d.origin_team, d.evidence_sha
    claims = defaultdict(list)
    for row in history.claims:
        claims[row.goal_id].append(row)
    amendments = defaultdict(list)
    for row in history.amendments:
        amendments[row.goal_id].append(row)
    return AttributionIndex(
        plan,
        snapshot,
        current,
        history,
        as_of,
        policy.policy_id,
        phases,
        assigned,
        incoming,
        late_parts,
        _corrected_etracs(snapshot, current),
        life,
        intervals,
        actual_starts,
        _attendance(history.attendance, as_of),
        holdings,
        origins,
        claims,
        amendments,
    )


def _revisions(goal, claims, proposed, scope, as_of, enabled, known, *, still_missed=None):
    """Diff against stored heads. Replays and manual supersessions stay untouched."""
    history = tuple(c for c in claims if c.goal_id == goal.id)
    live = {
        row.source_key: row
        for row in effective_claims(history, as_of=as_of)
        if row.attribution == "AUTO"
    }
    handled = {c.source_key for c in history if c.attribution == "AUTO"} - live.keys()
    for key in sorted((proposed.keys() | live.keys()) - handled):
        previous = live.get(key)
        if previous and previous.cause not in enabled:
            continue
        if key in proposed:
            cause, status, origin, refs, units = proposed[key]
            units = tuple(sorted(units))
            refs = tuple(sorted(refs))
            # A later completion on one unit limits relief at evaluation.
            # It does not undo a valid decision on the other missed units.
            if (
                previous
                and set(units) <= set(previous.units)
                and (still_missed is None or not (set(previous.units) - set(units)) & still_missed)
                and status == previous.status
                and origin == previous.origin_team
                and refs == previous.evidence
            ):
                continue
        elif previous and previous.status != "WITHDRAWN":
            # Do not withdraw evidence on the basis of an unknown disposition.
            if any(u not in known for u in previous.units):
                continue
            cause, status, origin = previous.cause, "WITHDRAWN", previous.origin_team
            refs, units = previous.evidence, previous.units
        else:
            continue
        revision = int(previous.source_revision) + 1 if previous else 1
        yield DisruptionClaim(
            id=digest_id("CLM", (scope, key, revision)),
            goal_id=goal.id,
            units=units,
            cause=cause,
            status=status,
            attribution="AUTO",
            origin_team=origin,
            executing_team=goal.team,
            notes=None,
            reported_by="FOCUS_AUTO",
            reported_at=as_of,
            evidence=refs,
            supersedes=previous.id if previous else None,
            source_key=key,
            source_revision=revision,
            observed_at=as_of,
            ingested_at=as_of,
            goal_team=goal.team,
        )


def auto_attribute(
    goal,
    unit_facts,
    history,
    *,
    scope,
    as_of,
    policy,
    credit_deadline,
    source_cutoff,
    plan,
    snapshot,
    auto_plan_churn=False,
    later_goal=None,
    usable_feeds=None,
    current_snapshot=None,
    index=None,
) -> tuple[DisruptionClaim, ...]:
    """Derive evidence, never a decision, from the plan actually in force.

    A caller can pass the set of feeds known complete through the deadline.
    Missing coverage never provokes a withdrawal or implies a late predecessor.
    """
    _require_policy(policy)
    if credit_deadline != (goal.ot_window or goal.window).end:
        raise ValueError("CREDIT_DEADLINE_MISMATCH")
    if as_of < credit_deadline:
        return ()
    if (
        plan.purpose != "EXECUTABLE"
        or plan.snapshot_id != snapshot.id
        or source_cutoff != snapshot.cutoff
    ):
        raise ValueError("PLAN_NOT_OF_RECORD")
    if snapshot.scope != scope:
        raise ValueError("SCOPE_MISMATCH")
    current = current_snapshot or snapshot
    if current.scope != scope or not source_cutoff <= current.cutoff <= as_of:
        raise ValueError("SCOPE_MISMATCH")
    if index is not None and (
        index.plan is not plan
        or index.history is not history
        or index.snapshot is not snapshot
        or index.current is not current
        or index.as_of != as_of
        or index.policy_id != policy.policy_id
    ):
        raise ValueError("ATTRIBUTION_INPUT_MISMATCH")
    units = _units(goal, index.amendments.get(goal.id, ()) if index else history.amendments)
    prior_claims = index.claims.get(goal.id, ()) if index else history.claims
    facts = _facts(goal, unit_facts)
    missed = {u for u, f in facts.items() if f.status == "MISSED" and u in units}
    known = {u for u, f in facts.items() if f.status not in ("PENDING", "UNKNOWN") and u in units}
    enabled = set(TAXONOMY)
    if usable_feeds is not None:
        for feed, causes in (
            ("attendance_evidence", ("CAPACITY_SHORTAGE",)),
            ("holding_evidence", ("SKILL_SHORTAGE",)),
            ("actual_intervals", ("DURATION_OVERRUN",)),
            ("lifecycle_events", (*_PREDECESSORS, "PLAN_CHURN")),
        ):
            if feed not in usable_feeds:
                enabled.difference_update(causes)
        if not {"lifecycle_events", "actual_intervals"}.intersection(usable_feeds):
            enabled.discard("REWORK_INJECTION")
    proposed = {}

    def propose(cause, trigger, ids, refs, *, origin=None, status="SUBMITTED"):
        if not ids or cause not in enabled:
            return
        key = "AUTO:" + content_sha256((goal.id, cause, trigger))
        _, _, _, evidence, targets = proposed.setdefault(key, (cause, status, origin, set(), set()))
        evidence.update(refs)
        targets.update(ids)

    if not missed:
        return tuple(
            _revisions(
                goal,
                prior_claims,
                proposed,
                scope,
                as_of,
                enabled,
                known,
                still_missed=missed if automatic_relief_enabled(policy) else None,
            )
        )

    if index is None:
        index = attribution_index(
            plan, snapshot, history, as_of=as_of, policy=policy, current_snapshot=current
        )
    phases, assigned, incoming = index.phases, index.assigned, index.incoming
    life, actual_starts, late_parts = index.life, index.actual_starts, index.late_parts
    closed = usable_feeds is not None and "lifecycle_events" in usable_feeds
    missed_phases = {units[u].phase.id for u in missed}

    def satisfied(pred, side, due):
        facts = life.get(pred.id)
        if facts and facts.disposition_unknown:
            return None
        if side == "S":
            starts = (
                pred.actual_start,
                actual_starts.get(pred.id),
                facts and facts.started_at,
                facts and facts.completed_at,
            )
            when = min((t for t in starts if t is not None), default=None)
        else:
            when = pred.actual_end or (facts and facts.completed_at)
        if when:
            if when <= due:
                return True
            # A delay already visible at source cutoff is not a new disruption.
            if facts and any(r.observed_at > source_cutoff for r in facts.events):
                return False
            if when <= source_cutoff:
                return None
        if not assigned.get(pred.id) or due > credit_deadline:
            return None
        planned = (
            min(a.start for a in assigned[pred.id])
            if side == "S"
            else max(a.end for a in assigned[pred.id])
        )
        if planned <= due and (closed or pred.id in missed_phases):
            return False
        return None

    for uid in sorted(missed):
        unit = units[uid]
        phase_id = unit.phase.id
        state = life.get(phase_id)
        if state and state.withdrawn and state.completed_at is None:
            evidence = tuple(
                "EVENT:" + e.id
                for e in state.events
                if e.kind in ("CANCELLED", "DETABBED")
                and e.observed_at > source_cutoff
                and e.effective_at <= credit_deadline
            )
            if evidence:
                propose("PLAN_CHURN", phase_id, (uid,), evidence)
        if phase_id not in phases:
            continue
        for a in assigned.get(phase_id, ()):
            if (
                a.pool.team != goal.team
                or a.shift_id != goal.shift_id
                or (unit.segment is not None and unit.segment != a.segment)
            ):
                continue
            for member in a.crew:
                absent = index.attendance.get((goal.shift_id, member.person))
                if absent and not absent.present and absent.observed_at > source_cutoff:
                    propose(
                        "CAPACITY_SHORTAGE",
                        member.person.id,
                        (uid,),
                        ("ATTENDANCE:" + absent.evidence_sha,),
                    )
                for cert in _role_certs(phases[phase_id], member.role):
                    history_rows = index.holdings.get((member.person, cert), ())
                    for revoked in _active_revocations(history_rows, a.start, a.end):
                        propose(
                            "SKILL_SHORTAGE", revoked.id, (uid,), ("HOLDING:" + revoked.evidence_sha,)
                        )
            for key in culpable_blockers(
                phase_id,
                incoming,
                phases,
                start=a.start,
                end=a.end,
                satisfied=satisfied,
                late_parts=late_parts,
            ):
                if key in late_parts:
                    corrected = automatic_relief_enabled(
                        policy
                    ) and unit.job.id in index.corrections.get(key, ())
                    # One record can also constrain a parent that was already in
                    # scope. Never share the correction witness with that parent.
                    refs = ("PART:" + key,)
                    if corrected:
                        refs += ("ETRAC_CORRECTION:" + key,)
                    propose("LATE_PART", refs[-1] if corrected else key, (uid,), refs)
                    continue
                teams = {p.pool.team for p in assigned.get(key, ())}
                if len(teams) != 1:
                    continue
                origin = next(iter(teams))
                if not origin or origin == "?":
                    continue
                same = origin == goal.team
                propose(
                    "SAME_TEAM_PREDECESSOR" if same else "CROSS_TEAM_PREDECESSOR",
                    key,
                    (uid,),
                    ("PREDECESSOR:" + key,),
                    origin=origin,
                    status="PROPOSED" if same else "SUBMITTED",
                )

    if (
        auto_plan_churn
        and later_goal
        and (later_goal.team, later_goal.shift_id) == (goal.team, goal.shift_id)
    ):
        retained = {(u.phase, u.segment) for u in later_goal.units}
        moved = {u.id for u in goal.units if u.id in missed and (u.phase, u.segment) not in retained}
        propose("PLAN_CHURN", "late_plan", moved, ("PLAN:" + later_goal.plan_id,))

    burn, worked = index.window(goal.window.start, credit_deadline)
    standards = defaultdict(int)
    for u in units.values():
        standards[u.phase] += u.standard_person_minutes
    originals = {u.phase.job for u in goal.units}
    for phase, refs in worked.items():
        if phase in standards and burn.get(phase, 0) > standards[phase]:
            other = {u for u in missed if units[u].phase != phase}
            propose("DURATION_OVERRUN", phase.id, other, refs, status="PROPOSED")
        if phase.job in originals:
            continue
        job = current.census.by_id.get(phase.job.id)
        if not job or not job.is_rework:
            continue
        teams = {a.pool.team for a in assigned.get(phase.id, ())} or {job.team}
        if goal.team not in teams:
            continue
        origin = index.origins.get(phase.job.id)
        affected = {u for u in missed if units[u].phase.job != phase.job}
        if origin:
            propose(
                "REWORK_INJECTION",
                phase.job.id,
                affected,
                refs | {"DEFECT:" + origin[1]},
                origin=origin[0],
            )
        else:
            propose("REWORK_INJECTION", phase.job.id, affected, refs, status="PROPOSED")

    return tuple(
        _revisions(
            goal,
            prior_claims,
            proposed,
            scope,
            as_of,
            enabled,
            known,
            still_missed=missed if automatic_relief_enabled(policy) else None,
        )
    )
