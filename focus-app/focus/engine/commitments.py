"""Defend accepted work across cuts. Only accepted forecasts change delivery promises."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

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
    "lookup_incumbent",
    "observe",
    "production_positions",
    "record_accepted_incumbent",
    "repair_hints",
]


def defended_tasks(services, ctx) -> Defense:
    """Resolve the current accepted head even when its reference moved since admission."""
    if ctx.purpose not in {"EXECUTABLE", "FORECAST"}:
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
        ctx.purpose,
        policy_id=snap.policy_id,
        policy_sha=policy.semantic_sha,
        cutoff=snap.cutoff,
        namespaces={p.namespace for p in people if not p.synthetic},
    )
    pinned = snap.sections.get("incumbent")
    moved = pinned is not None and pinned[ctx.purpose] != result.head_id
    mapped = defense_for(ctx, result.plan, status=result.status, detail=result.detail)
    return replace(mapped, head_id=result.head_id, head_moved=moved)


def commitment_report(ctx, defense, results):
    """Report both the immutable reference and the disposition of the current head."""
    refs = ctx.snapshot.sections.get("incumbent")
    return {
        "status": defense.status,
        "detail": defense.detail,
        "head_at_admission": None if refs is None else refs.get(ctx.purpose),
        "head_at_schedule": defense.head_id,
        "head_moved": defense.head_moved,
        "horizon_calendar_days": horizon_days(ctx.policy),
        "assignments_considered": len(results),
        "outcomes": dict(Counter(row.outcome for row in results)),
    }
