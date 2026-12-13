"""S05 phase, job endpoint and edge projections from the sealed job graph."""

from focus.codec import canonical_bytes
from focus.data import projections
from focus.data.sql import SqlError
from focus.data.work_projection import _reason_json

PHASE = "focus.SnapshotPhase"
EDGE = "focus.SnapshotEdge"
_MISMATCH = "PROJECTION_KEY_MISMATCH"


def _phase_map(snapshot):
    census = snapshot.census
    demands = snapshot.sections["role_demands"]
    nodes = {}
    for phase in snapshot.sections["phases"]:
        job = census.by_id.get(phase.job)
        if (
            job is None
            or phase.key.job != job.key
            or phase.line != job.key.line
            or demands.get(phase.id) != phase.role_demands
            or (phase.status == "COMPLETE") != (phase.job in census.verified_complete)
        ):
            raise SqlError(_MISMATCH)
        if phase.id in nodes:
            raise SqlError("DUPLICATE_PROJECTION_KEY")
        nodes[phase.id] = phase
    if nodes.keys() != demands.keys():
        raise SqlError(_MISMATCH)
    return nodes


def _inspection_job_columns_rows(snapshot, ids=None):
    census = snapshot.census
    triggers = snapshot.sections["inspections"].triggers
    index = snapshot.sections["phase_index"]
    nodes = projections.shared(snapshot, _phase_map)
    jobs = census.by_id.keys()
    if not triggers.keys() == index.starts.keys() == index.finishes.keys() == jobs:
        raise SqlError(_MISMATCH)
    sid = snapshot.id
    for ident in triggers if ids is None else ids:
        trigger = triggers[ident]
        first = nodes.get(index.start_node(ident))
        last = nodes.get(index.finish_node(ident))
        if (
            trigger.job_id != ident
            or first is None
            or last is None
            or first.job != ident
            or last.job != ident
            or first.sequence_in_job != 0
            or last.kind != "RELEASE"
            or (first is not last if ident in census.verified_complete else first.kind != "WORK")
        ):
            raise SqlError(_MISMATCH)
        yield (
            (sid, ident),
            {
                "FinalQaRequired": trigger.final_required,
                "InProcessQaRequired": trigger.ip_required,
                "IpHoldStatus": trigger.ip_hold_status,
                "OtherBuyoffsJson": canonical_bytes(trigger.other_buyoffs).decode()
                if trigger.has_buyoff_row
                else None,
                "StartPhaseId": first.id,
                "FinishPhaseId": last.id,
            },
        )


def inspection_job_columns(snapshot):
    return dict(_inspection_job_columns_rows(snapshot))


inspection_job_columns.iter_rows = _inspection_job_columns_rows


inspection_job_columns.columns = (
    "FinalQaRequired",
    "InProcessQaRequired",
    "IpHoldStatus",
    "OtherBuyoffsJson",
    "StartPhaseId",
    "FinishPhaseId",
)
inspection_job_columns.requires = ("phases", "phase_index", "role_demands", "inspections", "graph")


def _phases(snapshot, *, ordered=False):
    book = snapshot.dispositions
    previous = None
    nodes = projections.shared(snapshot, _phase_map)
    for ident in sorted(nodes) if ordered else nodes:
        phase = nodes[ident]
        if phase.job != previous:
            previous = phase.job
            blocked = _reason_json(book.reasons(phase.job))
            conditional = _reason_json(book.reasons(phase.job, "conditional"))
        demand = phase.role_demands[0] if phase.role_demands else None
        yield (
            (phase.id,),
            {
                "JobId": phase.job,
                "LineNumber": phase.line,
                "PhaseKind": phase.kind,
                "Ordinal": phase.ordinal,
                "SequenceInJob": phase.sequence_in_job,
                "IsParallelBranch": phase.is_parallel_branch,
                "BuyoffKind": phase.buyoff_kind,
                "HoldAfterWorkMinutes": phase.hold_after_work_minutes,
                "HoldEvidenceRef": phase.hold_evidence,
                "ElapsedMinutes": phase.elapsed_minutes,
                "StandardPersonMinutes": phase.standard_person_minutes,
                "ParentElapsedMinutes": phase.parent_elapsed_minutes,
                "CrewDemand": demand.count if demand else 0,
                "RoleCode": demand.role if demand else "NONE",
                "DemandTeam": demand.team if demand else None,
                "Status": phase.status,
                "BlockedReasonsJson": blocked,
                "ConditionalReasonsJson": conditional,
                "Label": phase.label,
            },
        )


def _evidence_text(edge, cache):
    # Template admission shares an immutable tuple for each source ordinal.
    # Restrict sharing to that identical tuple. Do not conflate equal-looking
    # source rows or keep evidence strings beyond this snapshot projection.
    refs = edge.evidence
    if type(refs) is tuple and not refs:
        return "[]"
    if edge.rule != "SOURCE_PNET":
        return canonical_bytes(refs).decode()
    key = id(refs)
    if key not in cache:
        text = canonical_bytes(refs).decode()
        if len(cache) >= 65536:
            return text
        cache[key] = refs, text
    return cache[key][1]


def _edges(snapshot, *, ordered=False):
    """Only a part milestone may originate an edge without a predecessor job."""
    graph = snapshot.sections["graph"]
    nodes = projections.shared(snapshot, _phase_map)
    index = snapshot.sections["phase_index"]
    parts = {r.id: r for r in graph.release_milestones}
    evidence = {}
    for edge in sorted(graph.edges, key=lambda e: e.id) if ordered else graph.edges:
        target = nodes.get(edge.succ)
        if target is None or any(e.source_run_id != snapshot.source_run_id for e in edge.evidence):
            raise SqlError(_MISMATCH)
        if edge.rule == "PART_RELEASE":
            release = parts.get(edge.pred)
            if (
                release is None
                or release.line != target.line
                or target.job not in release.scope_keys
                or target.id != index.start_node(target.job)
                or release.evidence != edge.evidence
            ):
                raise SqlError(_MISMATCH)
            predecessor = None
        else:
            source = nodes.get(edge.pred)
            if source is None or source.line != target.line:
                raise SqlError(_MISMATCH)
            predecessor = source.job
        yield (
            (edge.id,),
            {
                "FromNodeId": edge.pred,
                "ToNodeId": edge.succ,
                "FromJobId": predecessor,
                "ToJobId": target.job,
                "LineNumber": target.line,
                "EdgeType": edge.type,
                "LagMinutes": edge.lag_minutes,
                "IsHard": edge.hard,
                "Basis": edge.rule,
                "RawRelationshipType": edge.raw_type,
                "RawIsHard": edge.raw_hard,
                "ConcurrencyMode": edge.concurrency_mode,
                "BridgedTaskCount": edge.bridged_task_count,
                "EvidenceRefsJson": _evidence_text(edge, evidence),
            },
        )


def register_phase_projections():
    for table, records in ((PHASE, _phases), (EDGE, _edges)):
        projections.register_complete_projection(table, records, inspection_job_columns.requires)
    table = "focus.SnapshotJob"
    if inspection_job_columns not in projections._writers()[table].column_providers:
        projections.register_columns(table, inspection_job_columns)
