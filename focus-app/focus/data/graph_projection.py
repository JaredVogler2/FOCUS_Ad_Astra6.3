"""S05 job ancestry, rework and material releases. Phase endpoints arrive from quality."""

from focus.codec import canonical_bytes
from focus.data import projections
from focus.data.sql import SqlError
from focus.data.work_projection import _reason_json, job_dispositions
from focus.ids import digest_id

REWORK = "focus.SnapshotReworkLink"
MILESTONE = "focus.SnapshotReleaseMilestone"
SHORTAGE = "focus.SnapshotPartShortage"
_MISMATCH = "PROJECTION_KEY_MISMATCH"


def _check_job(census, ident, line, soi):
    job = census.by_id.get(ident)
    if job is None or job.key.line != line or job.key.native_id != soi:
        raise SqlError(_MISMATCH)


def _rework_index(snapshot):
    graph = snapshot.sections["graph"]
    run = snapshot.source_run_id
    classification = digest_id("DS", (run, "rework_classification"))
    allowed = {digest_id("DS", (run, "neo_graph_rework")), classification}
    result = {}
    for link in graph.rework_links:
        _check_job(snapshot.census, link.child_job, link.line, link.child_soi)
        if link.root_job is not None:
            _check_job(snapshot.census, link.root_job, link.line, link.root_soi)
            if link.link_status == "UNRESOLVED":
                raise SqlError(_MISMATCH)
        elif link.root_soi is not None or link.link_status != "UNRESOLVED":
            raise SqlError(_MISMATCH)
        if not link.evidence or any(
            ref.source_run_id != run or ref.dataset_id not in allowed for ref in link.evidence
        ):
            raise SqlError(_MISMATCH)
        if (
            link.rework_class is not None
            or link.defect_origin_team is not None
            or link.child_job in graph.classification_refs
        ) and not any(ref.dataset_id == classification for ref in link.evidence):
            raise SqlError(_MISMATCH)
        if link.child_job in result:
            raise SqlError("DUPLICATE_PROJECTION_KEY")
        result[link.child_job] = link
    if not graph.classification_refs.keys() <= result.keys():
        raise SqlError(_MISMATCH)
    return result


def _graph_job_columns_rows(snapshot, ids=None):
    """Parent-chain root and sourced classification are independent of the NEO gate."""
    from focus.data.parts import root_index

    links = projections.shared(snapshot, _rework_index)
    census = snapshot.census
    roots = root_index(census.parent_of)
    sid = snapshot.id
    for ident in census.by_id if ids is None else ids:
        job = census.by_id[ident]
        root = roots[ident]
        link = links.get(ident)
        yield (
            (sid, ident),
            {
                "RootSoi": census.by_id[root].key.native_id
                if root is not None and job.ordinal is not None
                else None,
                "ReworkClass": link.rework_class if link else None,
                "DefectOriginTeam": link.defect_origin_team if link else None,
            },
        )


def graph_job_columns(snapshot):
    return dict(_graph_job_columns_rows(snapshot))


graph_job_columns.iter_rows = _graph_job_columns_rows


graph_job_columns.columns = ("RootSoi", "ReworkClass", "DefectOriginTeam")
graph_job_columns.requires = ("graph", "parts")


def _links(snapshot, *, ordered=False):
    refs = snapshot.sections["graph"].classification_refs
    links = projections.shared(snapshot, _rework_index)
    for child in sorted(links) if ordered else links:
        link = links[child]
        yield (
            (child,),
            {
                "LineNumber": link.line,
                "ChildSoi": link.child_soi,
                "RootSoi": link.root_soi,
                "ParentSoi": link.parent_soi,
                "RootJobId": link.root_job,
                "ReworkClass": link.rework_class,
                "ChildSourceStatus": link.child_source_status,
                "LinkStatus": link.link_status,
                "InjectionBasis": link.injection_basis,
                "DefectOriginTeam": link.defect_origin_team,
                "ReasonsJson": _reason_json(link.reasons),
                "EvidenceRef": refs.get(child),
            },
        )


def _milestones(snapshot):
    run = snapshot.source_run_id
    events = digest_id("DS", (run, "part_events"))
    active = digest_id("DS", (run, "etracs_active"))
    graph = snapshot.sections["graph"]
    if graph.release_milestones != snapshot.sections["parts"].releases:
        raise SqlError(_MISMATCH)
    for release in graph.release_milestones:
        if (
            release.kind != "PART"
            or release.id != digest_id("REL", ("PART", release.line, release.record_id))
            or release.native_key != f"R:PART:{release.record_id}"
            or not release.evidence
            or release.evidence[0].dataset_id != active
            or any(e.source_run_id != run for e in release.evidence)
            or any(e.dataset_id != events for e in release.evidence[1:])
        ):
            raise SqlError(_MISMATCH)
        yield (
            (release.id,),
            {
                "NativeKey": release.native_key,
                "Kind": release.kind,
                "LineNumber": release.line,
                "Label": release.label,
                "ReleaseStatus": release.status,
                "FloorPrecision": release.precision,
                "ForecastFloorUtc": release.forecast_at,
                "ReadyAtUtc": release.ready_at,
                "ReopenedAtUtc": release.reopened_at,
                "SourceRecordId": release.record_id,
                "ScopeJobIdsJson": canonical_bytes(release.scope_keys).decode(),
                "ReasonCodesJson": canonical_bytes(release.reasons).decode(),
                "EvidenceRefsJson": canonical_bytes(release.evidence).decode(),
            },
        )


def _shortages(snapshot):
    from focus.data.parts import root_chain

    parts = snapshot.sections["parts"]
    census = snapshot.census
    active = digest_id("DS", (snapshot.source_run_id, "etracs_active"))
    lines = set(census.lines)
    releases = {r.id: r for r in parts.releases}
    status = {
        "CONFIRMED": "RECEIVED",
        "CONDITIONAL": "LINKED",
        "REVOKED": "REOPENED",
        "UNKNOWN": "UNKNOWN_ECD",
    }
    for row in parts.shortages:
        if (
            row.line not in lines
            or row.evidence.dataset_id != active
            or row.evidence.source_run_id != snapshot.source_run_id
        ):
            raise SqlError(_MISMATCH)
        if row.status == "UNRESOLVED_USED_ON":
            if (
                row.used_on_job is not None
                or row.root_job is not None
                or row.release_id is not None
                or row.scope_keys
                or (row.line, row.used_on) in census.job_index
            ):
                raise SqlError(_MISMATCH)
        else:
            _check_job(census, row.used_on_job, row.line, row.used_on)
            release = releases.pop(row.release_id, None)
            chain, cyclic = root_chain(row.used_on_job, census.parent_of)
            if (
                release is None
                or release.record_id != row.record_id
                or release.line != row.line
                or release.scope_keys != row.scope_keys
                or not release.evidence
                or release.evidence[0] != row.evidence
                or release.reasons != row.reasons
                or release.reopened_at != row.reopened_at
                or row.root_job != (None if cyclic else chain[-1])
                or tuple(ident for ident in chain if ident not in census.verified_complete)
                != row.scope_keys
                or status.get(release.status) != row.status
            ):
                raise SqlError(_MISMATCH)
        yield (
            (row.record_id,),
            {
                "LineNumber": row.line,
                "ItemNumber": row.item_number,
                "UsedOnSoi": row.used_on,
                "UsedOnJobId": row.used_on_job,
                "RootJobId": row.root_job,
                "ScopeJobCount": len(row.scope_keys),
                "ShortageStatus": row.status,
                "EcdDate": row.ecd,
                "EtaUtc": row.eta_at,
                "ReceivedAtUtc": row.received_at,
                "ReopenedAtUtc": row.reopened_at,
                "ReleaseMilestoneId": row.release_id,
                "SourceReasonCode": row.source_reason_code,
                "SourceTeam": row.source_team,
                "CreatedDate": row.created,
                "ReasonCodesJson": canonical_bytes(row.reasons).decode(),
                "SourceEvidenceRef": f"{active}#{row.evidence.ordinal}",
            },
        )
    if releases:
        raise SqlError(_MISMATCH)


def register_graph_projections():
    for table, records in ((REWORK, _links), (MILESTONE, _milestones), (SHORTAGE, _shortages)):
        projections.register_complete_projection(table, records, graph_job_columns.requires)
    table = "focus.SnapshotJob"
    writer = projections._writers()[table]
    for provider in (graph_job_columns, job_dispositions):
        if provider not in writer.column_providers:
            projections.register_columns(table, provider)
