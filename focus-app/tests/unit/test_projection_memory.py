"""Proof that retained memory optimizations leave every source and evidence byte intact."""

from __future__ import annotations

import gc
from dataclasses import replace
from types import SimpleNamespace
from weakref import ref

from focus.clock import FIXTURE_CLOCK
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.contracts.runs import EvidenceRef
from focus.data import acquisition, phase_projection, projections
from focus.data.fixture_store import FixtureStore
from focus.data.snapshot_builder import rebuild_from_run
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.policy import load_policy_set


def test_journal_lifetime_and_manifest_reconstruction(tmp_path, monkeypatch):
    cfg = load_settings({})
    store = FixtureStore(tmp_path)
    repo = Sources(store, clock=FIXTURE_CLOCK)
    policies = load_policy_set(cfg)
    deps = acquisition.Dependencies(cfg, policies, repo, Snapshots(store))
    request = acquisition.AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "memory-proof")
    journal, project = acquisition.read_journal, acquisition.projection_rows

    class TrackedRow(dict):
        pass

    tracked = []

    def observed(run, repo):
        result = journal(run, repo)
        # A real master capture, with only the outer mapping shell changed
        # to support weak references. Individual values may stay in facts.
        master = result.captures["master_task_list"]
        rows = tuple(TrackedRow(row) for row in master.rows)
        tracked.extend(ref(row) for row in rows)
        result.captures["master_task_list"] = replace(master, rows=rows)
        return result

    def checked(snapshot):
        gc.collect()
        assert tracked and not any(ptr() is not None for ptr in tracked)
        return project(snapshot)

    with monkeypatch.context() as patch:
        patch.setattr(acquisition, "read_journal", observed)
        patch.setattr(acquisition, "projection_rows", checked)
        accepted = acquisition.acquire_admit(request, deps)
    assert accepted.head_moved
    data = strict_loads(repo.read_evidence(accepted.run_id).manifest)
    sealed = journal(repo.read_run(accepted.run_id), repo)
    assert canonical_bytes(data["datasets"]) == canonical_bytes(sealed.entries)
    assert data["conversions"] == {} and data["gaps"] == accepted.gaps_summary
    replay = rebuild_from_run(
        accepted.run_id, repo, deps.policy, request.code_ref, settings=cfg, policy_set=policies
    )
    assert replay.id == accepted.snapshot_id
    assert (
        data["snapshot"]["projection_manifest_sha"]
        == acquisition.projection_manifest(project(replay)).sha256
    )


def test_template_evidence_reuses_exact_bytes_without_ordinal_aliasing():
    evidence = EvidenceRef(
        "DS-" + "1" * 64, 0, None, "2" * 64, "3" * 64, "4" * 64, None, None, "RUN-" + "5" * 64
    )
    cache = {}
    shared = (evidence,)
    edge = SimpleNamespace(rule="SOURCE_PNET", evidence=shared)
    first = phase_projection._evidence_text(edge, cache)
    assert first == canonical_bytes(shared).decode()
    assert phase_projection._evidence_text(edge, cache) is first
    for refs in (
        (),
        (replace(evidence, ordinal=1),),
        (replace(evidence, revision="1"),),
        (replace(evidence, revision=1),),
        (evidence, replace(evidence, ordinal=1)),
    ):
        edge.evidence = refs
        assert phase_projection._evidence_text(edge, cache) == canonical_bytes(refs).decode()
    size = len(cache)
    edge.rule = "REWORK_INJECTED"
    edge.evidence = (replace(evidence, ordinal=100),)
    assert phase_projection._evidence_text(edge, cache) == canonical_bytes(edge.evidence).decode()
    assert len(cache) == size


def test_column_sources_do_not_overlap_and_output_stays_in_schema_order(monkeypatch):
    class TrackedRows(dict):
        pass

    retained = []
    keys = [("snapshot", 5), ("snapshot", 1)]

    def first(snapshot):
        values = TrackedRows({key: {"Status": "active"} for key in keys})
        retained.append(ref(values))
        return values

    def second(snapshot):
        assert retained[0]() is None
        return {key: {"Line": 1201} for key in reversed(keys)}

    order = ("SnapshotId", "Line", "Id", "Status", "Optional")
    fields = tuple(SimpleNamespace(name=k, nullable=k == "Optional") for k in order)
    monkeypatch.setattr(projections, "_fields", lambda _: fields)
    writer = projections.ProjectionWriter("test", ("SnapshotId", "Id"), [first, second])
    rows = projections._compose(writer, SimpleNamespace(id="snapshot"))
    assert [tuple(row) for row in rows] == [order, order]
    assert [tuple(row.values()) for row in rows] == [
        ("snapshot", 1201, job, "active", None) for _, job in keys
    ]
