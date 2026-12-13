"""Canonical transport and trusted publication inputs independent of the optimizer."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction
from hashlib import sha256
from zoneinfo import ZoneInfo

from focus.calendar import build_shift, shift_containing, site_timezone
from focus.codec import canonical_chunks, content_sha256, require_hashes
from focus.contracts.planning import FrozenGoal
from focus.contracts.runs import DurationEstimate
from focus.data.incumbent_lookup import IncumbentPlan
from focus.ids import JobKey, digest_id, require_id
from focus.simulation.pools import is_synthetic_person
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


GRAPH_FIELDS = ("hard_edges", "rework_links")


def graph_reference(rows):
    """Bind every field in source order, including identifiers and source evidence.

    A V2 publication contains a commitment to each full graph collection.
    Rows remain on the sealed snapshot. No scheduler or signer supplies a
    digest to the independent validator.
    """
    return {"count": len(rows), "sha256": wire_sha(rows)}


def lineage(snapshot, policy, purpose, *, version=1):
    """Derive independent declarations, including blocked work and unplaced roots."""
    if type(version) is not int or version not in (1, 2):
        raise ValueError("INVALID_PUBLICATION_VERSION")
    graph = snapshot.sections["graph"]
    declarations = {
        "hard_edges": tuple(edge for edge in graph.edges if edge.hard),
        "rework_links": graph.rework_links,
    }
    if version == 2:
        declarations = {field: graph_reference(rows) for field, rows in declarations.items()}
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
        **declarations,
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
    # Stage 18 artifacts are validation probes only. Publication always binds the
    # worker and the complete set of labels and proposed goal memberships.
    worker_run_id: str | None = None
    labels_sha: str | None = None

    def __post_init__(self):
        require_id(self.candidate_id, "CND")
        require_id(self.source_run_id, "RUN")
        require_id(self.policy_id, "POL")
        if self.stage_id is not None:
            require_id(self.stage_id, "STG")
        if self.worker_run_id is not None or self.labels_sha is not None:
            require_id(self.worker_run_id, "WRK")
            require_hashes(self.labels_sha, self.incumbent_sha)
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


def _basis(phase, estimates):
    if phase.kind != "WORK":
        return {
            "IP_QA": "QA_POLICY_IP",
            "FINAL_QA": "QA_POLICY_FINAL",
            "OTHER_BUYOFF": "BUYOFF_POLICY",
        }[phase.kind]
    estimate = estimates[phase.job]
    if estimate.basis == "ELAPSED_ACTIVE_EPISODES":
        if estimate.statistic not in {"P50", "P55", "MEAN", "P75", "P90"}:
            raise ValueError("INVALID_DURATION_STATISTIC")
        return "REWORK_" + estimate.statistic
    return {
        "FLOW_CRITICAL_MINUTES": "FLOW_STANDARD",
        "REMAINING_ELAPSED": "REMAINING_ACTUAL",
    }[estimate.basis]


def _prior_lines(plan, snapshot, incumbent):
    """A discontinued job's only surviving line identity is on the accepted prior plan."""
    missing = set()
    for item in plan.commitment_results:
        job = item["job"] if isinstance(item, Mapping) else item.job
        if job not in snapshot.census.by_id:
            missing.add(job)
    if not missing:
        return {}
    prior = getattr(incumbent, "plan", incumbent)
    if prior is None or prior.id != plan.receipt.get("incumbent_id"):
        raise ValueError("INCUMBENT_MISMATCH")
    result = {}
    for row in prior.assignments:
        if (row.line, row.soi) in snapshot.census.job_index:
            continue
        key = JobKey(snapshot.site, snapshot.program, row.line, row.soi, None, None, None, None)
        job = key.id
        if job in missing:
            result[job] = row.line
    if result.keys() != missing:
        raise ValueError("INCUMBENT_LINE_MISSING")
    return result


def projection_labels(plan, snapshot, incumbent=None):
    """Derive display-only fields from the admitted facts for this cut."""
    sections = snapshot.sections
    people = sections["workforce"].people.values()
    support = sections["pools"].support.people
    synthetic = {p.id for rows in (people, support) for p in rows if is_synthetic_person(p)}
    estimates = sections["durations"].estimates
    assigned = {a.phase for a in plan.assignments}
    phases = {
        p.id: {
            "basis": _basis(p, estimates),
            "standard_person_minutes": Fraction(p.standard_person_minutes),
            "elapsed_minutes": p.elapsed_minutes,
        }
        for p in sections["phases"]
        if p.key in assigned
    }
    return {
        "jobs": {
            ident: {
                "line": job.key.line,
                "soi": job.key.native_id,
                "team": job.team,
                "station": job.station,
            }
            for ident, job in snapshot.census.by_id.items()
        },
        "phases": phases,
        "prior_lines": _prior_lines(plan, snapshot, incumbent),
        "synthetic": sorted(synthetic),
        "economics": tuple(sections["economics"][line] for line in sorted(sections["economics"])),
        "cutoff": snapshot.cutoff,
    }


def worker_matches(plan, snapshot, policy, expected):
    """Independently derive the worker's target from the physical source cutoff."""
    receipt = plan.receipt
    target = shift_containing(
        to_minute(snapshot.cutoff) + policy.int("planning.cutoff_lead_minutes"),
        snapshot.sections["calendars"].shift_policy,
        snapshot.site,
    )
    return (
        target is not None
        and expected.worker_run_id == receipt.get("worker_run_id")
        and receipt.get("algorithm") == "FOCUS-rich-MAX"
        and receipt.get("version") == "1.1"
        and receipt.get("proof") == "HEURISTIC_NO_PROOF"
        and receipt.get("stop_reason") != "CANCELLED"
        and receipt["planning"].get("target_shift")
        == {"date": target.start_date, "number": target.number, "start_utc": from_minute(target.start)}
    )


def references_match(plan, snapshot, incumbent=None):
    """Rebind transport IDs and composite keys to the independent source index."""
    sections = snapshot.sections
    phases = {p.id: p for p in sections["phases"]}
    people = {p.key: pid for pid, p in sections["workforce"].people.items()}
    people.update((p.key, p.id) for p in sections["pools"].support.people)
    book = sections["pools"].book
    pools = {p.key: p for p in book.pool_rows}
    shifts = {shift.id for shift in sections["calendars"].shifts}
    releases = {m.id for m in sections["graph"].release_milestones}
    ids = set()
    for a in plan.assignments:
        p = phases.get(a.phase.id)
        pool = pools.get(a.pool)
        if (
            p is None
            or p.key != a.phase
            or pool is None
            or pool.shift_id != a.shift_id
            or a.shift_id not in shifts
            or a.id in ids
            or a.id != digest_id("ASG", (snapshot.id, p.id, a.segment))
            or any(ref not in phases and ref not in releases for ref in a.release_ids)
        ):
            return False
        for seat in a.crew:
            person = people.get(seat.person)
            member = book.member(pool.id, person) if person else None
            if not member or member.availability_id != seat.availability_id:
                return False
        statistic = None
        if p.kind == "WORK":
            estimate = sections["durations"].estimates.get(p.job)
            if not isinstance(estimate, DurationEstimate):
                return False
            statistic = estimate.statistic_id
        if a.duration_estimate_id != statistic:
            return False
        ids.add(a.id)
    for row in plan.duties:
        if row.person not in people or (row.assignment_id is not None and row.assignment_id not in ids):
            return False
        if row.shift_id not in shifts:
            # Locked work may begin on the preceding date outside this cut's calendar.
            shift = shift_containing(
                to_minute(row.start), sections["calendars"].shift_policy, snapshot.site
            )
            if row.kind != "CARRY_IN" or row.shift_id != (shift.id if shift else "UNASSIGNED"):
                return False
    if not plan.receipt["assignment_commitments"].keys() <= ids:
        return False
    if any(
        row.new_assignment_id is not None and row.new_assignment_id not in ids
        for row in plan.commitment_results
    ):
        return False
    prior = getattr(incumbent, "plan", incumbent)
    if prior is not None and plan.commitment_results:
        prior_ids = {row.assignment_id for row in prior.assignments}
        if any(row.incumbent_assignment_id not in prior_ids for row in plan.commitment_results):
            return False
    return all(
        row["job"] in snapshot.census.by_id
        and all(pid in phases and phases[pid].job == row["job"] for pid, _ in row["deferred"])
        for row in plan.dispositions
    ) and all(row["line"] in sections["economics"] for row in plan.aircraft_outcomes)
