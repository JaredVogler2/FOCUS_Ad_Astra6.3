"""Canonical projection of one complete decode. No new placement or admission here."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from focus import plan_wire
from focus.codec import canonical_bytes, rows_sha256
from focus.contracts.planning import Assignment, CandidatePlan, CrewRole, Duty
from focus.data.qualifications import bundle_id, inspector_groups
from focus.economics.evaluator import JobDisposition, JobRelease
from focus.eligibility import qualification_sha
from focus.engine.ledger import _budget
from focus.ids import digest_id
from focus.timebase import from_minute

if TYPE_CHECKING:
    from focus.engine.max.optimizer.greedy import DecodeResult
    from focus.engine.max.optimizer.orchestrator import Evaluation, MaxRun
    from focus.engine.model import EngineContext


def inventory(
    ctx: EngineContext, decode: DecodeResult
) -> tuple[dict[str, JobDisposition], dict[str, JobRelease]]:
    """Reduce to one status and one release per census job, including jobs with no phase."""
    dispositions = {}
    releases = {}
    for job in ctx.jobs:
        admission = ctx.dispositions[job]
        phases = ctx.job_phases.get(job, ())
        finish = phases[-1].id if phases and phases[-1].kind == "RELEASE" else None
        if admission == "VERIFIED_COMPLETE":
            dispositions[job] = JobDisposition(admission)
            releases[job] = JobRelease(decode.satisfied.get(finish))
            continue
        if admission != "ADMITTED":
            status = admission
            reasons = ctx.dispositions.reasons(job, admission) or ctx.dispositions.reasons(job)
            reason = reasons[0] if reasons else admission
        elif not (info := ctx.placeability(job)).placeable:
            status = "BLOCKED"
            reason = info.reasons[0] if info.reasons else "RELEASE_MISSING"
        elif finish in decode.placements:
            release = decode.placements[finish]
            conditional = next(
                (
                    placed
                    for p in phases
                    if (placed := decode.placements.get(p.id)) is not None and placed.conditional
                ),
                None,
            )
            if conditional is not None:
                # S09 requires a reason even for successfully placed conditional work.
                if not conditional.notes:
                    raise ValueError("CONDITIONAL_LABEL_MISSING")
                dispositions[job] = JobDisposition("CONDITIONAL", conditional.notes[0])
            else:
                dispositions[job] = JobDisposition("SCHEDULED")
            releases[job] = JobRelease(release.end, conditional is not None)
            continue
        else:
            status = "DEFERRED"
            reason = next(
                (decode.deferred[p.id] for p in phases if p.id in decode.deferred),
                "RELEASE_MISSING",
            )
        dispositions[job] = JobDisposition(status, reason)
        releases[job] = JobRelease(None, reason=reason)
    return dispositions, releases


def _dispositions(ctx, evaluation):
    decode = evaluation.decode
    if evaluation.dispositions.keys() != ctx.jobs.keys():
        raise ValueError("INCOMPLETE_JOB_INVENTORY")
    for job in sorted(ctx.jobs):
        phases = ctx.job_phases.get(job, ())
        finish = phases[-1].id if phases and phases[-1].kind == "RELEASE" else None
        item = evaluation.dispositions[job]
        release = decode.placements.get(finish)
        yield {
            "job": job,
            "disposition": item.disposition,
            "reason": item.reason,
            "release_minute": release.end if release else decode.satisfied.get(finish),
            "deferred": tuple((p.id, decode.deferred[p.id]) for p in phases if p.id in decode.deferred),
        }


def _crew(ctx, people, phase, placed) -> tuple[CrewRole, ...]:
    """Certify each seat over the full interval, including intervening breaks."""
    sections = ctx.snapshot.sections
    facts = sections["qualifications"]
    book = sections["pools"].book
    seats = (r for r in phase.role_demands for _ in range(r.count))
    crew = []
    for person, role in zip(placed.crew, seats, strict=True):
        member = book.member(placed.pool_id, person)
        if member is None:
            raise ValueError("POOL_MEMBER_MISMATCH")
        start, end = placed.start, placed.end
        decision = ctx.eligibility.check_bundle(person, role.bundle, start, end)
        if decision.status != "allowed":
            raise ValueError(decision.code)
        authority = (
            facts.requirements[phase.job].bundle_id
            if role.role == "MECHANIC"
            else bundle_id("QA_POLICY", inspector_groups(facts.inspector))
        )
        evidence = ctx.eligibility.evidence(person, role.bundle, start, end)
        sha = qualification_sha(person, authority, start, end, evidence, decision.code)
        crew.append(CrewRole(people[person], role.role, sha, member.availability_id))
    return tuple(crew)


def _activities(ctx, decode):
    """Split one ledger booking into active assignments and link every person's duty."""
    sections = ctx.snapshot.sections
    people = {pid: person.key for pid, person in sections["workforce"].people.items()}
    people.update((p.id, p.key) for p in sections["pools"].support.people)
    assignments = []
    segments = {}
    waits = {}
    commitments = {}
    for phase_id, placed in sorted(decode.placements.items(), key=lambda x: (x[1].start, x[0])):
        phase = ctx.phases[phase_id]
        if phase.kind == "RELEASE":
            continue
        crew = _crew(ctx, people, phase, placed)
        pool = ctx.pools[placed.pool_id].key
        releases = tuple(sorted({edge.pred for edge in ctx.preds.get(phase_id, ())}))
        duration = (
            sections["durations"].estimates[phase.job].statistic_id if phase.kind == "WORK" else None
        )
        if phase.retained_crew_from:
            prior = decode.placements[phase.retained_crew_from]
            wait_id = digest_id("ASG", ("WAIT", prior.assignment_id, placed.assignment_id))
            waits[wait_id] = placed.assignment_id
        for n, (start, end, _) in enumerate(placed.segments, 1):
            ident = digest_id("ASG", (ctx.snapshot.id, phase_id, n))
            if n == 1 and placed.assignment_id != ident:
                raise ValueError("ASSIGNMENT_ID_MISMATCH")
            segments[placed.assignment_id, start, end] = ident
            if placed.commitment_outcome:
                commitments[ident] = placed.commitment_outcome
            assignments.append(
                Assignment(
                    ident,
                    phase.key,
                    n,
                    from_minute(start),
                    from_minute(end),
                    placed.shift_id,
                    pool,
                    crew,
                    ctx.purpose,
                    releases,
                    duration,
                    placed.notes if placed.conditional else (),
                )
            )

    duties = []
    for row in decode.ledger.all_items():
        window = decode.ledger.windows.get((row.person, row.shift_id))
        regular, ot = _budget(window, (row,), check=False) if window else (0, 0)
        ident = None
        if not row.locked:
            if row.kind == "WORK":
                ident = segments[row.assignment_id, row.start, row.end]
            elif row.kind == "WAIT":
                ident = waits[row.assignment_id]
        duties.append(
            Duty(
                people[row.person],
                from_minute(row.start),
                from_minute(row.end),
                "CARRY_IN" if row.locked else row.kind,
                row.origin_line,
                row.line,
                ident,
                regular,
                ot,
                row.shift_id,
            )
        )
    return tuple(assignments), tuple(duties), commitments


def _field(record, key):
    """Canonical reload turns opaque nested records into read-only mappings."""
    return record[key] if isinstance(record, Mapping) else getattr(record, key)


# A ledger cause may contain e.g. "TRAVEL_INFEASIBLE: D:68:ASG-…:PER-…:0".
# Preserve the cause and the named person while excluding the embedded run
# reference. The persisted plan itself always retains the original details.
_RUN_REFERENCE = re.compile(r"\b(ASG|POOL|RUN|SNP|DS|DUR|AVL|HLD|WRK|PLN|CND)-[a-f0-9]{64}\b")


def _reason(text):
    return _RUN_REFERENCE.sub(r"\1", text) if text else text


def _digest(assignments, duties, dispositions, outcomes, results, commitments) -> str:
    # Replace run-qualified ASG and POOL keys by the decisions they identify. There
    # is no receipt, timestamp of evaluation, source evidence, or algorithm in here.
    slots = {a.id: (a.phase.id, a.segment) for a in assignments}
    active = (
        (
            slots[a.id],
            a.start,
            a.end,
            a.shift_id,
            (a.pool.site, a.pool.team, a.pool.shift_date, a.pool.shift_number),
            tuple((role.person, role.role) for role in a.crew),
            a.purpose,
            a.release_ids,
            tuple(_reason(code) for code in a.conditional_reasons),
            commitments.get(a.id),
        )
        for a in assignments
    )
    duty = (
        (
            d.person,
            d.start,
            d.end,
            d.kind,
            d.from_line,
            d.to_line,
            slots[d.assignment_id] if d.assignment_id else None,
            d.regular_minutes,
            d.ot_minutes,
            d.shift_id,
        )
        for d in duties
    )
    # Normalize only diagnostic text. A native crew or team identifier must never
    # be rewritten because it happens to look like a transport reference.
    census = (
        (
            d["job"],
            d["disposition"],
            _reason(d["reason"]),
            d["release_minute"],
            tuple((phase, _reason(cause)) for phase, cause in d["deferred"]),
        )
        for d in dispositions
    )
    aircraft = []
    for row in outcomes:
        completion = row["completion"]
        first = _field(completion, "first_unplaced")
        aircraft.append(
            (
                row["line"],
                _field(completion, "state"),
                _field(completion, "finish_minute"),
                _field(completion, "last_job"),
                (first[0], _reason(first[1])) if first else None,
                row["cost"],
            )
        )
    # The old assignment id embeds the incumbent snapshot. Phase + day identify
    # the defended commitment, and the new id resolves to a specific active slot.
    defended = []
    for result in results:
        new = _field(result, "new_assignment_id")
        defended.append(
            (
                _field(result, "phase"),
                _field(result, "job"),
                _field(result, "day_offset"),
                _field(result, "outcome"),
                _reason(_field(result, "attempt1")),
                _reason(_field(result, "attempt2")),
                _reason(_field(result, "reason")),
                slots[new] if new else None,
            )
        )
    defended.sort(key=canonical_bytes)
    return rows_sha256(active, duty, census, aircraft, defended)


def decision_digest(candidate: CandidatePlan) -> str:
    """P15-26, a bare SHA-256 of decisions, including exact economics."""
    return _digest(
        candidate.assignments,
        candidate.duties,
        candidate.dispositions,
        candidate.aircraft_outcomes,
        candidate.commitment_results,
        candidate.receipt.get("assignment_commitments", {}),
    )


def project_candidate(
    ctx: EngineContext,
    evaluation: Evaluation,
    *,
    receipt: Mapping,
    mode: str = "FULL_SOLVE",
    _winner: CandidatePlan | None = None,
) -> CandidatePlan:
    """The same full projection is used for independent path and final validation."""
    if _winner is None:
        decode = evaluation.decode
        assignments, duties, commitments = _activities(ctx, decode)
        dispositions = tuple(_dispositions(ctx, evaluation))
        if (
            not evaluation.completions.keys()
            == evaluation.costs.keys()
            == set(ctx.snapshot.census.lines)
        ):
            raise ValueError("INCOMPLETE_AIRCRAFT_INVENTORY")
        outcomes = tuple(
            {"line": line, "completion": evaluation.completions[line], "cost": evaluation.costs[line]}
            for line in sorted(evaluation.completions)
        )
        results = tuple(
            sorted(decode.commitment_results, key=lambda item: item.incumbent_assignment_id)
        )
        digest = _digest(assignments, duties, dispositions, outcomes, results, commitments)
    else:
        # Only the optimizer can supply the exact winning PATH projection.
        # Never copy its path-specific metadata, identifiers or proof.
        assignments, duties = _winner.assignments, _winner.duties
        dispositions, outcomes = _winner.dispositions, _winner.aircraft_outcomes
        results = _winner.commitment_results
        commitments = _winner.receipt["assignment_commitments"]
        digest = _winner.receipt["decision_digest"]
    metadata = {
        **receipt,
        "snapshot_id": ctx.snapshot.id,
        "source_run_id": ctx.snapshot.source_run_id,
        "scope": ctx.snapshot.scope,
        "policy_id": ctx.snapshot.policy_id,
        "policy_sha": ctx.policy.semantic_sha,
        "purpose": ctx.purpose,
        "mode": mode,
        "assignment_commitments": commitments,
        "decision_digest": digest,
    }
    payload = {
        "snapshot_id": ctx.snapshot.id,
        "purpose": ctx.purpose,
        "mode": mode,
        "assignments": assignments,
        "duties": duties,
        "dispositions": dispositions,
        "aircraft_outcomes": outcomes,
        "commitment_results": results,
        "objective_key": evaluation.key.fields,
        "receipt": metadata,
        "global_optimality_proven": False,
    }
    if len(dispositions) >= plan_wire.MIN_JOBS:
        metadata["candidate_encoding"] = plan_wire.CANDIDATE
    return CandidatePlan._seal(**payload)


def build_candidate(
    ctx: EngineContext,
    run: MaxRun,
    created_at: datetime,
    incumbent_id: str | None = None,
    *,
    _winner: CandidatePlan | None = None,
) -> CandidatePlan:
    """Seal the winner with its own evidence rather than the last search probe."""
    receipt = {**run.algorithm_status, "created_at": created_at, "incumbent_id": incumbent_id}
    return project_candidate(ctx, run.best, receipt=receipt, mode=run.mode, _winner=_winner)
