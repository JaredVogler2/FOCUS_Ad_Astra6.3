"""A237. Every S05 column has one owner and every admitted source cut is reproducible."""

from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import yaml

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import projections
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.fixture_store import FixtureStore
from focus.data.graph_projection import REWORK
from focus.data.phase_projection import EDGE, PHASE, inspection_job_columns
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.data.work_projection import (
    COLUMNS,
    S05_INSERT_ORDER,
    manifest,
    project_work,
    register_work_projections,
    write_work_projection,
)
from focus.ids import digest_id
from focus.policy import load_policy_set

JOB = "focus.SnapshotJob"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def snapshot(tmp_path_factory):
    cfg = load_settings({})
    store = FixtureStore(tmp_path_factory.mktemp("complete-work"))
    repo = Sources(store, clock=FIXTURE_CLOCK)
    deps = Dependencies(cfg, load_policy_set(cfg), repo, Snapshots(store))
    request = AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "complete-work")
    result = acquire_admit(request, deps)
    assert result.head_moved, result.reject_code
    return rebuild_from_run(
        result.run_id, repo, deps.policy, request.code_ref, settings=cfg, policy_set=deps.policy_set
    )


@pytest.fixture(scope="module")
def work(snapshot):
    return project_work(snapshot)


def _records(work, table):
    return [dict(zip(COLUMNS[table], row, strict=True)) for row in work[table]]


def test_work_projection_covers_every_column(snapshot, work):
    spec = yaml.safe_load((ROOT / "schema/tables/05_focus_snapshot_work.yaml").read_bytes())
    tables = {t["name"]: t for t in spec["tables"]}
    assert tuple(work) == tuple(COLUMNS) == S05_INSERT_ORDER
    assert work.keys() == tables.keys() and len(work) == 12
    with projections._scoped_writers() as registry:
        assert register_work_projections(snapshot.sections)
        assert register_work_projections(snapshot.sections)
        for name, table in tables.items():
            fields = [col.split("|")[0] for col in table["columns"]]
            names = tuple(col.split()[0] for col in fields)
            assert COLUMNS[name] == names
            writer = registry[name]
            owners = Counter(writer.key_columns)
            for provider in writer.column_providers:
                owners.update(provider.columns)
            assert owners == Counter(names)
            assert set(owners.values()) == {1}
            assert work[name]
            for row in work[name]:
                for value, column in zip(row, fields, strict=True):
                    if "NOT NULL" in column:
                        assert value is not None, (name, column)
    assert not projections.provider_registered(PHASE)
    current = projections.projection_rows(snapshot)
    common = projections.projection_manifest(current)
    assert manifest(work) == {d.table: (d.rows, d.sha256) for d in common.tables if d.table in work}
    for name in work:
        assert _records(work, name) == current[name]


def test_job_endpoints_effort_and_release_branches(work):
    jobs = {r["Soi"]: r for r in _records(work, JOB)}
    phases = _records(work, PHASE)
    index = {p["PhaseId"]: p for p in phases}
    root = jobs["DEMO-1303-ROOT3"]
    assert root["IpHoldStatus"] == "SOURCED"
    assert root["FinalQaRequired"] and root["InProcessQaRequired"]
    assert strict_loads(root["OtherBuyoffsJson"]) == ["ODAUNITMEMBER"]
    main = [p for p in phases if p["JobId"] == root["JobId"]]
    assert [(p["PhaseKind"], p["ElapsedMinutes"], p["CrewDemand"]) for p in main] == [
        ("WORK", 40, 2),
        ("IP_QA", 20, 1),
        ("WORK", 40, 2),
        ("IP_QA", 25, 1),
        ("WORK", 20, 2),
        ("FINAL_QA", 45, 1),
        ("OTHER_BUYOFF", 20, 1),
        ("RELEASE", 0, 0),
    ]
    assert [
        (p["HoldAfterWorkMinutes"], p["HoldEvidenceRef"]) for p in main if p["PhaseKind"] == "IP_QA"
    ] == [(40, "FIXTURE-OP-0040"), (80, "FIXTURE-OP-0080")]
    assert (
        root["StandardPersonMinutes"]
        == sum(p["StandardPersonMinutes"] for p in main if p["PhaseKind"] == "WORK")
        == 200
    )
    assert main[0]["PhaseId"] == root["StartPhaseId"] and main[-1]["PhaseId"] == root["FinishPhaseId"]
    edges = _records(work, EDGE)
    assert {e["FromNodeId"] for e in edges if e["ToNodeId"] == root["FinishPhaseId"]} == {
        main[5]["PhaseId"],
        main[6]["PhaseId"],
    }
    assert {e["FromNodeId"] for e in edges if e["ToNodeId"] == root["StartPhaseId"]} == {
        jobs["DEMO-1303-NC3"]["FinishPhaseId"],
        jobs["DEMO-1303-PU3"]["FinishPhaseId"],
    }
    started = jobs["DEMO-1304-ROOT4"]
    assert index[started["StartPhaseId"]]["ElapsedMinutes"] == started["RemainingElapsedMinutes"] == 60
    anchor = jobs["DEMO-1301-DONE1"]
    assert anchor["StartPhaseId"] == anchor["FinishPhaseId"]
    assert index[anchor["FinishPhaseId"]]["Status"] == "COMPLETE"


def test_no_buyoff_row_preserves_null_evidence(snapshot):
    sections = snapshot.sections
    facts = sections["inspections"]
    ident = snapshot.census.job_index[1305, "DEMO-1305-NEXT5"]
    trigger = replace(facts.triggers[ident], has_buyoff_row=False, ip_hold_status=None, evidence=())
    facts = replace(facts, triggers={**facts.triggers, ident: trigger})
    revised = replace(snapshot, sections={**sections, "inspections": facts})
    row = inspection_job_columns(revised)[snapshot.id, ident]
    assert not row["FinalQaRequired"] and not row["InProcessQaRequired"]
    assert row["IpHoldStatus"] is row["OtherBuyoffsJson"] is None


def test_missing_or_wrong_endpoint_and_cross_line_edge_are_rejected(snapshot):
    sections = snapshot.sections
    index = sections["phase_index"]
    graph = sections["graph"]
    ident = snapshot.census.job_index[1303, "DEMO-1303-ROOT3"]
    other = snapshot.census.job_index[1305, "DEMO-1305-ROOT5"]
    crossed = replace(index, starts={**index.starts, ident: index.start_node(other)})
    edge = next(e for e in graph.edges if e.rule == "REWORK_INJECTED")
    succ = index.start_node(other)
    moved = replace(
        edge, succ=succ, id=digest_id("EDG", (edge.pred, succ, edge.type, edge.lag_minutes, edge.rule))
    )
    for changed in (
        {"phase_index": crossed},
        {"phases": tuple(p for p in sections["phases"] if p.id != index.finish_node(ident))},
        {"role_demands": {**sections["role_demands"], index.start_node(other): ()}},
        {"graph": replace(graph, edges=(*graph.edges, moved))},
    ):
        with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
            project_work(replace(snapshot, sections={**sections, **changed}))


def test_revision_five_is_not_backfilled_and_partial_inspections_fail(snapshot):
    sections = dict(snapshot.sections)
    for name in ("phase_index", "role_demands", "inspections"):
        with pytest.raises(SqlError, match="PROJECTION_KEY_MISMATCH"):
            project_work(replace(snapshot, sections={k: v for k, v in sections.items() if k != name}))
    for name in ("phase_index", "inspections", "role_demands", "phases"):
        del sections[name]
    sections["graph"] = replace(sections["graph"], edges=())
    legacy = replace(snapshot, sections=sections)
    rows = projections.projection_rows(legacy)
    assert set(rows).isdisjoint({JOB, REWORK, PHASE, EDGE})
    assert set(S05_INSERT_ORDER).difference(rows) == {JOB, REWORK, PHASE, EDGE}
    with pytest.raises(SqlError, match="PROJECTION_INCOMPLETE"):
        project_work(legacy)


def test_manifest_and_bulk_writer_share_schema_and_never_commit(snapshot, work, monkeypatch):
    seen = []

    def insert(cursor, catalog, table, records, *, batch_rows, common_id):
        rows = list(records)
        assert len(rows) == len(work[table])
        assert common_id == snapshot.id and batch_rows == 10000
        assert all(tuple(row) == COLUMNS[table] for row in rows)
        seen.append(table)
        return SimpleNamespace(rows=len(rows))

    monkeypatch.setattr(projections, "bulk_insert", insert)
    conn = Mock()
    with pytest.raises(SqlError, match="PROJECTION_COLUMN_MISMATCH"):
        write_work_projection(conn, {**work, PHASE: (work[PHASE][0][:-1],)})
    assert not seen
    write_work_projection(conn, work)
    assert tuple(seen) == S05_INSERT_ORDER
    conn.commit.assert_not_called()
    conn.rollback.assert_not_called()
    conn.cursor.return_value.close.assert_called_once()
    assert manifest({**work, JOB: work[JOB][::-1]}) == manifest(work)
    with pytest.raises(SqlError, match="DUPLICATE_PROJECTION_KEY"):
        manifest({**work, JOB: (*work[JOB], work[JOB][0])})
