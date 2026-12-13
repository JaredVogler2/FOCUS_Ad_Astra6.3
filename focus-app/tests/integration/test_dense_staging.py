"""Proof that the independently typed readback gate can consume both dense transports."""

from collections import Counter
from dataclasses import replace
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import dense_snapshot, snapshot_builder, staging_snapshot
from focus.data.sql import SqlError
from focus.data.staging_snapshot import load_staging_snapshot
from focus.engine.max.optimizer.orchestrator import solve
from focus.engine.model import EngineContext
from focus.ids import digest_id
from focus.validation.plan import validate
from focus.validation.publication import ArtifactBindings, artifact_bytes, validate_artifact
from tests.integration.validator_cases import prepare


@pytest.fixture(scope="module", params=[dense_snapshot.NAME, dense_snapshot.SHARED])
def trial(tmp_path_factory, request):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(snapshot_builder, "_DENSE_JOBS", 1)
        if request.param == dense_snapshot.SHARED:
            patch.setattr(snapshot_builder, "_SHARED_JOBS", 1)
        services, snap = prepare(tmp_path_factory.mktemp("dense-stager"))
    assert dense_snapshot.wire_encoding(snap.payload.raw) == request.param
    return replace(services, settings=replace(services.settings, role="stager")), snap


def test_dense_stager_preserves_v1_facts_in_small_batches(trial, monkeypatch):
    services, snap = trial
    logical = strict_loads(b"".join(dense_snapshot.blocks(snap.payload.raw)))
    reference = staging_snapshot._sections(logical["sections"], snap.policy)
    census = staging_snapshot._census(logical)
    original = staging_snapshot._StagerBatches.__call__
    consumed = Counter()

    def bounded(batches, path, rows):
        assert len(rows) <= 7
        consumed[path] += len(rows)
        original(batches, path, rows)
        # The callback must have already converted every row.
        rows.clear()

    monkeypatch.setattr(dense_snapshot, "_BATCH", 7)
    monkeypatch.setattr(dense_snapshot, "_READ", 1024)
    monkeypatch.setattr(staging_snapshot._StagerBatches, "__call__", bounded)
    monkeypatch.setattr(staging_snapshot, "_sections", lambda *_: pytest.fail("loaded full tree"))
    cut = load_staging_snapshot(services, snap.id)
    assert cut.sections == reference
    assert set(consumed) == staging_snapshot._StagerBatches.paths
    assert consumed["census", "jobs"] == len(census.by_id) > 7
    assert cut.census == census
    assert consumed["sections", "graph", "edges"] == len(snap.sections["graph"].edges) > 7
    assert (
        consumed["sections", "pools", "book", "member_rows"]
        == len(snap.sections["pools"].book.member_rows)
        > 7
    )
    assert cut.census.lines == snap.census.lines
    assert cut.census.verified_complete == snap.census.verified_complete
    assert dict(cut.dispositions) == dict(snap.dispositions)
    assert cut.payload == snap.payload and cut.source_manifest_sha == snap.source_manifest_sha
    # Repeated references are shared within this cut. Their values must remain exact.
    phases = {p.id: p for p in cut.sections["phases"]}
    assert all(e.succ is phases[e.succ].id for e in cut.sections["graph"].edges)
    assert all(p.job is cut.census.by_id[p.job].job_id for p in phases.values())
    with pytest.raises(TypeError):
        cut.sections["durations"].estimates["forged"] = None


@pytest.mark.parametrize("purpose", ["EXECUTABLE", "FORECAST"])
def test_dense_cut_produces_the_same_final_and_readback_proofs(trial, purpose):
    services, snap = trial
    cut = load_staging_snapshot(services, snap.id)
    _, plan, final = solve(
        EngineContext.from_snapshot(snap, purpose), max_moves=0, max_repairs=0, solver_enabled=False
    )
    assert final.valid and validate(cut, cut.policy, plan, kind="FINAL") == final
    raw = artifact_bytes(snap, snap.policy, plan)
    assert raw == artifact_bytes(cut, cut.policy, plan)
    bindings = ArtifactBindings.from_plan(
        snap, snap.policy, plan, stage_id=digest_id("STG", (snap.scope, "dense"))
    )
    damaged = strict_loads(raw)
    damaged["hard_edges"].pop()
    for payload, valid in ((raw, True), (canonical_bytes(damaged), False)):
        expected, actual = (
            validate_artifact(
                payload, kind="READBACK", expected=bindings, snapshot=instance, policy=snap.policy
            )
            for instance in (snap, cut)
        )
        assert actual == expected and actual.valid is valid
        if valid:
            assert not actual.required_skips and not actual.violations
        else:
            assert "GRAPH_LINEAGE_MISMATCH" in {v.code for v in actual.violations}


@pytest.mark.parametrize(
    "problem",
    [
        "omitted",
        "empty_wrong_type",
        "corrupt_edge",
        "wrong_tag",
        "extra_pool_field",
        "duplicate_job",
        "wrong_line",
        "wrong_identity",
        "wrong_count",
        "invalid_timestamp",
        "wrong_job_container",
        "invalid_reason",
    ],
)
def test_dense_stager_fails_closed_before_exposing_a_partial_cut(trial, monkeypatch, problem):
    services, snap = trial
    header, raw, run, policy, encoded = staging_snapshot._rows(
        services.repositories, snap.scope, snap.id
    )
    # Rebind the documented digests to exercise checks beyond the transport checksum.
    manifest = strict_loads(encoded)
    if problem == "wrong_tag":
        manifest["snapshot"].pop("encoding")
    else:
        logical = strict_loads(b"".join(dense_snapshot.blocks(raw)))
        data = logical["sections"]
        jobs = logical["census"]["jobs"]
        if problem == "omitted":
            data["durations"].pop("progress")
        elif problem == "empty_wrong_type":
            data["durations"]["progress"] = {}
        elif problem == "extra_pool_field":
            data["pools"]["book"]["unknown"] = True
        elif problem == "duplicate_job":
            jobs[-1]["job_id"] = jobs[0]["job_id"]
        elif problem == "wrong_line":
            logical["census"]["lines"].append(99999)
        elif problem == "wrong_identity":
            jobs[-1]["soi"] += " "
        elif problem == "wrong_count":
            jobs.pop()
        elif problem == "invalid_timestamp":
            jobs[-1]["actual_start"] = "2026-10-26T05:00:00"
        elif problem == "wrong_job_container":
            logical["census"]["jobs"] = {}
        elif problem == "invalid_reason":
            jobs[-1]["conditional"] = [False]
        else:
            data["graph"]["edges"][-1]["lag_minutes"] = True
        raw = dense_snapshot.encode(logical, shared=raw.startswith(dense_snapshot.SHARED_START))
    digest = sha256(raw).hexdigest()
    manifest["snapshot"]["content_sha"] = digest
    encoded = canonical_bytes(manifest)
    run = replace(run, manifest_sha=sha256(encoded).hexdigest())
    monkeypatch.setattr(staging_snapshot, "_rows", lambda *_: (header, raw, run, policy, encoded))
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        load_staging_snapshot(services, "SNP-" + digest)
