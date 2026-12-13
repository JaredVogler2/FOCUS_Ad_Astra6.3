"""Resolve economics from the same sealed cut as CS744 and the aircraft census."""

from focus.data.readiness import GAP_CATALOG, Gap
from focus.data.snapshot_builder import AdmissionContext, AdmissionError, StepResult
from focus.ids import digest_id


class EconomicsStep:
    name = "economics"
    order = 14
    requires = ("calendars_cs",)

    def apply(self, ctx: AdmissionContext) -> StepResult:
        from focus.economics.repository import resolve_economics

        stations = ctx.sections["cs_facts"]
        source_id = digest_id("DS", (ctx.run.id, "cs_windows"))
        if any(f.source_dataset_id != source_id for f in stations.cs_facts.values()):
            raise AdmissionError("SOURCE_RUN_MISMATCH", "cs_windows")
        # A missing economic register entry can still have an unambiguous
        # minor model. Never infer a customer/operator from the work master.
        model_witnesses = {}
        if ctx.admission_revision >= 8:
            for job in ctx.census.by_id.values():
                if job.model is not None:
                    model_witnesses.setdefault(job.key.line, set()).add(job.model)
        models = {
            line: int(next(iter(values)))
            for line, values in model_witnesses.items()
            if len(values) == 1 and values <= {"8", "9", "10"}
        }
        resolved = resolve_economics(
            ctx.census.lines,
            ctx.captures,
            stations,
            ctx.cutoff,
            ctx.policy,
            allow_estimates=ctx.admission_revision >= 8,
            census_models=models,
            scope=ctx.run.scope,
        )
        if set(ctx.census.lines) != resolved.keys() or any(
            line != e.line for line, e in resolved.items()
        ):
            raise AdmissionError("SNAPSHOT_INVARIANT_FAILED", "economics census")
        gaps = []
        revisions = ctx.captures.get("econ_mapping_revision")
        mappings = ctx.captures.get("econ_aircraft_mapping")
        current = [r for r in revisions.rows if r.get("IsCurrent") is True] if revisions else []
        if len(current) == 1 and mappings and mappings.status in ("ROWS", "CERTIFIED_EMPTY"):
            revision = current[0]
            count = sum(
                row.get("MappingRevisionId") == revision.get("MappingRevisionId")
                for row in mappings.rows
            )
            if revision.get("RowCount") != count:
                gaps.append(
                    Gap(
                        "MAPPING_ROWCOUNT_MISMATCH",
                        "DATASET",
                        "INFO",
                        f"The current revision declares {revision.get('RowCount')} mappings and contains {count}",
                        dataset="econ_aircraft_mapping",
                    )
                )
        seen = {(g.line, g.code) for g in ctx.gaps if g.scope == "AIRCRAFT"}
        for line, econ in sorted(resolved.items()):
            for reason in econ.reasons:
                if (line, reason) in seen:
                    continue
                spec = GAP_CATALOG[reason]
                gaps.append(
                    Gap(
                        reason,
                        "AIRCRAFT",
                        spec.effect,
                        f"Aircraft {line} economics {econ.status} ({reason})",
                        line=line,
                    )
                )
                seen.add((line, reason))
        return StepResult({"economics": resolved}, gaps)
