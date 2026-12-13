"""Audit the finished phase model against admission facts before hashing the snapshot.

No phase planning, apportionment, graph expansion or edge construction is reused here.
"""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from focus.contracts.runs import DurationEstimate, Edge, Phase, RequirementBundle, Unavailable
from focus.data.durations import standard_effort_basis
from focus.data.inspections import (
    InspectionTrigger,
    crew_during_ip,
    final_minutes,
    includes_inspection_minutes,
    ip_minutes,
    other_buyoff_minutes,
)
from focus.data.workforce import inspector_team
from focus.eligibility import inspector_groups_policy
from focus.policy import Policy

if TYPE_CHECKING:
    from focus.data.phases import JobPhaseIndex
    from focus.data.scope import Census
    from focus.data.snapshot_builder import JobFacts

_CHAIN_RULES = {"PHASE_CHAIN": "SEGMENT", "QA_PARALLEL_BRANCH": "QA", "AND_RELEASE": "QA"}


def _check_edges(edges, jobs):
    """Consume each required gate exactly once. Check the sides of external gates too."""
    errors = []
    chain = set()
    starts = {nodes[0].id for nodes in jobs.values()}
    finishes = {nodes[-1].id for nodes in jobs.values()}
    for edge in edges:
        rule = edge.rule
        if rule in _CHAIN_RULES:
            key = edge.pred, edge.succ, rule
            if (
                key in chain
                or edge.type != "FS"
                or not edge.hard
                or edge.lag_minutes != 0
                or edge.basis != _CHAIN_RULES[rule]
            ):
                errors.append(f"INVALID_PHASE_EDGE: {edge.id}")
            chain.add(key)
        elif edge.rule == "PART_RELEASE":
            if edge.succ not in starts or edge.type != "FS" or not edge.hard or edge.lag_minutes:
                errors.append(f"INVALID_PART_GATE: {edge.id}")
        else:
            # SS, SF and concurrency use the start, including the one-node anchor.
            pred = finishes if edge.type in ("FF", "FS") else starts
            succ = finishes if edge.type in ("FF", "SF") else starts
            if edge.pred not in pred or edge.succ not in succ:
                errors.append(f"INVALID_PHASE_ENDPOINT: {edge.id}")

    def require(pred, succ, rule):
        key = pred.id, succ.id, rule
        if key in chain:
            chain.remove(key)
        else:
            errors.append(f"MISSING_{rule}: {pred.id} to {succ.id}")

    for nodes in jobs.values():
        main = last_work = None
        for phase in nodes:
            if phase.kind == "OTHER_BUYOFF":
                if last_work is not None:
                    require(last_work, phase, "QA_PARALLEL_BRANCH")
                require(phase, nodes[-1], "AND_RELEASE")
            elif phase.kind == "RELEASE":
                if main is not None:
                    require(main, phase, "AND_RELEASE")
            else:
                if main is not None:
                    require(main, phase, "PHASE_CHAIN")
                if phase.kind == "WORK":
                    last_work = phase
                main = phase
    for pred, succ, rule in chain:
        errors.append(f"UNEXPECTED_{rule}: {pred} to {succ}")
    return errors


def _balanced(piece: list[int], limit: int) -> bool:
    """A span between inspections has the fewest segments and larger pieces first."""
    if not piece or piece[-1] <= 0 or piece[0] > limit:
        return False
    if len(piece) == 1:
        return True
    return (
        sum(piece) > (len(piece) - 1) * limit
        and piece[0] - piece[-1] <= 1
        and all(a >= b for a, b in itertools.pairwise(piece))
    )


def _labor_matches(work, total, parent):
    """Check largest remainders by comparing the last winner with the first loser."""
    if sum(p.standard_person_minutes for p in work) != total:
        return False
    if len(work) == 1:
        return True
    smallest_winner = largest_loser = None
    for i, phase in enumerate(work):
        base, remainder = divmod(total * phase.elapsed_minutes, parent)
        rank = remainder, -i
        if phase.standard_person_minutes == base:
            if largest_loser is None or rank > largest_loser:
                largest_loser = rank
        elif phase.standard_person_minutes == base + 1:
            if smallest_winner is None or rank < smallest_winner:
                smallest_winner = rank
        else:
            return False
    return smallest_winner is None or largest_loser is None or smallest_winner > largest_loser


def _work_demand(phase, crew, job, requirements, errors):
    if len(phase.role_demands) != 1:
        errors.add("CREW_SIZE_MISMATCH")
        return
    demand = phase.role_demands[0]
    if demand.role != "MECHANIC" or (job and demand.team != job.team):
        errors.add("ROLE_MISMATCH")
    if demand.count != crew:
        errors.add("CREW_SIZE_MISMATCH")
    if requirements is not None:
        source = requirements.get(phase.job)
        bundle = demand.bundle
        if source is None:
            if bundle is not None:
                errors.add("REQUIREMENT_MISMATCH")
        elif (
            bundle is None
            or bundle.count != crew
            or bundle.role != "MECHANIC"
            or bundle.groups != source.groups
            or bundle.census != source.census
            or bundle.evidence != source.evidence
        ):
            errors.add("REQUIREMENT_MISMATCH")


@dataclass(frozen=True, slots=True)
class _Rules:
    limit: int
    ip: int
    final: int
    embedded: bool
    wait: bool
    mechanic_elapsed: bool
    inspector: tuple[str, str, RequirementBundle]
    default: int
    buyoffs: Mapping[str, int]


def _check_qa(nodes, holds, final, branches, performed, rules, errors):
    """Read the production clock in sequence. Inspection time never advances it."""
    clock = performed
    piece = []
    checks = []
    finals = []
    buyoffs = []
    previous = None
    for phase in nodes:
        kind = phase.kind
        if kind == "WORK":
            clock += phase.elapsed_minutes
            piece.append(phase.elapsed_minutes)
        elif kind != "RELEASE":
            if len(phase.role_demands) != 1:
                errors.add("CREW_SIZE_MISMATCH")
            else:
                demand = phase.role_demands[0]
                if demand.count != 1:
                    errors.add("CREW_SIZE_MISMATCH")
                if (demand.team, demand.role, demand.bundle) != rules.inspector:
                    errors.add("ROLE_MISMATCH")
            if phase.standard_person_minutes != phase.elapsed_minutes:
                errors.add("QA_EFFORT_MISMATCH")
            if kind == "IP_QA":
                if not _balanced(piece, rules.limit):
                    errors.add("SEGMENT_INVALID")
                piece.clear()
                if phase.hold_after_work_minutes != clock:
                    errors.add("IP_POSITION_MISMATCH")
                checks.append((clock, phase.elapsed_minutes, phase.hold_evidence))
            elif kind == "FINAL_QA":
                finals.append(phase.elapsed_minutes)
            elif kind == "OTHER_BUYOFF":
                buyoffs.append((phase.buyoff_kind, phase.elapsed_minutes))
        expected = previous.id if rules.wait and kind == "IP_QA" and previous else None
        if phase.retained_crew_from != expected:
            errors.add("INVALID_RETAINED_CREW")
        previous = phase
    if not _balanced(piece, rules.limit):
        errors.add("SEGMENT_INVALID")
    if checks != holds:
        errors.add("IP_ALLOCATION_MISMATCH")
    if finals != ([final] if final else []):
        errors.add("FINAL_QA_MISMATCH")
    if buyoffs != branches:
        errors.add("BUYOFF_MISMATCH")
    tail = ["FINAL_QA"] * len(finals) + ["OTHER_BUYOFF"] * len(buyoffs) + ["RELEASE"]
    if [p.kind for p in nodes[-len(tail) :]] != tail:
        errors.add("PHASE_SEQUENCE_INVALID")


def _check_shape(nodes, job, anchor, errors):
    ordinals = defaultdict(int)
    for seq, phase in enumerate(nodes):
        kind = phase.kind
        if phase.sequence_in_job != seq or phase.ordinal != ordinals[kind]:
            errors.add("PHASE_SEQUENCE_INVALID")
        ordinals[kind] += 1
        if job and (phase.key.job != job.key or phase.line != job.key.line):
            errors.add("IDENTITY_MISMATCH")
        if kind == "RELEASE":
            if phase.role_demands:
                errors.add("RELEASE_HAS_CREW")
            if phase.elapsed_minutes or phase.standard_person_minutes:
                errors.add("RELEASE_HAS_WORK")
        if kind != "IP_QA" and (
            phase.hold_after_work_minutes is not None or phase.hold_evidence is not None
        ):
            errors.add("IP_POSITION_MISMATCH")
        if (kind == "OTHER_BUYOFF") != phase.is_parallel_branch or phase.is_parallel_branch != (
            phase.buyoff_kind is not None
        ):
            errors.add("BUYOFF_MISMATCH")
        if not anchor and (
            phase.status != "OPEN" or phase.actual_start is not None or phase.actual_end is not None
        ):
            errors.add("COMPLETE_PHASE_REPLANNED")

    if nodes[-1].kind != "RELEASE" or ordinals["RELEASE"] != 1:
        errors.add("RELEASE_MISMATCH")


def _check_duration(nodes, work, duration, trigger, performed, rules, errors):
    required_ip = bool(trigger and trigger.ip_required)
    required_final = rules.final if trigger and trigger.final_required else 0
    elapsed = duration.elapsed_minutes
    carve = 0
    if rules.embedded and duration.basis == "FLOW_CRITICAL_MINUTES":
        carve = required_final + (rules.ip if required_ip else 0)
    # P12-02 keeps one uncarved WORK and RELEASE on an impossible standard.
    blocked = carve >= elapsed
    parent = elapsed if blocked else elapsed - carve
    if any(p.parent_elapsed_minutes != parent for p in nodes):
        errors.add("PARENT_NOT_CONSERVED")
    if sum(p.elapsed_minutes for p in work) != parent:
        errors.add("WORK_NOT_CONSERVED")
    if rules.mechanic_elapsed:
        if duration.standard_person_minutes != duration.crew_size * elapsed or any(
            p.standard_person_minutes != duration.crew_size * p.elapsed_minutes for p in work
        ):
            errors.add("PARENT_NOT_CONSERVED")
    elif not _labor_matches(work, duration.standard_person_minutes, parent):
        errors.add("PARENT_NOT_CONSERVED")
    if blocked:
        if len(nodes) != 2 or len(work) != 1 or any(p.retained_crew_from is not None for p in nodes):
            errors.add("INVALID_QA_RECONCILIATION")
        return

    holds = []
    if required_ip and trigger.ip_hold_status == "SOURCED":
        # Validate the entire budget, then compare only remaining holds to scheduled IP.
        if sum(h.inspector_minutes for h in trigger.ip_holds) != rules.ip:
            errors.add("IP_ALLOCATION_MISMATCH")
        cursor = 0
        for hold in trigger.ip_holds:
            pos = hold.after_work_minutes
            if hold.inspector_minutes <= 0 or not cursor < pos < parent + performed:
                errors.add("INVALID_SOURCED_HOLD")
            cursor = pos
            if pos > performed:
                holds.append((pos, hold.inspector_minutes, hold.evidence))
    kinds = trigger.other_buyoffs if trigger else ()
    if len(set(kinds)) != len(kinds):
        errors.add("BUYOFF_MISMATCH")
    branches = [(kind, rules.buyoffs.get(kind, rules.default)) for kind in kinds]
    _check_qa(nodes, holds, required_final, branches, performed, rules, errors)


def check_phase_model(
    phases: Iterable[Phase],
    triggers: Mapping[str, InspectionTrigger],
    durations: Mapping[str, DurationEstimate | Unavailable],
    policy: Policy,
    *,
    census: Census | None = None,
    requirements: Mapping[str, RequirementBundle | None] | None = None,
    buyoff_minutes: Mapping[str, int] | None = None,
    edges: Iterable[Edge] | None = None,
    progress: Mapping[str, int] | None = None,
    index: JobPhaseIndex | None = None,
    job_facts: Mapping[str, JobFacts] | None = None,
    cutoff: datetime | None = None,
) -> list[str]:
    """Return stable violations. Admission supplies all optional source and graph facts."""
    from focus.data.graph import segment_limit

    inspector = RequirementBundle(inspector_groups_policy(policy), "INSPECTOR", 1, "required", ())
    rules = _Rules(
        segment_limit(policy),
        ip_minutes(policy),
        final_minutes(policy),
        includes_inspection_minutes(policy),
        crew_during_ip(policy) == "WAIT",
        standard_effort_basis(policy) == "ELAPSED_TIMES_CREW",
        (inspector_team(policy), "INSPECTOR", inspector),
        other_buyoff_minutes(policy),
        buyoff_minutes or {},
    )
    progress = progress or {}
    violations = []
    jobs = defaultdict(list)
    for phase in phases:
        jobs[phase.job].append(phase)
    if census is not None:
        expected = census.by_id.keys()
        if triggers.keys() != expected:
            violations.append("TRIGGER_COVERAGE_MISMATCH")
        if jobs.keys() != expected:
            violations.append("PHASE_COVERAGE_MISMATCH")
    elif not jobs.keys() >= durations.keys() | triggers.keys():
        violations.append("PHASE_COVERAGE_MISMATCH")
    if index is not None and (
        jobs.keys() != index.starts.keys() or jobs.keys() != index.finishes.keys()
    ):
        violations.append("PHASE_INDEX_MISMATCH")

    for ident, nodes in jobs.items():
        job = census.by_id.get(ident) if census is not None else None
        duration = durations.get(ident)
        trigger = triggers.get(ident)
        errors = set()
        if trigger and trigger.job_id != ident:
            errors.add("IDENTITY_MISMATCH")
        anchor = ident in census.verified_complete if census is not None else duration is None
        if index is not None and (
            index.starts.get(ident) != nodes[0].id or index.finishes.get(ident) != nodes[-1].id
        ):
            errors.add("PHASE_INDEX_MISMATCH")
        _check_shape(nodes, job, anchor, errors)
        if anchor:
            release = nodes[0]
            if (
                len(nodes) != 1
                or release.status != "COMPLETE"
                or release.parent_elapsed_minutes
                or release.retained_crew_from is not None
            ):
                errors.add("COMPLETE_PHASE_REPLANNED")
            if job_facts is not None:
                facts = job_facts.get(ident)
                if (
                    not facts
                    or release.actual_start != facts.actual_start
                    or release.actual_end != (facts.actual_complete or cutoff)
                ):
                    errors.add("ANCHOR_TIME_MISMATCH")
        elif duration is None or duration.job_id != ident:
            errors.add("ESTIMATE_MISMATCH")
        else:
            work = [p for p in nodes if p.kind == "WORK"]
            crew = duration.crew_size or 0
            for phase in work:
                _work_demand(phase, crew, job, requirements, errors)
            if isinstance(duration, Unavailable):
                if (
                    len(nodes) != 2
                    or len(work) != 1
                    or any(
                        p.elapsed_minutes
                        or p.parent_elapsed_minutes
                        or p.standard_person_minutes
                        or p.retained_crew_from is not None
                        for p in nodes
                    )
                ):
                    errors.add("INVALID_PLACEHOLDER")
            else:
                performed = progress.get(ident, 0) if duration.basis == "REMAINING_ELAPSED" else 0
                _check_duration(nodes, work, duration, trigger, performed, rules, errors)
        violations.extend(f"{code}: {ident}" for code in errors)

    if edges is not None:
        violations.extend(_check_edges(edges, jobs))
    return sorted(violations)
