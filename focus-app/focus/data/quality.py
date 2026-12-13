"""Build every job's inspection and release requirements before sealing the cut."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import TYPE_CHECKING

from focus.data.graph_admission import evidence_reader
from focus.data.graph_rules import materialize, propagate
from focus.data.graph_types import Diagnostic
from focus.data.readiness import Gap, gap_detail
from focus.data.snapshot_builder import AdmissionContext, AdmissionError, StepResult
from focus.ids import digest_id

if TYPE_CHECKING:
    from focus.data.inspections import InspectionTrigger

INPUTS = ("buyoff_plan", "inspection_holds", "inspection_counts", "inspection_standards")


@dataclass(frozen=True, slots=True)
class InspectionFacts:
    triggers: Mapping[str, InspectionTrigger]
    buyoff_minutes: Mapping[str, int]
    invalid_standards: Mapping[str, str]
    diagnostics: tuple[Diagnostic, ...]


def _performed(ctx):
    """Only use the latest progress admitted for an in-progress job at this cut."""
    return {
        ctx.census.job_index[key]: value.performed_elapsed_minutes
        for key, value in ctx.sections["durations"].progress.items()
        if value.performed_elapsed_minutes is not None and value.performed_elapsed_minutes >= 0
    }


def _inspect(ctx, progress, estimates):
    from focus.data.inspections import (
        build_triggers,
        count_crosscheck,
        hold_location_source,
        read_buyoffs,
        read_holds,
        read_standards,
        required_kinds,
    )

    captures = ctx.captures
    rows = {n: captures[n].rows if captures[n].status == "ROWS" else () for n in INPUTS}
    refs = evidence_reader(ctx, {name: digest_id("DS", (ctx.run.id, name)) for name in INPUTS})
    buyoffs, notes = read_buyoffs(rows["buyoff_plan"], ctx.census, ctx.book, evidence=refs)
    minutes, invalid, standards_notes = read_standards(
        rows["inspection_standards"], ctx.policy, required_kinds=required_kinds(buyoffs)
    )
    location = hold_location_source(ctx.policy)
    # The presence of test rows cannot resolve an unapproved live source.
    holds = read_holds(
        ()
        if ctx.mode == "LIVE" and location.authority == "open_decision"
        else rows["inspection_holds"],
        ctx.census,
        evidence=refs,
    )
    triggers, trigger_notes = build_triggers(
        buyoffs,
        holds,
        ctx.census,
        estimates,
        ctx.policy,
        ctx.book,
        performed=progress,
        invalid_standards=invalid,
    )
    crosscheck = count_crosscheck(rows["inspection_counts"], buyoffs, ctx.census)
    return triggers, minutes, invalid, [*notes, *standards_notes, *crosscheck, *trigger_notes]


class QualityStep:
    name = "quality"
    order = 13
    requires = ("graph_parts", "durations", "qualifications")

    def apply(self, ctx: AdmissionContext) -> StepResult:
        from focus.data.phase_checks import check_phase_model
        from focus.data.phases import expand_phases

        if not set(INPUTS) <= ctx.captures.keys():
            raise AdmissionError("DATASET_READBACK_MISSING")
        graph = ctx.sections["graph"]
        estimates = ctx.sections["durations"].estimates
        requirements = {j: req.bundle for j, req in ctx.sections["qualifications"].requirements.items()}
        progress = _performed(ctx)
        triggers, minutes, invalid, diagnostics = _inspect(ctx, progress, estimates)
        phases, index, chain = expand_phases(
            ctx.census,
            estimates,
            requirements,
            triggers,
            minutes,
            ctx.policy,
            ctx.book,
            cutoff=ctx.cutoff,
            job_facts=ctx.job_facts,
            progress=progress,
            diagnostics=diagnostics,
        )
        edges = materialize(graph.topology, graph.part_links, index, chain)
        propagate(graph.topology, ctx.book, ctx.census.verified_complete, ctx.census.label)
        violations = check_phase_model(
            phases,
            triggers,
            estimates,
            ctx.policy,
            census=ctx.census,
            requirements=requirements,
            buyoff_minutes=minutes,
            edges=edges,
            progress=progress,
            index=index,
            job_facts=ctx.job_facts,
            cutoff=ctx.cutoff,
        )
        if violations:
            raise AdmissionError("SNAPSHOT_INVARIANT_FAILED", gap_detail(violations[0]))

        facts = InspectionFacts(
            MappingProxyType(triggers),
            MappingProxyType(minutes),
            MappingProxyType(invalid),
            tuple(diagnostics),
        )
        gaps = tuple(
            Gap(d.code, d.scope, d.effect, gap_detail(d.detail), line=d.line, entity_key=d.entity_key)
            for d in diagnostics
        )
        return StepResult(
            {
                "graph": replace(graph, edges=edges),
                "phases": phases,
                "phase_index": index,
                "role_demands": {p.id: p.role_demands for p in phases},
                "inspections": facts,
            },
            gaps,
        )
