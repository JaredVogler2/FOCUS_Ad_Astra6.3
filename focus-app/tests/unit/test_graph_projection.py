"""Graph and material projections preserve same-cut evidence, identity and job reasons."""

from dataclasses import replace

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.graph_projection import MILESTONE, REWORK, SHORTAGE, graph_job_columns
from focus.data.readiness import DispositionBook
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.data.work_projection import job_dispositions
from focus.ids import digest_id
from focus.policy import load_policy_set


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("sealed-graph"))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    req = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "source-graph")
    result = acquire_admit(req, deps)
    assert result.head_moved
    return rebuild_from_run(
        result.run_id, repo, deps.policy, req.code_ref, settings=cfg, policy_set=deps.policy_set
    )


def _project(snapshot, **overrides):
    sections = {name: snapshot.sections[name] for name in ("graph", "parts")}
    return projections.projection_rows(replace(snapshot, sections={**sections, **overrides}))


def test_pre_inspection_graph_defers_fk_children_but_keeps_part_evidence(snapshot):
    rows = _project(snapshot)
    manifest = projections.projection_manifest(rows)
    assert {d.table: d.rows for d in manifest.tables} == {MILESTONE: 1, SHORTAGE: 1}
    assert {"focus.SnapshotJob", REWORK, "focus.SnapshotEdge"} <= set(manifest.deferred_tables)
    assert rows[SHORTAGE][0]["SourceEvidenceRef"] == (
        digest_id("DS", (snapshot.source_run_id, "etracs_active")) + "#0"
    )
    stored = projections.projection_fixture_rows(rows)
    projections.verify_projections(stored, snapshot.id, manifest)
    stored[MILESTONE][0]["ForecastFloorUtc"] = "2026-10-28T03:59:00Z"
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        projections.verify_projections(stored, snapshot.id, manifest)


@pytest.mark.parametrize("missing", ["parts", "graph"])
def test_one_sided_graph_section_fails(snapshot, missing):
    sections = {k: v for k, v in snapshot.sections.items() if k != missing}
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        projections.projection_rows(replace(snapshot, sections=sections))


def test_duplicate_and_mismatched_rework_keys_fail(snapshot):
    graph = snapshot.sections["graph"]
    first, second = graph.rework_links
    for invalid, code in (
        (replace(first, line=1305), "PROJECTION_KEY_MISMATCH"),
        (replace(first, root_soi=second.child_soi), "PROJECTION_KEY_MISMATCH"),
        (
            replace(first, evidence=(snapshot.sections["parts"].shortages[0].evidence,)),
            "PROJECTION_KEY_MISMATCH",
        ),
        (replace(first, evidence=first.evidence[:1]), "PROJECTION_KEY_MISMATCH"),
        (second, "DUPLICATE_PROJECTION_KEY"),
    ):
        topology = replace(graph.topology, rework_links=(invalid, second))
        with pytest.raises(SqlError, match=code):
            graph_job_columns(replace(snapshot, sections={"graph": replace(graph, topology=topology)}))


def test_shortage_must_match_scope_ancestry_status_and_release(snapshot):
    parts = snapshot.sections["parts"]
    graph = snapshot.sections["graph"]
    (row,) = parts.shortages
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(snapshot, graph=replace(graph, release_milestones=()))
    with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
        _project(snapshot, parts=replace(parts, shortages=()))
    for changed in (
        replace(row, used_on=row.used_on + " "),
        replace(row, root_job=row.used_on_job),
        replace(row, scope_keys=row.scope_keys[:1]),
        replace(row, status="RECEIVED"),
        replace(row, evidence=replace(row.evidence, ordinal=1)),
        replace(row, release_id=None),
    ):
        with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
            _project(snapshot, parts=replace(parts, shortages=(changed,)))


def test_cyclic_parent_chain_does_not_claim_root(snapshot):
    census = snapshot.census
    (part,) = snapshot.sections["parts"].shortages
    parents = {**census.parent_of, part.root_job: part.used_on_job}
    jobs = graph_job_columns(replace(snapshot, census=replace(census, parent_of=parents)))
    assert all(jobs[snapshot.id, ident]["RootSoi"] is None for ident in part.scope_keys)


def test_first_reason_uses_winning_disposition_and_keeps_lower_priority_reasons(snapshot):
    census = snapshot.census
    job = census.job_index[1305, "DEMO-1305-CHILD5"]
    book = DispositionBook.from_census(census)
    book.add(job, "BLOCKED", "PART_RELEASE_UNKNOWN: missing date")
    book.flag_conditional(job, "MATERIAL_SCOPE_UNRESOLVED")
    book.flag_executable_only(job, "PART_NOT_RECEIVED")
    book.add(job, "QUARANTINED", "REWORK_LINK_CONFLICT: conflicting roots")
    book.add(job, "QUARANTINED", "REWORK_CYCLE: parent cycle")
    book.seal()
    rows = job_dispositions(replace(snapshot, dispositions=book))
    row = rows[snapshot.id, job]
    assert row["Disposition"] == "QUARANTINED" and not row["ExecutableEligible"]
    assert row["FirstReasonCode"] == "REWORK_LINK_CONFLICT"
    assert strict_loads(row["ReasonsJson"]) == [
        "REWORK_LINK_CONFLICT: conflicting roots",
        "REWORK_CYCLE: parent cycle",
        "PART_RELEASE_UNKNOWN: missing date",
    ]
    assert strict_loads(row["ConditionalReasonsJson"]) == ["MATERIAL_SCOPE_UNRESOLVED"]
    assert strict_loads(row["ExecutableOnlyReasonsJson"]) == ["PART_NOT_RECEIVED"]
    assert all(not rows[snapshot.id, ident]["ExecutableEligible"] for ident in census.verified_complete)
