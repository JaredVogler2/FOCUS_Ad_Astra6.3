"""Expand admitted job facts into production, inspection and release nodes."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.contracts.runs import (
    DurationEstimate,
    Edge,
    Phase,
    RequirementBundle,
    RoleDemand,
    Unavailable,
)
from focus.data.durations import standard_effort_basis
from focus.data.graph_types import Diagnostic
from focus.data.inspections import (
    InspectionTrigger,
    PhaseSpec,
    allocate_effort,
    crew_during_ip,
    phase_plan,
)
from focus.data.qualifications import bundle_with_count, inspector_bundle
from focus.data.readiness import DispositionBook
from focus.data.scope import Census, CensusJob
from focus.data.sourcetime import parse_datetime
from focus.data.workforce import inspector_team
from focus.ids import PhaseKey, digest_id
from focus.policy import Policy

if TYPE_CHECKING:
    from focus.data.snapshot_builder import JobFacts


@dataclass(frozen=True, slots=True)
class JobPhaseIndex:
    starts: Mapping[str, str]
    finishes: Mapping[str, str]

    def start_node(self, job_id: str) -> str:
        return self.starts[job_id]

    def finish_node(self, job_id: str) -> str:
        return self.finishes[job_id]


def _edge(a: Phase, b: Phase, rule: str) -> Edge:
    ident = digest_id("EDG", (a.id, b.id, "FS", 0, rule))
    basis = "SEGMENT" if rule == "PHASE_CHAIN" else "QA"
    return Edge(ident, a.id, b.id, "FS", 0, True, basis, rule, None, None, None, None, ())


def chain_edges(job_phases: Sequence[Phase]) -> tuple[Edge, ...]:
    """Join parallel buyoffs and the main chain at the sole release of a job."""
    if not job_phases or job_phases[-1].kind != "RELEASE":
        raise ValueError("RELEASE_MISSING")
    release = job_phases[-1]
    if release.status == "COMPLETE":
        if len(job_phases) != 1:
            raise ValueError("COMPLETE_PHASE_REPLANNED")
        return ()
    main, branches = [], []
    for phase in job_phases[:-1]:
        if phase.job != release.job or phase.kind == "RELEASE":
            raise ValueError("INVALID_PHASE_CHAIN")
        (branches if phase.is_parallel_branch else main).append(phase)
    if not main or main[0].kind != "WORK":
        raise ValueError("WORK_MISSING")
    last_work = next(p for p in reversed(main) if p.kind == "WORK")
    edges = [_edge(a, b, "PHASE_CHAIN") for a, b in pairwise(main)]
    edges.extend(_edge(last_work, b, "QA_PARALLEL_BRANCH") for b in branches)
    edges.extend(_edge(b, release, "AND_RELEASE") for b in branches)
    edges.append(_edge(main[-1], release, "AND_RELEASE"))
    return tuple(edges)


def _release(
    job: CensusJob,
    label: str,
    sequence: int,
    parent: int,
    *,
    complete: bool = False,
    start: datetime | None = None,
    end: datetime | None = None,
) -> Phase:
    key = PhaseKey(job.key, "RELEASE", 0)
    return Phase(
        key=key,
        id=key.transport_id,
        job=job.job_id,
        line=job.key.line,
        kind=key.kind,
        ordinal=key.ordinal,
        sequence_in_job=sequence,
        elapsed_minutes=0,
        standard_person_minutes=0,
        parent_elapsed_minutes=parent,
        role_demands=(),
        status="COMPLETE" if complete else "OPEN",
        actual_start=start,
        actual_end=end,
        is_parallel_branch=False,
        buyoff_kind=None,
        hold_after_work_minutes=None,
        hold_evidence=None,
        retained_crew_from=None,
        label=f"{label} RELEASE (AND)",
    )


def _open_phases(
    job: CensusJob,
    label: str,
    specs: Sequence[PhaseSpec],
    parent: int,
    efforts: Sequence[int],
    mechanics: RoleDemand,
    inspector: RoleDemand,
    wait: bool,
) -> list[Phase]:
    phases = []
    ordinals = {}
    for seq, spec in enumerate(specs):
        kind = spec.kind
        ordinal = ordinals.get(kind, 0)
        ordinals[kind] = ordinal + 1
        key = PhaseKey(job.key, kind, ordinal)
        work = kind == "WORK"
        hold = spec.hold
        retained = phases[-1].id if wait and kind == "IP_QA" else None
        phases.append(
            Phase(
                key=key,
                id=key.transport_id,
                job=job.job_id,
                line=job.key.line,
                kind=kind,
                ordinal=ordinal,
                sequence_in_job=seq,
                elapsed_minutes=spec.minutes,
                standard_person_minutes=efforts[ordinal] if work else spec.minutes,
                parent_elapsed_minutes=parent,
                role_demands=(mechanics if work else inspector,),
                status="OPEN",
                actual_start=None,
                actual_end=None,
                is_parallel_branch=spec.parallel,
                buyoff_kind=spec.buyoff_kind,
                hold_after_work_minutes=hold.after_work_minutes if hold else None,
                hold_evidence=hold.evidence if hold else None,
                retained_crew_from=retained,
                label=f"{label} {spec.label}",
            )
        )
    phases.append(_release(job, label, len(phases), parent))
    return phases


def expand_phases(
    census: Census,
    durations: Mapping[str, DurationEstimate | Unavailable],
    requirements: Mapping[str, RequirementBundle | None],
    triggers: Mapping[str, InspectionTrigger],
    buyoff_minutes: Mapping[str, int],
    policy: Policy,
    reasons: DispositionBook,
    *,
    progress: Mapping[str, int] | None = None,
    cutoff: datetime | None = None,
    diagnostics: list[Diagnostic] | None = None,
    job_facts: Mapping[str, JobFacts] | None = None,
) -> tuple[tuple[Phase, ...], JobPhaseIndex, tuple[Edge, ...]]:
    """Keep the complete inventory, including anchors and unschedulable placeholders."""
    wait = crew_during_ip(policy) == "WAIT"
    inspector = RoleDemand(inspector_team(policy), "INSPECTOR", 1, inspector_bundle(policy))
    effort_basis = standard_effort_basis(policy)
    starts, finishes = {}, {}
    phases, edges = [], []
    progress = progress or {}
    for ident in sorted(census.by_id):
        job = census.by_id[ident]
        label = census.label(ident)
        if ident in census.verified_complete:
            # Admission has already applied the source zone at the cut. Without
            # those facts the Phase contract accepts only offset-aware times.
            facts = job_facts[ident] if job_facts is not None else job
            start = parse_datetime(facts.actual_start) if facts.actual_start is not None else None
            end = parse_datetime(facts.actual_complete) if facts.actual_complete is not None else cutoff
            anchor = _release(job, label, 0, 0, complete=True, start=start, end=end)
            starts[ident] = finishes[ident] = anchor.id
            phases.append(anchor)
            continue

        duration = durations[ident]
        crew = duration.crew_size or 0
        bundle = requirements.get(ident)
        # Stage 08 carries a zero-count bundle until a crew is known. Unknown
        # requirements stay unknown, even on a placeholder with a known crew.
        if crew:
            bundle = bundle_with_count(bundle, crew)
        mechanics = RoleDemand(job.team, "MECHANIC", crew, bundle)
        if isinstance(duration, Unavailable):
            specs = [PhaseSpec("WORK", 0, "work (duration unavailable)")]
            parent, efforts = 0, [0]
        else:
            performed = progress.get(ident, 0) if duration.basis == "REMAINING_ELAPSED" else 0
            specs, problems, carved = phase_plan(
                duration.elapsed_minutes,
                performed,
                duration.basis,
                triggers.get(ident),
                policy,
                buyoff_minutes,
            )
            for effect, detail in problems:
                if effect == "BLOCK":
                    reasons.add(ident, "BLOCKED", detail)
                elif effect == "EXECUTABLE_ONLY":
                    reasons.flag_executable_only(ident, detail)
                    reasons.flag_conditional(ident, detail)
                else:
                    raise ValueError("UNKNOWN_PHASE_EFFECT")
            if carved and diagnostics is not None:
                diagnostics.append(
                    Diagnostic(
                        "QA_MINUTES_CARVED", "JOB", ident, job.key.line, f"QA_MINUTES_CARVED: {carved}"
                    )
                )
            parent = duration.elapsed_minutes - carved
            total = (
                parent * crew
                if effort_basis == "ELAPSED_TIMES_CREW"
                else duration.standard_person_minutes
            )
            efforts = allocate_effort(
                [s.minutes for s in specs if s.kind == "WORK"], total, effort_basis, crew
            )
        nodes = _open_phases(job, label, specs, parent, efforts, mechanics, inspector, wait)
        starts[ident], finishes[ident] = nodes[0].id, nodes[-1].id
        phases.extend(nodes)
        edges.extend(chain_edges(nodes))
    index = JobPhaseIndex(MappingProxyType(starts), MappingProxyType(finishes))
    return tuple(phases), index, tuple(edges)
