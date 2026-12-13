"""Conserve production time and mechanic effort across a job's inspection holds."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from focus.policy import Policy

if TYPE_CHECKING:
    from focus.data.inspections import InspectionTrigger, PhaseSpec


def _append_work(specs: list[PhaseSpec], minutes: int, limit: int) -> None:
    """Split a single uninterrupted production interval, keeping its endpoints fixed."""
    from focus.data.inspections import PhaseSpec

    if minutes <= 0:
        raise ValueError("a production interval must have positive duration")
    if minutes <= limit:
        specs.append(PhaseSpec("WORK", minutes, "work"))
        return
    count = (minutes + limit - 1) // limit
    base, extra = divmod(minutes, count)
    for ordinal in range(count):
        size = base + (ordinal < extra)
        specs.append(PhaseSpec("WORK", size, f"work segment {ordinal + 1}/{count}"))


def phase_plan(
    work_minutes: int,
    performed: int,
    basis: str,
    trigger: InspectionTrigger | None,
    policy: Policy,
    buyoff_minutes: Mapping[str, int],
) -> tuple[list[PhaseSpec], list[tuple[str, str]], int]:
    """Build the remaining main chain and parallel branches for a known duration.

    Hold positions refer to the job's production clock, which excludes all QA
    intervals. The trigger supplies the ordered, validated hold locations.
    """
    from focus.data.graph import segment_limit
    from focus.data.inspections import PhaseSpec, embedded_minutes, final_minutes, other_buyoff_minutes

    carved = (
        embedded_minutes(trigger.ip_required, trigger.final_required, basis, policy) if trigger else 0
    )
    if carved and work_minutes <= carved:
        reason = f"QA_RECONCILIATION_INVALID: standard {work_minutes} cannot contain {carved} embedded minutes"
        return (
            [PhaseSpec("WORK", work_minutes, "work (QA reconciliation failed)")],
            [("BLOCK", reason)],
            0,
        )

    specs: list[PhaseSpec] = []
    problems: list[tuple[str, str]] = []
    limit = segment_limit(policy)
    cursor = performed
    if trigger and trigger.ip_required and trigger.ip_hold_status == "SOURCED":
        for hold in trigger.ip_holds:
            position = hold.after_work_minutes
            if position <= performed:
                detail = f"IP_HOLD_STATUS_UNKNOWN: hold at {position} precedes performed {performed}"
                problems.append(("EXECUTABLE_ONLY", detail))
                continue
            _append_work(specs, position - cursor, limit)
            specs.append(
                PhaseSpec("IP_QA", hold.inspector_minutes, f"in-process hold @{position}", hold=hold)
            )
            cursor = position
    _append_work(specs, performed + work_minutes - carved - cursor, limit)

    if trigger and trigger.final_required:
        specs.append(PhaseSpec("FINAL_QA", final_minutes(policy), "final inspection"))
    if trigger:
        for kind in trigger.other_buyoffs:
            minutes = buyoff_minutes[kind] if kind in buyoff_minutes else other_buyoff_minutes(policy)
            specs.append(
                PhaseSpec("OTHER_BUYOFF", minutes, f"{kind} buyoff", parallel=True, buyoff_kind=kind)
            )
    return specs, problems, carved


def allocate_effort(work_minutes: Sequence[int], total_effort: int, basis: str, crew: int) -> list[int]:
    """Apportion mechanic effort across WORK only, after any inspection carve-out."""
    if basis == "ELAPSED_TIMES_CREW":
        return [minutes * crew for minutes in work_minutes]
    if basis != "TOTAL_LABOR_MINUTES":
        raise ValueError(f"unknown effort basis {basis!r}")

    elapsed = sum(work_minutes)
    if elapsed == 0 and total_effort == 0:
        return [0] * len(work_minutes)  # Duration-unavailable placeholder.
    if elapsed <= 0 or total_effort < 0:
        raise ValueError("cannot apportion labor across these work minutes")
    if len(work_minutes) == 1:
        return [total_effort]

    # All fractional parts have the same denominator. Stable descending sort
    # assigns equal remainders to the earliest segments without floating point.
    efforts, remainders = [], []
    for minutes in work_minutes:
        whole, remainder = divmod(minutes * total_effort, elapsed)
        efforts.append(whole)
        remainders.append(remainder)
    leftover = total_effort - sum(efforts)
    if leftover:
        order = sorted(range(len(work_minutes)), key=remainders.__getitem__, reverse=True)
        for index in order[:leftover]:
            efforts[index] += 1
    return efforts
