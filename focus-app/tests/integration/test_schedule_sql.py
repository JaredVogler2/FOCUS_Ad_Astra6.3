"""S15. Run the pre-publication scheduling worker on the isolated SQL store."""

import os
from dataclasses import replace
from hashlib import sha256
from uuid import uuid4

import pytest

from focus.codec import canonical_bytes, decode_canonical, strict_loads
from focus.config import load_settings
from focus.contracts.planning import CandidatePlan
from focus.data.runtime_store import RuntimeRepositories
from focus.economics.rate_table_store import RateTableStore
from focus.engine.projections import decision_digest
from focus.engine.schedule_cli import _launch
from focus.runtime import build_services
from focus.validation.publication import (
    ArtifactBindings,
    artifact_bytes,
    validate_artifact,
    validate_final_artifact,
)
from focus.validation.stored import persist_receipt
from tests.integration.test_economics_admission import _capture
from tests.integration.test_rate_table_sql import _load


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable source replica required"
)
def test_sql_server_scheduling_worker_candidate_and_validations(_disposable, capsys):
    # The schema smoke tests already published in the default scope. Use an
    # isolated scope to exercise a genuine first solve with no incumbent.
    cfg = load_settings({})
    scope = cfg.scope_key + ":" + uuid4().hex
    source_cfg = replace(cfg, scope_key=scope)
    # Capture both owner views through the same scope filter as every query.
    rates = RateTableStore(_disposable)
    revision = _load(rates, scope)
    assert rates.activate(scope, revision.rate_table_id, 0, "D-31") == 1
    snap, _, _ = _capture(_disposable, sql=True, cfg=source_cfg)
    assert (snap.scope, snap.site, snap.program) == (scope, cfg.site, cfg.program)
    assert all(
        e.rate_table_id == revision.rate_table_id and e.daily_rate_cents is not None
        for e in snap.sections["economics"].values()
    )
    cfg = replace(source_cfg, role="app")
    services = build_services(cfg, repositories=RuntimeRepositories(_disposable))
    repos = services.repositories
    options = {
        "source_run": snap.source_run_id,
        "purpose": "EXECUTABLE",
        "budget_seconds": 30,
        "max_moves": 0,
        "solver_enabled": False,
    }
    before = repos.heads(scope)
    assert before.executable is None and before.forecast is None
    result = _launch(services, options)
    assert result["status"] == "ok", result.get("code")
    assert repos.heads(scope) == before
    worker = repos.worker_runs.get(result["worker_run_id"], scope_key=scope, requested_by=None)
    assert worker.kind == "schedule" and worker.status == "completed"
    assert worker.request_payload == canonical_bytes(options)
    assert worker.result_receipt == canonical_bytes(result)

    candidate_id = result["candidate_id"]
    raw = repos.plans.read_candidate(scope, candidate_id)
    sha = sha256(raw).hexdigest()
    assert candidate_id == "CND-" + sha
    candidate = decode_canonical(
        canonical_bytes({**strict_loads(raw), "id": candidate_id, "sha": sha}), CandidatePlan
    )
    assert candidate.snapshot_id == snap.id and candidate.purpose == options["purpose"]
    assert candidate.receipt["worker_run_id"] == worker.run_id
    assert candidate.receipt["source_run_id"] == snap.source_run_id
    assert candidate.receipt["decision_digest"] == decision_digest(candidate)
    assert len(candidate.dispositions) == len(snap.census.jobs)
    assert {d["job"] for d in candidate.dispositions} == set(snap.census.by_id)
    assert len(candidate.aircraft_outcomes) == len(snap.census.lines)
    assert len(candidate.assignments) == result["assignments"] > 0
    assert len(candidate.duties) == result["duties"] > 0
    # Check the searchable S08 columns separately from the sealed bytes.
    with _disposable.transaction() as cur:
        cur.execute(
            f"""SELECT SnapshotId, PolicyId, WorkerRunId, Purpose, Mode, StopReason, SolverStatus,
                       AircraftTotal, CostKnownAircraft, CostUnknownAircraft, ContentSha
                FROM {_disposable.resolve("focus.CandidatePlan")} WHERE CandidateId=%s""",
            (candidate_id,),
        )
        row = cur.fetchone()
    objective = candidate.receipt["objective"]
    assert row == (
        snap.id,
        snap.policy_id,
        worker.run_id,
        "EXECUTABLE",
        "FULL_SOLVE",
        candidate.receipt["stop_reason"],
        "DISABLED",
        len(snap.census.lines),
        objective["cost_known"],
        len(snap.census.lines) - objective["cost_known"],
        sha,
    )

    paths = candidate.receipt["path_validations"]
    assert paths
    for path in paths:
        receipt = repos.plans.validation(scope, path["validation_id"])
        assert receipt.kind == "PATH" and receipt.valid and not receipt.required_skips
        assert receipt.candidate_id == path["candidate_id"]
        assert receipt.snapshot_sha == snap.content_sha
        assert (
            receipt.plan_sha
            == sha256(repos.plans.read_candidate(scope, receipt.candidate_id)).hexdigest()
        )
    final = repos.plans.validation(scope, result["validation"].id)
    assert final == result["validation"] and final.kind == "FINAL" and final.valid
    assert not final.violations and not final.required_skips
    assert final.plan_sha == candidate.sha and final.policy_sha == snap.policy.semantic_sha
    assert final.content_sha == sha256(canonical_bytes(candidate)).hexdigest()
    artifact = artifact_bytes(snap, snap.policy, candidate)
    trusted = ArtifactBindings.from_plan(snap, snap.policy, candidate, raw_bytes=artifact)
    args = {"expected": trusted, "snapshot": snap, "policy": snap.policy}
    bound = validate_final_artifact(artifact, **args)
    detached = validate_artifact(artifact, kind="DETACHED", **args)
    assert (
        bound.valid
        and detached.valid
        and detached.content_sha == bound.content_sha == sha256(artifact).hexdigest()
    )
    assert not detached.required_skips and not detached.violations
    assert detached.check_counts == bound.check_counts
    assert all(detached.check_counts[k] == v for k, v in final.check_counts.items())
    for receipt in (bound, detached):
        persist_receipt(repos, receipt, candidate, scope=scope, at=snap.cutoff)
    key = "proof-" + uuid4().hex
    stage = repos.plans.stage(
        scope, candidate.id, candidate.purpose, snap.policy.semantic_sha, key, artifact, snap.cutoff
    )
    back = repos.plans.read_stage(scope, stage)
    assert back == artifact
    rb = validate_artifact(
        back,
        kind="READBACK",
        expected=replace(trusted, stage_id=stage),
        snapshot=snap,
        policy=snap.policy,
    )
    assert rb.valid and rb.stage_id == stage and rb.content_sha == bound.content_sha
    persist_receipt(repos, rb, candidate, scope=scope, at=snap.cutoff, stage_id=stage)
    assert repos.heads(scope) == before

    with capsys.disabled():
        print(
            "S15SQL",
            canonical_bytes(
                {
                    "source_run": snap.source_run_id,
                    "rate_table": revision.rate_table_id,
                    "snapshot": snap.id,
                    "worker": worker.run_id,
                    "candidate": candidate_id,
                    "decision_digest": decision_digest(candidate),
                    "aircraft": len(candidate.aircraft_outcomes),
                    "jobs": len(candidate.dispositions),
                    "assignments": len(candidate.assignments),
                    "duties": len(candidate.duties),
                    "path_validations": len(paths),
                    "final": final.id,
                    "detached": detached.id,
                    "checks": final.check_counts,
                    "violations": len(final.violations),
                    "required_skips": final.required_skips,
                    "timings_ms": result["timings_ms"],
                }
            ).decode(),
        )
