"""A07: atomic projection, replay and committed readback in both stores."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data import projections
from focus.data.datasets import CaptureResult
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload
from focus.data.repositories import Repositories
from focus.data.snapshot_builder import AdmissionContext, admit, build_snapshot
from focus.data.sourcetime import TimezonePolicy
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.ids import digest_id
from focus.policy import load_policy_set

pytestmark = pytest.mark.sqlserver

NOW = datetime(2026, 10, 26, 12, 0, 0, 123456, tzinfo=UTC)
AIRCRAFT = "focus.SnapshotAircraft"
JOB = "focus.SnapshotJob"


def _capture(store):
    settings = load_settings({})
    policies = load_policy_set(settings)
    policy = policies.planning
    repos = Repositories.bind(store)
    sources = repos.sources
    repos.policies.register(policy)
    scope = "SITE=DEMO;PROGRAM=" + uuid4().hex
    key = "projection"
    run = SourceRun(
        digest_id("RUN", (scope, key)), scope, key, "FIXTURE", "CAPTURING", NOW, NOW, None, (), None
    )
    sources.begin(run, policy_id=policy.policy_id, code_ref="projection-test", actor="test")
    row = {
        "LINE_NUMBER": 1301,
        "SHOP_ORDER_IDENTIFIER": "DEMO-1301-A1",
        "SHOP_ORDER_STATUS": "AVAILABLE",
        "TEAM": "PROD-A",
        "LOAD_TIMESTAMP": "2026-10-26T06:00:00.000",
    }
    captures = {}
    for name, rows in (("cs_windows", ()), ("master_task_list", (row,))):
        data = Payload(b"".join(canonical_bytes(value) + b"\n" for value in rows))
        status = "ROWS" if rows else "CERTIFIED_EMPTY"
        dataset = SourceDataset(
            digest_id("DS", (run.id, name)),
            run.id,
            name,
            "WEB_APP.FOCUS_" + name.upper(),
            True,
            status,
            len(rows),
            "a" * 64,
            "b" * 64,
            data.content_sha,
            NOW,
            "UTC",
            None,
        )
        sources.put_dataset(dataset, data.payload_gzip if rows else None, receipt=b'{"certified":true}')
        captures[name] = CaptureResult(
            name, status, rows, content_sha=data.content_sha, captured_at_utc=NOW
        )
    tz = TimezonePolicy.from_settings(None, "America/New_York", "America/New_York")
    ctx = AdmissionContext(
        sources.read_run(run.id), captures, policy, policies, settings, tz, NOW, run.mode
    )
    return repos, ctx


def _rows(snapshot):
    common = {"SnapshotId": snapshot.id, "LineNumber": 1301, "Site": "DEMO", "Program": "787"}
    aircraft = {
        **common,
        "SourceRows": 1,
        "DuplicateSourceRows": 0,
        "CensusJobs": 1,
        "AdmittedOpenJobs": 1,
        "VerifiedCompleteJobs": 0,
        "BlockedJobs": 0,
        "QuarantinedJobs": 0,
        "ExcludedJobs": 0,
        "ExecutableOnlyJobs": 0,
        "ConditionalJobs": 0,
        "StatusCountsJson": '{"AVAILABLE":1}',
        "ScopeAdmission": "ADMIT",
        "CalendarStatus": "MISSING",
        "CalendarHoles": 0,
        "CalendarConflictDays": 0,
        "DueState": "UNKNOWN",
        "DueUnknownReason": "DUE_UNKNOWN",
    }
    job = {
        **common,
        "JobId": next(iter(snapshot.job_facts)),
        "Soi": "DEMO-1301-A1",
        "SourceStatus": "AVAILABLE",
        "StatusClass": "OPEN",
        "Team": "PROD-A",
        "FinalQaRequired": False,
        "InProcessQaRequired": False,
        "Disposition": "ADMITTED",
        "ExecutableEligible": True,
        "SourceEvidenceRef": snapshot.master_dataset_id + "#1",
    }
    return {AIRCRAFT: [aircraft], JOB: [job]}


def _complete(sources, snapshot, rows):
    manifest = projections.projection_manifest(rows)
    record = {
        "content_sha": snapshot.content_sha,
        "projection_manifest_sha": manifest.sha256,
    }
    sources.complete(snapshot.source_run_id, canonical_bytes({"snapshot": record}), Decimal(0))
    return manifest


def test_snapshot_deterministic_and_immutable(store):
    repos, ctx = _capture(store)
    repo = repos.snapshots
    snapshot = build_snapshot(admit(ctx, steps=()))
    duplicate = build_snapshot(admit(ctx, steps=()))
    assert snapshot.id == duplicate.id and snapshot.payload.raw == duplicate.payload.raw
    rows = {}
    manifest = projections.projection_manifest(rows)
    assert repo.for_run(ctx.run.id) is None
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        repo.insert_with_projections(snapshot, rows, manifest)
    _complete(repos.sources, snapshot, rows)
    with pytest.raises(SqlError, match="SNAPSHOT_REQUIRES_PROJECTIONS"):
        repo.put_snapshot(
            snapshot.scope,
            snapshot.payload,
            {
                "SourceRunId": snapshot.source_run_id,
                "PolicyId": snapshot.policy_id,
                "Namespace": snapshot.namespace,
                **snapshot.counts,
                "ProjectionManifestSha": manifest.sha256,
            },
        )
    assert repo.for_run(ctx.run.id) is None
    for changed in (
        replace(snapshot, namespace="SCENARIO"),
        replace(snapshot, scope=snapshot.scope.lower()),
        replace(snapshot, counts={**snapshot.counts, "CensusAircraft": 2}),
        replace(snapshot, payload=Payload(b"{}")),
    ):
        with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
            repo.insert_with_projections(changed, rows, manifest)
    assert repo.insert_with_projections(snapshot, rows, manifest) == snapshot.id
    assert repo.insert_with_projections(duplicate, rows, manifest) == snapshot.id
    stored = repo.get(snapshot.id)
    assert repo.get_verified(snapshot.id, manifest) == stored
    assert stored == repo.for_run(ctx.run.id)
    assert stored.payload == snapshot.payload and stored.counts == snapshot.counts
    assert stored.projection_manifest_sha == manifest.sha256
    assert repo.read_snapshot(snapshot.scope, snapshot.id) == snapshot.payload.raw
    assert repo.projection_counts(snapshot.id) == {}
    repo.verify(snapshot.id, manifest)
    if isinstance(store, SqlStore):
        with pytest.raises(SqlError) as caught, store.transaction() as cur:
            cur.execute(
                f"UPDATE {store.resolve('focus.Snapshot')} SET CensusAircraft=2 WHERE SnapshotId=%s",
                (snapshot.id,),
            )
        assert caught.value.number == 51153
        assert repo.get(snapshot.id) == stored


def test_projection_transaction_and_verify(store, monkeypatch):
    repos, ctx = _capture(store)
    repo = repos.snapshots
    snapshot = build_snapshot(admit(ctx, steps=()))
    rows = _rows(snapshot)
    manifest = _complete(repos.sources, snapshot, rows)
    sid = snapshot.id
    with monkeypatch.context() as patch:
        if isinstance(store, SqlStore):
            real = projections.bulk_insert

            def fail_on_job(cursor, catalog, table, *args, **kwargs):
                if table == JOB:
                    cursor.execute(
                        f"SELECT COUNT_BIG(*) FROM {store.resolve(AIRCRAFT)} WHERE SnapshotId=%s",
                        (sid,),
                    )
                    assert cursor.fetchone() == (1,)
                    raise RuntimeError("interrupted")
                return real(cursor, catalog, table, *args, **kwargs)

            patch.setattr(projections, "bulk_insert", fail_on_job)
        else:

            def fail_after_staging(staged, *args):
                assert len(staged[AIRCRAFT]) == 1
                raise RuntimeError("interrupted")

            patch.setattr(projections, "verify_projections", fail_after_staging)
        with pytest.raises(RuntimeError, match="interrupted"):
            repo.insert_with_projections(snapshot, rows, manifest)
    assert repo.get(sid) is None and repo.projection_counts(sid) == {}
    assert repos.sources.read_run(ctx.run.id).status == "COMPLETE"
    assert repos.sources.head(ctx.run.scope) is None

    for _ in range(2):
        assert repo.insert_with_projections(snapshot, rows, manifest) == sid
        assert repo.projection_counts(sid) == {AIRCRAFT: 1, JOB: 1}
        repo.verify(sid, manifest)
    if isinstance(store, FixtureStore):
        with store.transaction("artifact:" + sid) as state:
            state["rows"][JOB][0]["Team"] = "PROD-B"
    else:
        with store.transaction() as cur:
            cur.execute(f"UPDATE {store.resolve(JOB)} SET Team=%s WHERE SnapshotId=%s", ("PROD-B", sid))
    assert repo.projection_counts(sid) == {AIRCRAFT: 1, JOB: 1}
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.verify(sid, manifest)
    with pytest.raises(SqlError, match="PROJECTION_READBACK_MISMATCH"):
        repo.insert_with_projections(snapshot, rows, manifest)
    assert repos.sources.head(ctx.run.scope) is None


def test_checked_job_precommit_interruption_replays_only_once(store, monkeypatch):
    """Both a prior durable cut and a sealed retry survive an interrupted transaction."""
    from focus.data import sql

    prior, prior_ctx = _capture(store)
    anchor = build_snapshot(admit(prior_ctx, steps=()))
    previous = _rows(anchor)
    first = _complete(prior.sources, anchor, previous)
    prior.snapshots.insert_with_projections(anchor, previous, first)
    trusted = prior.snapshots.get_verified(anchor.id, first)
    repos, ctx = _capture(store)
    snapshot = build_snapshot(admit(ctx, steps=()))
    rows = _rows(snapshot)
    sparse = rows[JOB][0] | {"Description": "É 🛩 漢  ", "ActualStartUtc": NOW, "Revision": None}
    full = {column.name: sparse.get(column.name) for column in projections._fields(JOB)}
    sid = snapshot.id
    manifest = _complete(repos.sources, snapshot, {**rows, JOB: [full]})
    if isinstance(store, SqlStore):
        rows[JOB] = projections._DenseRows(sid, 1, lambda *, ordered: iter([full.copy()]))
    else:
        rows[JOB] = [full]
    repo = repos.snapshots
    with (
        projections.stream_projection_trial(jobs=True, readback=True),
        sql.snapshot_insert_trial(lookahead=True),
    ):
        with monkeypatch.context() as patch:
            if isinstance(store, SqlStore):
                write = projections.write_projections

                def interrupt(cur, *args):
                    write(cur, *args)
                    counts = projections.sql_projection_counts(cur, store.catalog, sid)
                    assert len(counts) == 35
                    assert {k: n for k, n in counts.items() if n} == {JOB: 1, AIRCRAFT: 1}
                    raise RuntimeError("before commit")

                patch.setattr(projections, "write_projections", interrupt)
            else:
                verify = projections.verify_projections

                def interrupt(*args):
                    verify(*args)
                    raise RuntimeError("before commit")

                patch.setattr(projections, "verify_projections", interrupt)
            with pytest.raises(RuntimeError, match="before commit"):
                repo.insert_with_projections(snapshot, rows, manifest)
        assert repo.get(sid) is None and repo.projection_counts(sid) == {}
        assert repos.sources.head(ctx.run.scope) is None
        assert repos.sources.read_run(ctx.run.id).status == "COMPLETE"
        assert prior.snapshots.get_verified(anchor.id, first) == trusted
        with sql.observe_bulk_inserts() as inserted:
            assert repo.insert_with_projections(snapshot, rows, manifest) == sid
        if isinstance(store, SqlStore):
            assert len(inserted) == 2
        assert repo.get_verified(sid, manifest).id == sid
        with sql.observe_bulk_inserts() as retried:
            assert repo.insert_with_projections(snapshot, rows, manifest) == sid
        assert not retried
        assert repo.projection_counts(sid) == {JOB: 1, AIRCRAFT: 1}
    assert repo.get_verified(sid, manifest).id == sid
    assert prior.snapshots.get_verified(anchor.id, first) == trusted
