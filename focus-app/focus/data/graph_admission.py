"""Build dependency and material facts from the same captured source rows as the census."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from focus.contracts.runs import Edge, EvidenceRef, ReleaseMilestone, SourceDataset
from focus.data.freshness import _clock_policy, source_zone
from focus.data.graph import build_topology
from focus.data.graph_encoding import encode_job_edges
from focus.data.graph_types import Topology
from focus.data.parts import PartLink, attach_part_releases, build_parts
from focus.data.readiness import Gap, gap_detail
from focus.data.registry import REGISTRY
from focus.data.snapshot_builder import AdmissionContext, AdmissionError, StepResult
from focus.data.sourcetime import SourceTimeError
from focus.ids import digest_id

INPUTS = ("pnet_dag", "neo_graph_rework", "rework_classification", "etracs_active", "part_events")


def captured_evidence(datasets, run_id):
    """Allow direct callers to pass real receipts. An identifier alone cannot establish lineage."""

    def ref(name, ordinal, revision=None):
        ds = datasets[name]
        if (
            not isinstance(ds, SourceDataset)
            or ds.run_id != run_id
            or ds.name != name
            or not 0 <= ordinal < ds.rows_captured
        ):
            raise AdmissionError("SOURCE_EVIDENCE_REQUIRED", name)
        return EvidenceRef(
            ds.id,
            ordinal,
            revision,
            ds.query_sha,
            ds.schema_sha,
            ds.content_sha,
            None,
            ds.source_timezone,
            run_id,
        )

    return ref


def evidence_reader(ctx, ids):
    """Intern source ordinals when a single template row instantiates on multiple aircraft."""
    clocks = {
        name: (
            _clock_policy(ctx.captures[name], ctx.tz),
            source_zone(ctx.captures[name], ctx.tz),
            REGISTRY[name].row_clock_column,
        )
        for name in INPUTS
    }
    cache = {}

    def ref(name, ordinal, revision=None):
        key = name, ordinal, revision
        if key in cache:
            return cache[key]
        source = ctx.captures[name]
        if not 0 <= ordinal < len(source.rows):
            raise AdmissionError("SOURCE_EVIDENCE_MISMATCH", name)
        tz, zone, column = clocks[name]
        row = source.rows[ordinal]
        clock = None
        if column and row.get(column) is not None:
            try:
                clock = tz.instant(name, column, row[column])
            except SourceTimeError:
                # The source admission already preserves invalid-clock gaps.
                clock = None
        evidence = EvidenceRef(
            ids[name],
            ordinal,
            revision,
            source.query_sha,
            source.schema_sha,
            source.content_sha,
            clock,
            zone,
            ctx.run.id,
        )
        cache[key] = evidence
        return evidence

    return ref


@dataclass(frozen=True, slots=True)
class GraphFacts:
    topology: Topology
    part_links: tuple[PartLink, ...]
    release_milestones: tuple[ReleaseMilestone, ...]
    classification_refs: Mapping[str, str | None]
    edges: tuple[Edge, ...] = ()

    @property
    def rework_links(self):
        return self.topology.rework_links

    def document(self):
        # Serialize the typed edge once. Adjacency and reverse indexes are deterministic
        # views of this data and need no second copy of each predecessor pair.
        topo = self.topology
        return {
            "job_edges": encode_job_edges(topo.edges, topo.order),
            "edges": self.edges,
            "hard_edges": tuple(e.id for e in self.edges if e.hard),
            "rework_links": topo.rework_links,
            "release_milestones": self.release_milestones,
            "part_links": tuple((link.milestone_id, link.job_id) for link in self.part_links),
            "classification_refs": self.classification_refs,
            "cycles": topo.cycles,
            "topo_order": topo.order,
            "diagnostics": topo.diagnostics,
            "counts": topo.counts,
        }


def parts_document(facts):
    return {
        "shortages": facts.shortages,
        "line_unresolved": {str(line): reasons for line, reasons in facts.line_unresolved.items()},
        "diagnostics": facts.diagnostics,
    }


def _references(census, rows, errors):
    refs = {}
    bad = {issue["ordinal"] for issue in errors}
    for ordinal, row in enumerate(rows):
        if ordinal in bad:
            continue
        job = census.job_index.get((row["LINE_NUMBER"], row["CHILD_SOI"]))
        if job is not None:
            value = row.get("EVIDENCE_REF")
            if refs.setdefault(job, value) != value:
                refs[job] = None
    return MappingProxyType(refs)


class GraphPartsStep:
    name = "graph_parts"
    order = 12
    requires = ("pools", "durations", "calendars_cs")

    def apply(self, ctx: AdmissionContext) -> StepResult:
        from focus.data.graph_rules import propagate

        ids = {n: digest_id("DS", (ctx.run.id, n)) for n in INPUTS}
        rows = {n: ctx.captures[n].rows if ctx.captures[n].status == "ROWS" else () for n in INPUTS}
        evidence = evidence_reader(ctx, ids)
        parts = build_parts(
            rows["etracs_active"],
            rows["part_events"],
            ctx.census,
            ctx.policy,
            ctx.sections["calendars"].timezone,
            ctx.cutoff,
            ids,
            ctx.run.id,
            evidence=evidence,
        )
        topology = build_topology(
            ctx.census,
            ctx.policy,
            ctx.mode,
            rows["pnet_dag"],
            rows["neo_graph_rework"],
            rows["rework_classification"],
            ctx.book,
            ids,
            ctx.run.id,
            evidence=evidence,
        )
        links = attach_part_releases(parts, ctx.census, ctx.book)
        graph = GraphFacts(
            topology,
            links,
            parts.releases,
            _references(
                ctx.census, rows["rework_classification"], ctx.captures["rework_classification"].errors
            ),
        )
        # Revision 5 ends at the job graph. A later phase admission runs propagation
        # only after it has added all inspection and release requirements.
        if ctx.admission_revision == 5:
            propagate(topology, ctx.book, ctx.census.verified_complete, ctx.census.label)
        gaps = tuple(
            Gap(d.code, d.scope, d.effect, gap_detail(d.detail), line=d.line, entity_key=d.entity_key)
            for d in (*topology.diagnostics, *parts.diagnostics)
        )
        return StepResult({"graph": graph, "parts": parts}, gaps)
