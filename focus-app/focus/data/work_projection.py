"""S05 census and disposition mappers. Inspection and job-endpoint facts arrive later."""

from collections import Counter

from focus.codec import canonical_bytes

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
    result = {}
    for line in census.lines:
        counts = census.status_counts[line]
        if None in counts:
            raise ValueError("INVALID_CENSUS_STATUS")
        source_rows = sum(counts.values())
        result[(snapshot.id, line)] = {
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


def census_jobs(snapshot):
    result = {}
    for key, job in snapshot.census.jobs.items():
        facts = snapshot.job_facts[job.job_id]
        if len(facts.ordinals) != job.row_count:
            raise ValueError("CENSUS_NOT_RECONCILED")
        unique = job.row_count == 1
        result[(snapshot.id, job.job_id)] = {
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
            "SourceEvidenceRef": snapshot.master_dataset_id + "#" + ",".join(map(str, facts.ordinals)),
        }
    return result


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
    from focus.data.sql import SqlError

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
    return {
        (snapshot.id, line): {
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


def job_dispositions(snapshot):
    """Keep flags separate from the winning disposition and retain every lower-priority reason."""
    from focus.data.sql import SqlError

    book = snapshot.dispositions
    if book.keys() != snapshot.census.by_id.keys():
        raise SqlError("PROJECTION_KEY_MISMATCH")
    result = {}
    for ident, state in book.items():
        winning = book.reasons(ident, state)
        if not winning and state not in {"VERIFIED_COMPLETE", "ADMITTED"}:
            raise SqlError("PROJECTION_REASON_MISSING")
        executable_only = book.reasons(ident, "executable_only")
        result[snapshot.id, ident] = {
            "Disposition": state,
            "FirstReasonCode": winning[0].partition(":")[0] if winning else None,
            "ReasonsJson": canonical_bytes(book.reasons(ident)).decode(),
            "ExecutableEligible": state == "ADMITTED" and not executable_only,
            "ExecutableOnlyReasonsJson": canonical_bytes(executable_only).decode(),
            "ConditionalReasonsJson": canonical_bytes(book.reasons(ident, "conditional")).decode(),
        }
    return result


job_dispositions.columns = (
    "Disposition",
    "FirstReasonCode",
    "ReasonsJson",
    "ExecutableEligible",
    "ExecutableOnlyReasonsJson",
    "ConditionalReasonsJson",
)
job_dispositions.requires = ("graph", "parts")
