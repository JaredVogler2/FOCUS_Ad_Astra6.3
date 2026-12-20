"""Real source capture and post-crash promotion on the synthetic SQL Server replica."""

import os
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import load_settings
from focus.data import sql_capture
from focus.data.acquisition import (
    AcquireRequest,
    Dependencies,
    acquire_admit,
    begin_or_replay,
    readback,
)
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.policy import load_policy_set

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="replica required"),
]


def setup(store):
    cfg = replace(load_settings({}), scope_key="SITE=DEMO;PROGRAM=" + uuid4().hex)
    deps = Dependencies(
        cfg, load_policy_set(cfg), Sources(store, clock=FIXTURE_CLOCK), Snapshots(store)
    )
    return AcquireRequest("fixture", cfg.scope_key, FIXTURE_CLOCK.now(), "disposable"), deps


def test_completion_requires_cs_windows_in_run_sql(_disposable):
    req, deps = setup(_disposable)
    repo = deps.repo
    handle = begin_or_replay(req, req.cutoff_utc, repo, deps=deps)
    with pytest.raises(SqlError) as caught:
        repo.complete(handle.run_id, b"{}", Decimal(0))
    assert caught.value.number == 51107 and caught.value.code == "CS_WINDOWS_NOT_IN_RUN"
    repo.reject(handle.run_id, caught.value.code, b"{}")
    assert repo.head(req.scope) is None


@pytest.mark.parametrize("streamed", [False, True])
def test_readback_and_resume_complete_sql(_disposable, monkeypatch, streamed):
    req, deps = setup(_disposable)
    repo = deps.repo
    with (
        monkeypatch.context() as m,
        sql_capture.trial(spool_bytes=1) if streamed else nullcontext() as probe,
    ):

        def crash(*args):
            raise RuntimeError("power loss")

        m.setattr(deps.snapshots, "insert_with_projections", crash)
        with pytest.raises(RuntimeError, match="power loss"):
            acquire_admit(req, deps)
    assert repo.head(req.scope) is None
    if streamed:
        assert probe.datasets == probe.spills > 0 and probe.rows >= 19
        assert sql_capture.current.get() is None
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED" and result.head_version == 1 and result.replayed
    assert acquire_admit(req, deps).outcome == "ALREADY_ADMITTED"
    snapshot = deps.snapshots.for_run(result.run_id)
    assert snapshot.id == result.snapshot_id
    assert snapshot.counts["CensusAircraft"] == 6 and snapshot.counts["CensusJobs"] == 19
    captures = readback(repo.read_run(result.run_id), repo)
    assert len(captures) == 46
    assert captures["cs_windows"].status == "ROWS"
    assert len(captures["duration_episodes"].rows) == 90
    assert len(captures["clock_observations"].rows) == 5
    assert {row["PersonKey"] for row in captures["team_inference"].rows} == {"P1", "P2"}
    assert captures["team_inference"].status == "ROWS"
    assert captures["team_inference"].receipt["result_sha"]
    manifest = strict_loads(repo.read_evidence(result.run_id).manifest)
    assert manifest["census"]["rows"] == 19 and len(manifest["datasets"]) == 46
    assert manifest["snapshot"]["content_sha"] == snapshot.content_sha


def test_batch_isolation_during_capture(_disposable, monkeypatch):
    req, deps = setup(_disposable)
    repo = deps.repo
    table = _disposable.resolve("focus_stage.WorkProgress")
    receipts = _disposable.resolve("focus_stage.ProducerReceipt")
    batch = "B-" + uuid4().hex
    real = repo.put_dataset
    changed = []

    def instrument(ds, *args, **kwargs):
        real(ds, *args, **kwargs)
        if ds.name == "scope_receipt":
            with _disposable.transaction() as cur:
                cur.execute(f"SELECT CurrentBatchId FROM {receipts} WHERE Feed='work_progress'")
                old = cur.fetchone()[0]
                cur.execute(
                    f"INSERT INTO {table} (BatchId,LineNumber,Soi,PerformedElapsedMinutes,RemainingElapsedMinutes,AsOfUtc) SELECT %s,LineNumber,Soi,PerformedElapsedMinutes+2,RemainingElapsedMinutes-2,AsOfUtc FROM {table} WHERE BatchId=%s",
                    (batch, old),
                )
                cur.execute(
                    f"UPDATE {receipts} SET CurrentBatchId=%s WHERE Feed='work_progress'", (batch,)
                )
                changed.append(old)

    try:
        with monkeypatch.context() as m:
            m.setattr(repo, "put_dataset", instrument)
            first = acquire_admit(req, deps)
        assert first.status == "COMPLETE" and changed
        second = acquire_admit(replace(req, idempotency_key="updated"), deps)
        assert second.status == "COMPLETE"
        a, b = (readback(repo.read_run(r.run_id), repo)["work_progress"] for r in (first, second))
        assert a.receipt["current_batch_id"] == changed[0] and b.receipt["current_batch_id"] == batch
        assert a.rows[0]["PERFORMED_ELAPSED_MINUTES"] + 2 == b.rows[0]["PERFORMED_ELAPSED_MINUTES"]
    finally:
        if changed:
            with _disposable.transaction() as cur:
                cur.execute(
                    f"UPDATE {receipts} SET CurrentBatchId=%s WHERE Feed='work_progress' AND CurrentBatchId=%s",
                    (changed[0], batch),
                )


def test_capture_includes_active_rate_table(_disposable):
    from focus.economics.rate_table_store import RateTableStore

    req, deps = setup(_disposable)

    def load(req, deps):
        result = acquire_admit(req, deps)
        assert result.status == "COMPLETE"
        captures = readback(deps.repo.read_run(result.run_id), deps.repo)
        return captures["econ_rate_table"].rows, captures["econ_customer_operator"].rows

    assert load(req, deps) == ((), ())
    scope = "SITE=DEMO;PROGRAM=787"
    settings = replace(deps.settings, scope_key=scope)
    active = RateTableStore(_disposable).active(scope)
    assert active
    rates, customers = load(
        replace(req, scope=scope, idempotency_key="test-active-" + uuid4().hex),
        replace(deps, settings=settings),
    )
    assert len(rates) == 94 and len(customers) == 12
    assert {r["RateTableId"] for r in (*rates, *customers)} == {active.rate_table_id}


def test_pnet_preload_matches_fresh_sql_readback(_disposable, tmp_path):
    """Reconcile a separately prepared export without writing any source rows."""
    from hashlib import sha256

    from focus.codec import canonical_bytes, content_sha256
    from focus.data.datasets import FixtureDatasetReader
    from tools.pnet_export import SPEC, export_rows
    from tools.pnet_preload import check, prepare

    req, deps = setup(_disposable)
    source = FixtureDatasetReader().capture(
        SPEC, deps.settings.app_root / "fixtures/inputs/manufacturing_demo", req.cutoff_utc
    )
    cut = source.receipt["captured_at_utc"]
    path = tmp_path / "stage.json"

    def claimed(rows, revision):
        out = tmp_path / revision
        exported = export_rows(
            rows, out, source_timezone=source.receipt["source_timezone"], captured_at_utc=cut
        )
        pin = prepare(
            out,
            manifest_sha=sha256((out / "manifest.json").read_bytes()).hexdigest(),
            scope=req.scope,
            upstream_revision=revision,
        )
        proof = {
            "scope": req.scope,
            "upstream_revision": revision,
            "confirmed_at_utc": cut,
            "content_sha": exported["content_sha"],
            "rows": exported["rows"],
        }
        marker = check(out, binding_sha=pin, scope=req.scope, cutoff_utc=cut, confirmation=proof)
        stage = {
            "extraction_instant_utc": cut,
            "datasets": [
                {
                    "dataset": SPEC.name,
                    "extraction_instant_utc": cut,
                    "status": "PUBLISHED",
                    "rows": len(rows),
                    "pnet_generation": marker,
                }
            ],
        }
        path.write_bytes(canonical_bytes(stage))
        return replace(
            req,
            stage_receipt_path=path,
            idempotency_key=revision,
            expected_stage_receipt_sha=content_sha256(stage),
        )

    rows = [dict(row) for row in source.rows]
    first = claimed(rows, "aligned")
    accepted = acquire_admit(first, deps)
    assert accepted.status == "COMPLETE" and accepted.outcome == "PROMOTED", accepted
    captured = readback(deps.repo.read_run(accepted.run_id), deps.repo)[SPEC.name]
    assert captured.content_sha == source.content_sha
    assert captured.receipt["pnet_generation"]["upstream_revision"] == "aligned"
    assert acquire_admit(first, deps).replayed
    rows[0]["OFFSET_MINUTES"] += 10
    rejected = acquire_admit(claimed(rows, "different"), deps)
    assert rejected.reject_code == "PNET_GENERATION_MISMATCH"
    assert deps.repo.head(req.scope).run_id == accepted.run_id
    assert deps.snapshots.for_run(rejected.run_id) is None
