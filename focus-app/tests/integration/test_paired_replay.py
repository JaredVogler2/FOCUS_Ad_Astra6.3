"""Only adjacent app validation may reuse an independently reconstructed source cut."""

from dataclasses import replace
from datetime import timedelta
from hashlib import sha256
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK, FixedClock
from focus.codec import strict_loads
from focus.data import snapshot_builder
from focus.data.snapshot_store import Snapshots, paired_replay
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.publication import service
from tests.integration.test_pipeline_flow import progress, setup, worker


@pytest.fixture
def admitted(tmp_path):
    ctx = setup(tmp_path)
    progress(ctx, "source")
    return ctx


@pytest.fixture
def rebuilds(monkeypatch):
    observed = Mock(wraps=snapshot_builder.rebuild_from_run)
    monkeypatch.setattr(snapshot_builder, "rebuild_from_run", observed)
    return observed


def _pair(app, purpose="executable"):
    return app.run_role(step="schedule_" + purpose, through_validation=True)


def _steps(app):
    return {row.name: row for row in app.steps()}


def test_each_pair_rebuilds_once_and_persists_two_independent_receipts(admitted, rebuilds):
    app = worker(admitted, "app")
    plans = app.services.repositories.plans
    source = strict_loads(app.steps()[0].receipt)
    for purpose in ("executable", "forecast"):
        rebuilds.reset_mock()
        result = _pair(app, purpose)
        assert result["status"] == "ok" and result["verified_input_reused"]
        assert result["completed"] == ["schedule_" + purpose, "validate_" + purpose]
        assert rebuilds.call_count == 1
        assert rebuilds.call_args.args[0] == source["source_run_id"]
        rows = _steps(app)
        assert rows["stage_readback_" + purpose].status == "pending"
        for step in result["completed"]:
            row = rows[step]
            assert row.attempts == 1 and row.status == "completed"
            assert sha256(row.receipt).hexdigest() == row.output_sha
        schedule = strict_loads(rows["schedule_" + purpose].receipt)
        validation = strict_loads(rows["validate_" + purpose].receipt)
        assert schedule["candidate_id"] == validation["candidate_id"]
        assert schedule["snapshot_id"] == source["snapshot_id"]
        for field, kind in (("validation_id", "FINAL"), ("detached_validation_id", "DETACHED")):
            proof = plans.validation(app.scope, validation[field])
            assert proof.valid and proof.kind == kind and proof.candidate_id == schedule["candidate_id"]
            assert (
                proof.content_sha == validation["content_sha"]
                and proof.snapshot_sha == source["snapshot_sha"]
            )
            assert not proof.required_skips and not proof.violations
        repeated = _pair(app, purpose)
        assert repeated["replayed"] and not repeated["verified_input_reused"]
        assert not repeated["completed"] and rows == _steps(app) and rebuilds.call_count == 1
        assert plans.head(app.scope, purpose.upper()) is None
        if purpose == "executable":
            progress(admitted, "stager", "signer")
            assert app.run_role(step="project_executable")["status"] == "ok"


@pytest.mark.parametrize("expected", ["LEASED", "CONTENDED"])
def test_racing_validation_claim_blocks_the_pair_and_retry_rebuilds(
    admitted, rebuilds, monkeypatch, expected
):
    app = worker(admitted, "app")
    rival = worker(admitted, "app", lease_seconds=5)
    claim = app.claim_step

    def race(spec, row):
        if spec.name == "validate_executable":
            # The other worker claims the independently persisted validation
            # after our schedule commits. A returned lease changes the version.
            lease = rival.claim_step(spec, row)
            if expected == "CONTENDED":
                rival.store.fail(lease, "SQL_TRANSIENT", retryable=True, max_attempts=rival.limit)
        return claim(spec, row)

    monkeypatch.setattr(app, "claim_step", race)
    result = _pair(app)
    assert result["status"] == "blocked" and result["code"] == expected
    assert result["completed"] == ["schedule_executable"] and not result["verified_input_reused"]
    rows = _steps(app)
    assert rows["validate_executable"].attempts == 1 and not rows["validate_executable"].receipt
    assert rows["stage_readback_executable"].attempts == 0
    assert rebuilds.call_count == 1
    later = worker(admitted, "app", clock=FixedClock(FIXTURE_CLOCK.now() + timedelta(seconds=6)))
    retry = _pair(later)
    assert retry["status"] == "ok" and retry["completed"] == ["validate_executable"]
    assert not retry["verified_input_reused"] and rebuilds.call_count == 2
    after = _steps(later)
    assert after["schedule_executable"] == rows["schedule_executable"]
    assert after["validate_executable"].attempts == 2
    assert after["stage_readback_executable"].attempts == 0


def test_unrelated_reads_and_repeated_reads_require_their_own_reconstruction(
    admitted, rebuilds, monkeypatch
):
    app = worker(admitted, "app")
    svc = app.services
    plans = svc.repositories.plans
    sources = svc.repositories.sources
    scope = app.scope
    original = service.load_cut

    def checked(services, sid, purpose):
        def read(*, settings=svc.settings, policies=svc.policies, repo=sources, limit=plans.limit):
            return Snapshots(plans.store, max_payload_bytes=limit).replay_scoped(
                scope, sid, repo, settings=settings, policies=policies
            )

        assert rebuilds.call_count == 1
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            read(settings=replace(svc.settings, scope_key=scope + " "))
        assert rebuilds.call_count == 1
        # Equality of the values is insufficient for reusing the service's cut.
        alternatives = [
            read(settings=replace(svc.settings)),
            read(policies=replace(svc.policies)),
            read(repo=Sources(plans.store)),
            read(limit=plans.limit - 1),
        ]
        assert rebuilds.call_count == 5
        verified = original(services, sid, purpose)
        assert rebuilds.call_count == 5
        assert all(s is not verified.snapshot and s.id == sid for s in alternatives)
        assert read() is not verified.snapshot
        assert rebuilds.call_count == 6
        return verified

    monkeypatch.setattr(service, "load_cut", checked)
    assert _pair(app)["verified_input_reused"]
    assert rebuilds.call_count == 6
    original(svc, strict_loads(app.steps()[0].receipt)["snapshot_id"], "EXECUTABLE")
    assert rebuilds.call_count == 7


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("manifest", "MANIFEST_HASH_MISMATCH"),
        ("code_ref", "SNAPSHOT_REBUILD_MISMATCH"),
        ("journal", "SNAPSHOT_REBUILD_MISMATCH"),
        ("capture", "DATASET_HASH_MISMATCH"),
        ("snapshot", "SNAPSHOT_REBUILD_MISMATCH"),
    ],
)
def test_change_between_steps_cannot_authorize_validation(admitted, monkeypatch, fault, code):
    app = worker(admitted, "app")
    receipt = strict_loads(app.steps()[0].receipt)
    source_slot = "source:" + receipt["source_run_id"]
    store = app.services.repositories.sources.store
    original = service.load_cut
    get = store.get

    def corrupted(slot):
        state = get(slot)
        if slot == source_slot:
            if fault == "manifest":
                state["manifest"]["code_ref"] = "other"
            elif fault == "code_ref":
                state["code_ref"] = "other"
            elif fault == "journal":
                # Decodable receipt, but no longer the bytes bound into the seal.
                state["datasets"]["master_task_list"]["receipt"]["receipt"]["changed"] = True
        if slot.startswith("capture:") and fault == "capture":
            state["gzip"] = "YQ=="
        if slot == "artifact:" + receipt["snapshot_id"] and fault == "snapshot":
            state["fields"]["CensusJobs"] += 1
        return state

    def changed(*args):
        with monkeypatch.context() as m:
            m.setattr(store, "get", corrupted)
            return original(*args)

    monkeypatch.setattr(service, "load_cut", changed)
    result = _pair(app)
    assert result["status"] == "error" and result["code"] == code
    assert result["completed"] == ["schedule_executable"] and not result["verified_input_reused"]
    rows = _steps(app)
    assert rows["validate_executable"].error_code == code
    assert not rows["validate_executable"].receipt
    assert rows["stage_readback_executable"].attempts == 0
    assert app.services.repositories.plans.head(app.scope, "EXECUTABLE") is None


def test_only_app_schedule_can_open_a_pair_and_early_exit_drops_the_cut(admitted, rebuilds):
    app = worker(admitted, "app")
    before = app.steps()
    for role in ("source", "stager", "signer", "evaluator"):
        other = worker(admitted, role)
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            _pair(other)
        with pytest.raises(SqlError, match="ROLE_MISMATCH"), paired_replay(other.services):
            pytest.fail("paired_replay accepted a different role")
    for name in (None, "validate_executable", "project_forecast", "stage_readback_executable"):
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            app.run_role(step=name, through_validation=True)
    assert app.steps() == before and not rebuilds.called
    svc = app.services
    plans = svc.repositories.plans
    snapshots = Snapshots(plans.store, max_payload_bytes=plans.limit)
    receipt = strict_loads(before[0].receipt)
    args = {"settings": svc.settings, "policies": svc.policies}
    sources = svc.repositories.sources
    with pytest.raises(RuntimeError, match="interrupted"), paired_replay(svc) as pair:
        snapshot = snapshots.replay_run(app.scope, receipt["source_run_id"], sources, **args)
        assert snapshot is pair.snapshot
        # Even an exact read outside the validation step must reconstruct.
        assert snapshots.replay_scoped(app.scope, snapshot.id, sources, **args) is not snapshot
        assert rebuilds.call_count == 2
        raise RuntimeError("interrupted")
    assert pair.snapshot is pair.seal is pair.compressed_sha is None
    assert snapshots.replay_scoped(app.scope, snapshot.id, sources, **args) is not snapshot
    assert rebuilds.call_count == 3
