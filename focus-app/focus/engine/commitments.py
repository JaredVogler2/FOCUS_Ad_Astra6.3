"""Defend accepted work across cuts. Only accepted forecasts change delivery promises."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from focus.contracts.planning import CandidatePlan
from focus.engine.defense import (
    Defense,
    defense_for,
    horizon_days,
    incumbent_assignment,
    production_positions,
    repair_hints,
)
from focus.engine.delivery import DeliveryCommitments, DeliveryReceipt
from focus.engine.hysteresis import (
    DeliveryEvent,
    DeliveryState,
    HysteresisPolicy,
    Observation,
    cohort_observation,
    observe,
)
from focus.engine.incumbent import (
    IncumbentAssignment,
    IncumbentLookup,
    IncumbentPlan,
    lookup_incumbent,
    record_accepted_incumbent,
)
from focus.engine.max.optimizer.greedy import CommitmentResult, DefendedTask
from focus.engine.max.optimizer.orchestrator import SchedulingError
from focus.engine.model import EngineContext

__all__ = [
    "CommitmentResult",
    "DefendedTask",
    "Defense",
    "DeliveryCommitments",
    "DeliveryEvent",
    "DeliveryReceipt",
    "DeliveryState",
    "HysteresisPolicy",
    "IncumbentAssignment",
    "IncumbentLookup",
    "IncumbentPlan",
    "Observation",
    "cohort_observation",
    "commitment_report",
    "defended_tasks",
    "defense_for",
    "horizon_days",
    "incumbent_assignment",
    "incumbent_from_candidate",
    "lookup_incumbent",
    "observe",
    "production_positions",
    "record_accepted_incumbent",
    "repair_hints",
]


def incumbent_from_candidate(ctx: EngineContext, candidate: CandidatePlan) -> IncumbentPlan:
    """Prepare the complete artifact for publication, without accepting or loading it.

    The draft has no plan ID. Publication assigns the authoritative PLN id
    and lookup_incumbent reads it from the accepted head.
    """
    snap = ctx.snapshot
    expected = {
        "snapshot_id": snap.id,
        "source_run_id": snap.source_run_id,
        "scope": snap.scope,
        "purpose": ctx.purpose,
        "policy_id": snap.policy_id,
        "policy_sha": ctx.policy.semantic_sha,
    }
    if (
        ctx.purpose not in ("EXECUTABLE", "FORECAST")
        or candidate.snapshot_id != snap.id
        or candidate.purpose != ctx.purpose
        or any(candidate.receipt.get(key) != value for key, value in expected.items())
    ):
        raise ValueError("INCUMBENT_CANDIDATE_MISMATCH")
    people = snap.sections["workforce"].people
    namespaces = {p.namespace for p in people.values() if not p.synthetic}
    if len(namespaces) != 1:
        raise ValueError("INCUMBENT_PERSON_NAMESPACE_UNRESOLVED")
    namespace = next(iter(namespaces))
    positions = production_positions(ctx)
    rows, offsets = [], []
    for assignment in candidate.assignments:
        phase = ctx.phases.get(assignment.phase.id)
        pool = ctx.pools.get(assignment.pool.id)
        if (
            phase is None
            or phase.key != assignment.phase
            or assignment.purpose != ctx.purpose
            or pool is None
            or pool.shift_id != assignment.shift_id
        ):
            raise ValueError("INCUMBENT_ASSIGNMENT_MISMATCH")
        expected_namespace = f"virtual:{pool.team}" if pool.synthetic else namespace
        if any(seat.person.namespace != expected_namespace for seat in assignment.crew):
            raise ValueError("INCUMBENT_CREW_NAMESPACE_MISMATCH")
        rows.append(incumbent_assignment(ctx, assignment))
        offsets.append(positions[phase.id])
    return IncumbentPlan(
        "",
        snap.scope,
        ctx.purpose,
        snap.policy_id,
        snap.cutoff,
        namespace,
        snap.namespace,
        tuple(rows),
        tuple(offsets),
        ctx.policy.semantic_sha,
    )


def defended_tasks(services, ctx) -> Defense:
    """Resolve the current accepted head even when its reference moved since admission."""
    # What-if copies use forecast capacity and defend the same accepted work.
    # There is deliberately no scenario head.
    purpose = "FORECAST" if ctx.purpose == "SCENARIO" else ctx.purpose
    if purpose not in {"EXECUTABLE", "FORECAST"}:
        return defense_for(ctx, None, status="DISABLED", detail="No operational head for this purpose.")
    policy = ctx.policy
    if not policy.bool("commitment.enabled"):
        return defense_for(ctx, None, status="DISABLED", detail="Task defense disabled by policy.")
    if (
        policy.seq("commitment.attempts") != ("EXACT_INCUMBENT", "SAME_SLOT_ALTERNATE_CREW")
        or policy.str("commitment.after_attempts") != "MINIMAL_AUDITED_MOVE_OR_DEFER"
    ):
        raise SchedulingError("UNSUPPORTED_COMMITMENT_POLICY")
    snap = ctx.snapshot
    people = snap.sections["workforce"].people.values()
    result = lookup_incumbent(
        services,
        snap.scope,
        purpose,
        policy_id=snap.policy_id,
        policy_sha=policy.semantic_sha,
        cutoff=snap.cutoff,
        namespaces={p.namespace for p in people if not p.synthetic},
    )
    pinned = snap.sections.get("incumbent")
    moved = pinned is not None and pinned[purpose] != result.head_id
    mapped = defense_for(ctx, result.plan, status=result.status, detail=result.detail)
    return replace(mapped, head_id=result.head_id, head_moved=moved)


def commitment_report(ctx, defense, results):
    """Report both the immutable reference and the disposition of the current head."""
    purpose = "FORECAST" if ctx.purpose == "SCENARIO" else ctx.purpose
    refs = ctx.snapshot.sections.get("incumbent")
    head = defense.head_id or defense.incumbent_id
    return {
        "status": defense.status,
        "detail": defense.detail,
        "head_at_admission": None if refs is None else refs.get(purpose),
        "head_at_schedule": head,
        "head_moved": refs is not None and head != refs.get(purpose),
        "horizon_calendar_days": horizon_days(ctx.policy),
        "assignments_considered": len(results),
        "outcomes": dict(Counter(row.outcome for row in results)),
    }
