"""Shift selection, daily full solves and exact repair comparisons (C48)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from fractions import Fraction
from typing import TYPE_CHECKING

from focus.calendar import ShiftPolicy, shift_containing
from focus.economics.types import Completion
from focus.policy import Policy
from focus.timebase import as_utc, from_minute, to_minute

if TYPE_CHECKING:
    from focus.engine.incumbent import IncumbentPlan
    from focus.engine.max.optimizer.orchestrator import Evaluation


@dataclass(frozen=True, slots=True)
class ShiftRef:
    date: date
    number: int
    start_utc: datetime


@dataclass(frozen=True, slots=True)
class PlanningDecision:
    requested: str
    ran: str
    reason: str


def target_shift(cutoff: datetime, policy: Policy) -> ShiftRef:
    """Advance by elapsed minutes, then use the shift's local start date, including overnight."""
    minute = to_minute(cutoff) + policy.int("planning.cutoff_lead_minutes")
    shift = shift_containing(minute, ShiftPolicy.from_policy(policy), policy.scope)
    if shift is None:
        raise ValueError("TARGET_SHIFT_UNAVAILABLE")
    return ShiftRef(shift.start_date, shift.number, from_minute(shift.start))


def choose_mode(
    requested: str | None,
    policy: Policy,
    incumbent: IncumbentPlan | None,
    target_shift_number: int,
    snapshot_cutoff: datetime,
) -> PlanningDecision:
    """Apply the ordered R17.1 decisions to the compatible incumbent supplied by admission."""
    mode = requested or policy.str("planning.default_mode")
    if mode not in ("auto", "full", "repair"):
        raise ValueError("INVALID_PLANNING_MODE")
    if mode == "full":
        return PlanningDecision(mode, "FULL_SOLVE", "REQUESTED_FULL")
    if incumbent is None:
        return PlanningDecision(mode, "FULL_SOLVE", "REPAIR_NO_INCUMBENT")
    if mode == "repair":
        return PlanningDecision(mode, "REPAIR", "REQUESTED_REPAIR")
    if target_shift_number in policy.seq("planning.full_solve_shifts"):
        return PlanningDecision(mode, "FULL_SOLVE", "FULL_SOLVE_SHIFT")
    age = as_utc(snapshot_cutoff) - as_utc(incumbent.previous_cutoff)
    if age > timedelta(hours=policy.int("planning.repair_max_incumbent_age_hours")):
        return PlanningDecision(mode, "FULL_SOLVE", "INCUMBENT_TOO_OLD")
    return PlanningDecision(mode, "REPAIR", "AUTO_REPAIR")


def drift_enabled(policy: Policy) -> bool:
    return policy.bool("planning.drift_check")


@dataclass(frozen=True, slots=True)
class DriftInput:
    """Only retain per-aircraft facts across the two solves, never the repair ledger."""

    completions: Mapping[int, Completion]
    controllable_known_cents: Fraction
    deferred_phases: int

    @classmethod
    def capture(cls, result: Evaluation) -> DriftInput:
        return cls(
            result.completions, result.summary.controllable_known_cents, len(result.decode.deferred)
        )


def drift(repair: Evaluation | DriftInput, full: Evaluation, repair_seconds: float | Fraction) -> dict:
    """Compare two evaluations of the same cut. Only paired finish times can move."""
    if not isinstance(repair, DriftInput):
        repair = DriftInput.capture(repair)
    if repair.completions.keys() != full.completions.keys():
        raise ValueError("DRIFT_AIRCRAFT_MISMATCH")
    repair_unknown = set()
    full_unknown = set()
    moved = max_minutes = 0
    for line, left in repair.completions.items():
        right = full.completions[line]
        if left.state == "UNKNOWN":
            repair_unknown.add(line)
        if right.state == "UNKNOWN":
            full_unknown.add(line)
        if left.finish_minute is not None and right.finish_minute is not None:
            delta = abs(left.finish_minute - right.finish_minute)
            if delta:
                moved += 1
                max_minutes = max(max_minutes, delta)
    repair_cost = repair.controllable_known_cents
    full_cost = full.summary.controllable_known_cents
    return {
        "repair_controllable_known_cents": repair_cost,
        "full_controllable_known_cents": full_cost,
        "controllable_delta_cents": repair_cost - full_cost,
        "costs_comparable": repair_unknown == full_unknown,
        "repair_unknown_aircraft": tuple(sorted(repair_unknown)),
        "full_unknown_aircraft": tuple(sorted(full_unknown)),
        "repair_deferred_phases": repair.deferred_phases,
        "full_deferred_phases": len(full.decode.deferred),
        "aircraft_completion_moved": moved,
        "max_completion_days_moved": Fraction(max_minutes, 1440),
        # Wall time enters the canonical receipt as a decimal ratio, never a binary float.
        "repair_seconds": Fraction(str(repair_seconds))
        if isinstance(repair_seconds, float)
        else Fraction(repair_seconds),
    }
