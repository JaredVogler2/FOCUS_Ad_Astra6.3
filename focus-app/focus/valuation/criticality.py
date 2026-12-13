"""Reported aircraft criticality (D-29). Never part of a dispatch or acceptance key."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from typing import Literal, get_args

from focus.codec import Record, canonical_bytes, strict_loads
from focus.economics.types import Completion, LineCost
from focus.policy import Policy, PolicyError
from focus.timebase import to_minute

State = Literal["LATE", "ON_TIME", "PAST_DUE", "FINISH_UNKNOWN", "NO_RATE_OR_DUE_DATE", "NO_OPEN_WORK"]


@dataclass(frozen=True, slots=True)
class Criticality(Record):
    line: int
    state: State
    cost_per_day_cents: Fraction | None
    weight: Fraction | None


def _day_cost(cost: LineCost, completion: Completion, planned: int) -> tuple[State, Fraction | None]:
    """Price the part of one extra day that falls after the due instant (05 §8)."""
    if completion.state == "NO_OPEN_WORK":
        return "NO_OPEN_WORK", Fraction(0)
    due, rate = cost.due_minute, cost.daily_rate_cents
    if due is None or rate is None:
        return "NO_RATE_OR_DUE_DATE", None
    if completion.state == "UNKNOWN":
        return ("PAST_DUE", rate) if due <= planned else ("FINISH_UNKNOWN", None)
    finish = completion.finish_minute
    if finish is None:
        raise ValueError("MISSING_FINISH")
    if finish > due:
        return "LATE", rate
    return "ON_TIME", rate * Fraction(max(0, finish + 1440 - due), 1440)


def aircraft_criticality(
    costs: Mapping[int, LineCost],
    completions: Mapping[int, Completion],
    planned_at: datetime | int,
    *,
    grading_policy: Policy | None = None,
) -> dict[int, Criticality]:
    """Normalize over known daily exposure on the same plan, preserving unknowns."""
    if grading_policy is not None and grading_policy.bool("criticality.weights_scores"):
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "criticality.weights_scores")
    if costs.keys() != completions.keys():
        raise ValueError("INCOMPLETE_AIRCRAFT_INVENTORY")
    minute = planned_at if type(planned_at) is int else to_minute(planned_at)
    days = {}
    highest = Fraction(0)
    for line, cost in costs.items():
        completion = completions[line]
        if line != cost.line or line != completion.line:
            raise ValueError("COST_LINE_MISMATCH")
        days[line] = _day_cost(cost, completion, minute)
        _, value = days[line]
        if value is not None:
            highest = max(highest, value)
    results = {}
    for line, (state, value) in days.items():
        weight = None
        if value is not None:
            weight = Fraction(value, highest) if highest else Fraction(0)
        results[line] = Criticality(line, state, value, weight)
    return results


def job_criticality(criticality: Mapping[int, Criticality], line: int) -> Criticality:
    """All jobs of an aircraft share its value."""
    return criticality[line]


def report(criticality: Mapping[int, Criticality]) -> dict[str, object]:
    """Exact, JSON-ready values for the per-plan report (10 §4, 11 §7)."""
    states = dict.fromkeys(get_args(State), 0)
    lines = []
    known = []
    for line, c in sorted(criticality.items()):
        states[c.state] += 1
        dollars = None
        if c.cost_per_day_cents is not None:
            dollars = Fraction(c.cost_per_day_cents, 100)
            known.append(dollars)
        lines.append({"line": line, "state": c.state, "cost_per_day_usd": dollars, "weight": c.weight})
    return strict_loads(
        canonical_bytes(
            {
                "aircraft": len(lines),
                "known": len(known),
                "unknown": len(lines) - len(known),
                "states": states,
                "highest_cost_per_day_usd": max(known, default=None),
                "lines": lines,
            }
        )
    )
