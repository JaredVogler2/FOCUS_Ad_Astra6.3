"""Canonical transport and trusted publication inputs independent of the optimizer."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction
from hashlib import sha256
from zoneinfo import ZoneInfo

from focus.calendar import build_shift, site_timezone
from focus.codec import canonical_chunks, content_sha256, require_hashes
from focus.contracts.planning import FrozenGoal
from focus.data.incumbent_lookup import IncumbentPlan
from focus.ids import require_id
from focus.timebase import from_minute, to_minute
from focus.validation.input import Rules

ARTIFACT_TYPE = "FOCUS_PLAN_V1"


def wire_sha(value):
    """Hash all wire fields, including embedded records' own IDs and hashes."""
    digest = sha256()
    for chunk in canonical_chunks(value):
        digest.update(chunk)
    return digest.hexdigest()


def _manifest(snapshot, requested):
    # The manifest is sealed only after building the snapshot. A verified
    # reconstruction supplies it without reparsing the entire fleet payload.
    actual = snapshot.source_manifest_sha
    if actual is None or (requested is not None and actual != requested):
        raise ValueError("MANIFEST_MISMATCH")
    return actual


def draft_matches(snapshot, policy, plan, draft: IncumbentPlan) -> bool:
    """Only this candidate's full outgoing defense data may travel inside its artifact.

    An incoming accepted head is a separate input to E_COMMITMENT. Reusing it as
    the outgoing assignments could otherwise authorize stale work on the next cut.
    """
    namespaces = {
        p.namespace for p in snapshot.sections["workforce"].people.values() if not p.synthetic
    }
    if (
        draft.id != ""
        or draft.scope != snapshot.scope
        or draft.purpose != plan.purpose
        or draft.policy_id != snapshot.policy_id
        or draft.policy_sha != policy.semantic_sha
        or draft.previous_cutoff != snapshot.cutoff
        or draft.origin != snapshot.namespace
        or namespaces != {draft.namespace}
        or len(draft.assignments) != len(plan.assignments)
        or len(draft.positions) != len(plan.assignments)
    ):
        return False
    # Reconstruct remaining production by sequence, independent of the order of
    # the snapshot rows. Every active segment of a phase has the same position.
    jobs = defaultdict(list)
    assigned = {a.phase.job for a in plan.assignments}
    for phase in snapshot.sections["phases"]:
        if phase.key.job in assigned:
            jobs[phase.key.job].append(phase)
    positions = {}
    for phases in jobs.values():
        minutes = 0
        for phase in sorted(phases, key=lambda p: p.sequence_in_job, reverse=True):
            if phase.kind == "WORK":
                minutes += phase.elapsed_minutes
            positions[phase.key] = minutes
    zone = ZoneInfo(site_timezone(policy))
    for a, row, position in zip(plan.assignments, draft.assignments, draft.positions, strict=True):
        if (
            row.assignment_id != a.id
            or row.line != a.phase.job.line
            or row.soi != a.phase.job.native_id
            or row.phase_kind != a.phase.kind
            or row.ordinal != a.phase.ordinal
            or row.day != a.pool.shift_date
            or row.shift != a.pool.shift_number
            or row.start_utc_minute != to_minute(a.start)
            or row.start_local != a.start.astimezone(zone).strftime("%H:%M")
            or row.crew != tuple(c.person.native_id for c in a.crew)
            or position is None
            or position != positions.get(a.phase)
        ):
            return False
    return True


def goals_match(snapshot, plan, dates, goals: tuple[FrozenGoal, ...]) -> bool:
    """Check supplied frozen records against physical segments and local shift obligations."""
    if not goals:
        return True
    if plan.purpose != "EXECUTABLE" or len({(g.plan_id, g.grading_policy_id) for g in goals}) != 1:
        return False
    phases = {p.key: p for p in snapshot.sections["phases"]}
    shifts = {}
    unclaimed = defaultdict(dict)
    for a in plan.assignments:
        if a.pool.shift_date not in dates:
            continue
        phase = phases.get(a.phase)
        if phase is None or phase.elapsed_minutes <= 0:
            return False
        if not phase.standard_person_minutes:
            continue
        label = (a.pool.team, a.shift_id)
        shifts[label] = a.pool
        # Split units divide the phase's exact frozen effort over active minutes.
        minutes = to_minute(a.end) - to_minute(a.start)
        unclaimed[label, a.phase][a.segment] = Fraction(
            phase.standard_person_minutes * minutes, phase.elapsed_minutes
        )
    for goal in goals:
        label = (goal.team, goal.shift_id)
        pool = shifts.pop(label, None)
        if (
            pool is None
            or not goal.units
            or goal.membership_sha != content_sha256(tuple(u.id for u in goal.units))
        ):
            return False
        shift = build_shift(
            pool.shift_date,
            pool.shift_number,
            snapshot.sections["calendars"].shift_policy,
            snapshot.site,
        )
        if (
            goal.shift_id != shift.id
            or goal.window.start != from_minute(shift.start)
            or goal.window.end != from_minute(shift.end)
            or (
                goal.ot_window is not None
                and (not shift.ot_windows or goal.ot_window.end > from_minute(shift.ot_windows[-1][1]))
            )
        ):
            return False
        for unit in goal.units:
            amounts = unclaimed.get((label, unit.phase))
            if not amounts:
                return False
            if unit.segment is None:
                amount = sum(amounts.values())
                if amount != phases[unit.phase].standard_person_minutes:
                    return False
                amounts.clear()
            else:
                amount = amounts.pop(unit.segment, None)
            if unit.standard_person_minutes != amount:
                return False
    return not shifts and not any(unclaimed.values())


def lineage(snapshot, policy, purpose):
    """Derive independent declarations, including blocked work and unplaced roots."""
    graph = snapshot.sections["graph"]
    stations = snapshot.sections["cs_facts"].cs_facts
    zone = site_timezone(policy)
    first = snapshot.cutoff.astimezone(ZoneInfo(zone)).date()
    days = Rules.read(policy).obligation_days if purpose == "EXECUTABLE" else 0
    return {
        "artifact_type": ARTIFACT_TYPE,
        "scope": snapshot.scope,
        "purpose": purpose,
        "capability": {"namespace": snapshot.namespace, "executable": purpose == "EXECUTABLE"},
        "source_run_id": snapshot.source_run_id,
        "source_sha": snapshot.content_sha,
        "manifest_sha": snapshot.source_manifest_sha,
        "policy_id": policy.policy_id,
        "policy_sha": policy.semantic_sha,
        "timezone": zone,
        "hard_edges": tuple(edge for edge in graph.edges if edge.hard),
        "rework_links": graph.rework_links,
        "cs_facts": tuple(stations[key] for key in sorted(stations)),
        "obligation_dates": tuple(first + timedelta(days=i) for i in range(days)),
    }


def _document(snapshot, policy, plan, goals, incumbent):
    return {
        **lineage(snapshot, policy, plan.purpose),
        "plan": plan,
        "goals": goals,
        "goal_hashes": tuple(wire_sha(goal) for goal in goals),
        **({} if incumbent is None else {"incumbent": incumbent}),
    }


def artifact_bytes(snapshot, policy, plan, *, goals=(), manifest_sha=None, incumbent=None) -> bytes:
    """Produce detached bytes only. These bytes are neither signed nor accepted."""
    _manifest(snapshot, manifest_sha)
    return b"".join(canonical_chunks(_document(snapshot, policy, plan, tuple(goals), incumbent)))


@dataclass(frozen=True, slots=True)
class ArtifactBindings:
    """An independently supplied candidate and artifact fingerprint, never decoded from readback."""

    candidate_id: str
    scope: str
    purpose: str
    source_run_id: str
    source_sha: str
    manifest_sha: str
    policy_id: str
    policy_sha: str
    timezone: str
    content_sha: str
    crew_sha: str
    goal_hashes: tuple[str, ...]
    incumbent_sha: str | None = None
    stage_id: str | None = None

    def __post_init__(self):
        require_id(self.candidate_id, "CND")
        require_id(self.source_run_id, "RUN")
        require_id(self.policy_id, "POL")
        if self.stage_id is not None:
            require_id(self.stage_id, "STG")
        if self.incumbent_sha is not None:
            require_hashes(self.incumbent_sha)
        require_hashes(
            self.source_sha,
            self.manifest_sha,
            self.policy_sha,
            self.content_sha,
            self.crew_sha,
            *self.goal_hashes,
        )

    @classmethod
    def from_plan(
        cls,
        snapshot,
        policy,
        plan,
        *,
        raw_bytes=None,
        stage_id=None,
        goals=(),
        manifest_sha=None,
        incumbent=None,
    ) -> ArtifactBindings:
        """Pin goals and crews from originals, separately from the serializer's byte hash.

        raw_bytes, if supplied, must be the original bytes sent to staging.
        A stager reuses their fingerprint and supplies its own stage identifier.
        """
        goals = tuple(goals)
        digest = (
            wire_sha(_document(snapshot, policy, plan, goals, incumbent))
            if raw_bytes is None
            else sha256(raw_bytes).hexdigest()
        )
        return cls(
            plan.id,
            snapshot.scope,
            plan.purpose,
            snapshot.source_run_id,
            snapshot.content_sha,
            _manifest(snapshot, manifest_sha),
            policy.policy_id,
            policy.semantic_sha,
            site_timezone(policy),
            digest,
            wire_sha(tuple(a.crew for a in plan.assignments)),
            tuple(wire_sha(goal) for goal in goals),
            None if incumbent is None else wire_sha(incumbent),
            stage_id,
        )
