"""Whole-census delivery completion, exact line costs and plan status (D-30)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from typing import TYPE_CHECKING, Literal, Protocol

from focus.economics.types import AircraftEconomics, Completion, CostSummary, LineCost
from focus.timebase import to_minute

if TYPE_CHECKING:
    from focus.contracts.runs import Job
    from focus.data.scope import CensusJob
    from focus.data.snapshot_builder import Snapshot
    from focus.economics.registry import EconomicsRegistry


@dataclass(frozen=True, slots=True)
class JobRelease:
    """Decoded RELEASE milestone. A withheld release carries its first deferral reason."""

    minute: int | None
    conditional: bool = False
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class JobDisposition:
    """Plan inventory, keyed by transport job ID. Retain detail after the first reason code."""

    disposition: Literal[
        "SCHEDULED",
        "CONDITIONAL",
        "VERIFIED_COMPLETE",
        "BLOCKED",
        "QUARANTINED",
        "EXCLUDED",
        "DEFERRED",
    ]
    reason: str | None = None


class EvaluatedPlan(Protocol):
    purpose: str
    completions: Mapping[int, Completion]
    costs: Mapping[int, LineCost]
    dispositions: Mapping[str, JobDisposition]


def aircraft_completions(
    open_jobs: Iterable[CensusJob | Job],
    dispositions: Mapping[str, str],
    releases: Mapping[str, JobRelease],
    lines: Iterable[int],
) -> dict[int, Completion]:
    """Reduce once per decode using only line-sized scratch space.

    Include every required job, even a blocked job without any schedulable phase.
    The stable job order for ties and first unplaced evidence is transport ID.
    """
    last: dict[int, tuple[int, str] | None] = dict.fromkeys(lines)
    unplaced: dict[int, tuple[str, str]] = {}
    conditional = set()
    for job in open_jobs:
        line = job.key.line
        if line not in last:
            raise ValueError("JOB_OUTSIDE_CENSUS")
        job_id = job.job_id if hasattr(job, "job_id") else job.key.id
        admission = dispositions.get(job_id, job.disposition)
        if admission == "VERIFIED_COMPLETE":
            continue
        release = releases.get(job_id)
        if release is None or release.minute is None or admission != "ADMITTED":
            reason = release.reason if release else None
            if not reason:
                reason = job.reasons[0] if job.reasons else "RELEASE_MISSING"
            if line not in unplaced or job_id < unplaced[line][0]:
                unplaced[line] = job_id, reason
            continue
        if release.conditional:
            conditional.add(line)
        finish = release.minute, job_id
        if last[line] is None or finish > last[line]:
            last[line] = finish

    results = {}
    for line, finish in last.items():
        if line in unplaced:
            result = Completion(line, "UNKNOWN", None, None, unplaced[line])
        elif finish is None:
            result = Completion(line, "NO_OPEN_WORK", None, None, None)
        else:
            state = "CONDITIONAL" if line in conditional else "KNOWN"
            result = Completion(line, state, finish[0], finish[1], None)
        results[line] = result
    return results


def line_costs(
    registry: EconomicsRegistry, completions: Mapping[int, Completion], cutoff_minute: int
) -> dict[int, LineCost]:
    """Resolve rate and due gaps before considering finish gaps, even for empty lines."""
    if completions.keys() != registry.economics.keys():
        raise ValueError("INCOMPLETE_AIRCRAFT_INVENTORY")
    costs = {}
    for line, comp in completions.items():
        if comp.line != line:
            raise ValueError("COMPLETION_LINE_MISMATCH")
        e = registry.economics[line]
        rate, due = e.daily_rate_cents, e.due_minute
        if problem := registry.unpriced(line):
            status, reason = problem
            cost = LineCost(line, status, None, None, None, None, reason, None, due)
        elif comp.state == "UNKNOWN":
            cost = LineCost(line, "UNKNOWN", None, None, None, None, "COMPLETION_UNKNOWN", rate, due)
        else:
            fixed = registry.unavoidable(line, cutoff_minute)
            if comp.state == "NO_OPEN_WORK":
                cost = LineCost(line, "KNOWN", None, fixed, fixed, Fraction(0), None, rate, due)
            else:
                if comp.finish_minute is None or due is None:
                    raise ValueError("MISSING_COST_INSTANT")
                if comp.finish_minute < cutoff_minute:
                    raise ValueError("OPEN_RELEASE_BEFORE_CUTOFF")
                delay = max(0, comp.finish_minute - due)
                penalty = registry.penalty(line, comp.finish_minute)
                cost = LineCost(
                    line, comp.state, delay, penalty, fixed, penalty - fixed, None, rate, due
                )
        costs[line] = cost
    return costs


def _ranked(counts: Mapping[str, int]) -> dict[str, int]:
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def summarize(costs: Mapping[int, LineCost]) -> CostSummary:
    """Count each unknown exactly once and sum only priced aircraft in exact cents."""
    known, conditional, unknown = set(), set(), set()
    reasons = Counter()
    controllable = unavoidable = Fraction(0)
    for line, cost in costs.items():
        if line != cost.line:
            raise ValueError("COST_LINE_MISMATCH")
        if cost.status in ("UNKNOWN", "UNSUPPORTED"):
            if not cost.reason:
                raise ValueError("MISSING_COST_REASON")
            unknown.add(line)
            reasons[cost.reason] += 1
        else:
            if cost.controllable_cents is None or cost.unavoidable_cents is None:
                raise ValueError("MISSING_COST_AMOUNT")
            (known if cost.status == "KNOWN" else conditional).add(line)
            controllable += cost.controllable_cents
            unavoidable += cost.unavoidable_cents
    return CostSummary(
        controllable,
        unavoidable,
        frozenset(known),
        frozenset(conditional),
        frozenset(unknown),
        _ranked(reasons),
    )


def outcome_states(cost: LineCost, completion: Completion) -> dict[str, str | None]:
    """Project S09 state columns (P14-22/23). Criticality identifies NO_OPEN_WORK."""
    if completion.line != cost.line:
        raise ValueError("COST_LINE_MISMATCH")
    empty = completion.state == "NO_OPEN_WORK"
    if cost.status in ("UNKNOWN", "UNSUPPORTED"):
        state = "UNKNOWN"
    elif empty or cost.daily_rate_cents == 0:
        state = "ZERO"
    else:
        state = cost.status
    return {
        "FinishState": "UNKNOWN" if empty else completion.state,
        "CostState": state,
        "CostUnknownReason": cost.reason,
    }


def readiness_gaps(snapshot: Snapshot) -> dict[str, int]:
    """Admitted gap counts, including calendar coverage, beside the objective block."""
    return _ranked(snapshot.gaps_summary)


def _steering(total: int, known: int) -> tuple[str, str]:
    if not known:
        return (
            "none",
            f"None of the {total} aircraft have a late-delivery cost, so the plan was not chosen on cost.",
        )
    if known == total:
        return "full", f"Plans are compared on late-delivery cost for all {total} aircraft."
    return "partial", f"Plans are compared on late-delivery cost for {known} of {total} aircraft."


def objective_status(
    plan: EvaluatedPlan, snapshot: Snapshot, planned_at: datetime | int
) -> dict[str, object]:
    """Build the per-purpose objective block from a complete evaluated decode (05 §9)."""
    economics: Mapping[int, AircraftEconomics] = snapshot.sections["economics"]
    if plan.costs.keys() != economics.keys() or plan.completions.keys() != economics.keys():
        raise ValueError("INCOMPLETE_AIRCRAFT_INVENTORY")
    if plan.dispositions.keys() != snapshot.census.by_id.keys():
        raise ValueError("INCOMPLETE_JOB_INVENTORY")
    minute = planned_at if type(planned_at) is int else to_minute(planned_at)
    summary = summarize(plan.costs)
    count = len(economics)
    known = len(summary.known_lines) + len(summary.conditional_lines)
    steering, message = _steering(count, known)
    without_due, without_rate, past_due, without_finish = [], [], [], []
    finish = Counter()
    for line, e in sorted(economics.items()):
        # S07 counts a supported term whose only gap is the CS744 due as rate-known.
        if e.status not in ("KNOWN", "ZERO") and e.reasons[0] != "DUE_UNKNOWN":
            without_rate.append(line)
        if e.due_minute is None:
            without_due.append(line)
        elif e.due_minute <= minute:
            past_due.append(line)
        state = plan.completions[line].state
        finish[state] += 1
        if state == "UNKNOWN":
            without_finish.append(line)
    unplanned = Counter()
    for item in plan.dispositions.values():
        if item.disposition in ("SCHEDULED", "CONDITIONAL", "VERIFIED_COMPLETE"):
            continue
        if not item.reason:
            raise ValueError("MISSING_DISPOSITION_REASON")
        unplanned[item.reason.partition(":")[0]] += 1
    return {
        "plan": plan.purpose,
        "cost_steering": steering,
        "message": message,
        "aircraft": count,
        "cost_known": known,
        "rate_known": count - len(without_rate),
        "aircraft_without_rate": without_rate,
        "due_date_known": count - len(without_due),
        "aircraft_without_due_date": without_due,
        "past_due_when_planned": past_due,
        "finish_known": finish["KNOWN"],
        "finish_conditional": finish["CONDITIONAL"],
        "finish_unknown": finish["UNKNOWN"],
        "aircraft_without_finish": without_finish,
        "cost_unknown_by_reason": dict(summary.unknown_by_reason),
        "unplanned_open_jobs": unplanned.total(),
        "unplanned_open_jobs_by_reason": _ranked(unplanned),
    }
