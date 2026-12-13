"""S05 column ownership, census rows and the work-table view of a sealed projection."""

from collections import Counter
from collections.abc import Mapping
from contextlib import closing, nullcontext

from focus.codec import canonical_bytes
from focus.data.sql import SqlError

S05_INSERT_ORDER = (
    "focus.SnapshotAircraft",
    "focus.SnapshotDurationStatistic",
    "focus.SnapshotJob",
    "focus.SnapshotPhase",
    "focus.SnapshotEdge",
    "focus.SnapshotReworkLink",
    "focus.SnapshotReleaseMilestone",
    "focus.SnapshotPartShortage",
    "focus.SnapshotDurationEpisode",
    "focus.SnapshotCalendarDay",
    "focus.SnapshotShift",
    "focus.SnapshotControlStationFact",
)


def census_aircraft(snapshot):
    census = snapshot.census
    jobs = Counter(key.line for key in census.jobs)
    sid = snapshot.id
    result = {}
    for line in census.lines:
        counts = census.status_counts[line]
        if None in counts:
            raise ValueError("INVALID_CENSUS_STATUS")
        source_rows = sum(counts.values())
        result[(sid, line)] = {
            "Site": snapshot.site,
            "Program": snapshot.program,
            "CustomerCode": snapshot.customer_by_line.get(line),
            "MinorModel": census.model_by_line.get(line),
            "SourceRows": source_rows,
            "DuplicateSourceRows": source_rows - jobs[line],
            "CensusJobs": jobs[line],
            "StatusCountsJson": canonical_bytes(counts).decode(),
            "ScopeAdmission": "EXCLUDE" if line in census.excluded else "ADMIT",
            "ScopeReason": census.excluded.get(line),
        }
    return result


def _census_jobs_rows(snapshot, ids=None):
    sid = snapshot.id
    dataset = snapshot.master_dataset_id
    census = snapshot.census
    if ids is None:
        jobs = census.jobs.items()
    else:
        jobs = ((job.key, job) for job in map(census.by_id.__getitem__, ids))
    for key, job in jobs:
        facts = snapshot.job_facts[job.job_id]
        if len(facts.ordinals) != job.row_count:
            raise ValueError("CENSUS_NOT_RECONCILED")
        unique = job.row_count == 1
        yield (
            (sid, job.job_id),
            {
                "Site": key.site,
                "Program": key.program,
                "LineNumber": key.line,
                "Soi": key.native_id,
                "Revision": key.revision,
                "Operation": key.operation,
                "EffectiveFromDate": key.effective_from,
                "EffectiveToDate": key.effective_to,
                "Description": facts.description if unique else None,
                "SourceStatus": job.status if unique else None,
                "StatusClass": job.status_class.value if unique else "UNKNOWN",
                "Team": job.team if unique else None,
                "ControlStation": job.station if unique else None,
                "MinorModel": job.model if unique else None,
                "CustomerCode": job.customer if unique else None,
                "ParentSoi": job.parent_soi if unique else None,
                "IsRework": job.is_rework if unique else None,
                "FirstAvailableUtc": facts.earliest if unique else None,
                "ActualStartUtc": facts.actual_start if unique else None,
                "ActualCompleteUtc": facts.actual_complete if unique else None,
                "SourceEvidenceRef": dataset + "#" + ",".join(map(str, facts.ordinals)),
            },
        )


def census_jobs(snapshot):
    return dict(_census_jobs_rows(snapshot))


census_jobs.iter_rows = _census_jobs_rows


# Declaring coverage lets the framework defer incomplete tables without building
# several hundred thousand partial rows just to discover that columns are absent.
census_aircraft.columns = (
    "Site",
    "Program",
    "CustomerCode",
    "MinorModel",
    "SourceRows",
    "DuplicateSourceRows",
    "CensusJobs",
    "StatusCountsJson",
    "ScopeAdmission",
    "ScopeReason",
)
census_jobs.columns = (
    "Site",
    "Program",
    "LineNumber",
    "Soi",
    "Revision",
    "Operation",
    "EffectiveFromDate",
    "EffectiveToDate",
    "Description",
    "SourceStatus",
    "StatusClass",
    "Team",
    "ControlStation",
    "MinorModel",
    "CustomerCode",
    "ParentSoi",
    "IsRework",
    "FirstAvailableUtc",
    "ActualStartUtc",
    "ActualCompleteUtc",
    "SourceEvidenceRef",
)


def aircraft_disposition_counts(snapshot):
    """Count the sealed disposition of each census job once, including anchors."""
    book = snapshot.dispositions
    counts = {line: Counter() for line in snapshot.census.lines}
    if book.keys() != snapshot.census.by_id.keys():
        raise SqlError("PROJECTION_KEY_MISMATCH")
    for key, job in snapshot.census.jobs.items():
        row = counts[key.line]
        state = book[job.job_id]
        row[state] += 1
        if state == "ADMITTED":
            row["executable_only"] += book.executable_only_any(job.job_id)
            row["conditional"] += book.conditional_any(job.job_id)
    sid = snapshot.id
    return {
        (sid, line): {
            "AdmittedOpenJobs": row["ADMITTED"],
            "VerifiedCompleteJobs": row["VERIFIED_COMPLETE"],
            "BlockedJobs": row["BLOCKED"],
            "QuarantinedJobs": row["QUARANTINED"],
            "ExcludedJobs": row["EXCLUDED"],
            "ExecutableOnlyJobs": row["executable_only"],
            "ConditionalJobs": row["conditional"],
        }
        for line, row in counts.items()
    }


aircraft_disposition_counts.columns = (
    "AdmittedOpenJobs",
    "VerifiedCompleteJobs",
    "BlockedJobs",
    "QuarantinedJobs",
    "ExcludedJobs",
    "ExecutableOnlyJobs",
    "ConditionalJobs",
)


_EMPTY_REASONS = canonical_bytes(()).decode()


def _reason_json(reasons):
    """An empty immutable reason tuple has a single wire value across all rows."""
    if type(reasons) is tuple and not reasons:
        return _EMPTY_REASONS
    return canonical_bytes(reasons).decode()


def _job_dispositions_rows(snapshot, ids=None):
    """Keep flags separate from the winning disposition and retain every lower-priority reason."""
    book = snapshot.dispositions
    if book.keys() != snapshot.census.by_id.keys():
        raise SqlError("PROJECTION_KEY_MISMATCH")
    sid = snapshot.id
    for ident in book if ids is None else ids:
        state = book[ident]
        winning = book.reasons(ident, state)
        if not winning and state not in {"VERIFIED_COMPLETE", "ADMITTED"}:
            raise SqlError("PROJECTION_REASON_MISSING")
        executable_only = book.reasons(ident, "executable_only")
        yield (
            (sid, ident),
            {
                "Disposition": state,
                "FirstReasonCode": winning[0].partition(":")[0] if winning else None,
                "ReasonsJson": _reason_json(book.reasons(ident)),
                "ExecutableEligible": state == "ADMITTED" and not executable_only,
                "ExecutableOnlyReasonsJson": _reason_json(executable_only),
                "ConditionalReasonsJson": _reason_json(book.reasons(ident, "conditional")),
            },
        )


def job_dispositions(snapshot):
    return dict(_job_dispositions_rows(snapshot))


job_dispositions.iter_rows = _job_dispositions_rows


job_dispositions.columns = (
    "Disposition",
    "FirstReasonCode",
    "ReasonsJson",
    "ExecutableEligible",
    "ExecutableOnlyReasonsJson",
    "ConditionalReasonsJson",
)
job_dispositions.requires = ("graph", "parts")


class _SchemaColumns(Mapping):
    """Use the same validated DDL order as bulk inserts, loading the catalog on first access."""

    def __iter__(self):
        return iter(S05_INSERT_ORDER)

    def __len__(self):
        return len(S05_INSERT_ORDER)

    def __getitem__(self, table):
        from focus.data import projections

        if table not in S05_INSERT_ORDER:
            raise KeyError(table)
        return projections._layout(table)[0]


COLUMNS: Mapping[str, tuple[str, ...]] = _SchemaColumns()
type WorkProjection = Mapping[str, tuple[tuple[object, ...], ...]]


def register_work_projections(sections):
    """Install only the writers present at this admission revision in the caller's scoped registry."""
    from focus.data import projections

    if "durations" in sections:
        from focus.data.duration_projection import register_duration_projections

        register_duration_projections()
    if "cs_facts" in sections:
        from focus.data.calendar_projection import register_calendar_projections

        if "calendars" not in sections:
            raise SqlError("PROJECTION_KEY_MISMATCH")
        register_calendar_projections()
    if "graph" in sections or "parts" in sections:
        from focus.data.graph_projection import register_graph_projections

        if not {"graph", "parts"} <= sections.keys():
            raise SqlError("PROJECTION_KEY_MISMATCH")
        register_graph_projections()
    if not (
        "inspections" in sections or "phase_index" in sections or {"phases", "graph"} <= sections.keys()
    ):
        return False

    from focus.data.phase_projection import inspection_job_columns, register_phase_projections

    required = {"durations", "cs_facts", *inspection_job_columns.requires}
    if not required <= sections.keys():
        raise SqlError("PROJECTION_KEY_MISMATCH")
    register_phase_projections()
    # A new column, nullable or required, must never be silently set to NULL.
    for table in S05_INSERT_ORDER:
        writer = projections._writers()[table]
        owners = Counter(writer.key_columns)
        for provider in writer.column_providers:
            owners.update(provider.columns)
        if owners != Counter(COLUMNS[table]):
            raise SqlError("PROJECTION_COLUMN_MISMATCH")
    return True


def project_work(snapshot) -> WorkProjection:
    """Return just S05, without projecting qualification decisions or economics."""
    from focus.data import projections

    rows = projections.projection_rows(snapshot, work_only=True)
    if rows.keys() != COLUMNS.keys():
        raise SqlError("PROJECTION_INCOMPLETE")
    return {table: tuple(tuple(row.values()) for row in rows[table]) for table in S05_INSERT_ORDER}


def _records(work):
    if work.keys() != COLUMNS.keys():
        raise SqlError("PROJECTION_INCOMPLETE")
    result = {}
    for table, columns in COLUMNS.items():
        if any(len(row) != len(columns) for row in work[table]):
            raise SqlError("PROJECTION_COLUMN_MISMATCH")
        result[table] = [dict(zip(columns, row, strict=True)) for row in work[table]]
    return result


def manifest(work: WorkProjection) -> dict[str, tuple[int, str]]:
    """Use the same typed digest framing and primary key order as the source run seal."""
    from focus.data import projections

    sealed = projections.projection_manifest(_records(work))
    return {t.table: (t.rows, t.sha256) for t in sealed.tables}


def write_work_projection(conn, work: WorkProjection, *, catalog=None) -> None:
    """Insert S05 alone using the common writer. The caller owns the transaction."""
    from focus.data import projections

    rows = _records(work)
    if not rows["focus.SnapshotAircraft"]:
        raise SqlError("PROJECTION_INCOMPLETE")
    sid = rows["focus.SnapshotAircraft"][0]["SnapshotId"]
    sealed = projections.projection_manifest(rows)
    with closing(conn.cursor()) if hasattr(conn, "cursor") else nullcontext(conn) as cursor:
        projections.write_projections(cursor, sid, rows, sealed, catalog or projections._catalog())
