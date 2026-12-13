"""Stage 19 projection storage contract against file and disposable SQL Server 2022.

Use stage 04's tiny storage fixture so every table, including CommitmentResult,
has data even if a full manufacturing run has no incoming incumbent yet.
"""

from __future__ import annotations

from dataclasses import replace
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, content_sha256
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import _rows, _without_nulls, projection_sha
from focus.data.publication_projections import check_rows, current_ids, hash_rows, restore_purged
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.publication.projections import command, manifest, verify, worker_rebuild
from focus.runtime import WorkerRun, build_services
from tests.sql.test_plan_store import MODEL, NOW, _plan, scenario

__all__ = ["scenario"]

_DETAIL = ("PlanCrewMember", "PlanDuty", "PlanJobDisposition", "PlanAssignment")
_SIGNATURE = sha256(b"synthetic-storage-test").digest()


def _stored(scenario):
    plans, scope, *_ = scenario
    plan, receipt = _plan(scenario, "read-model")
    plans.record_validation(scope, receipt, NOW)
    plans.accept(plan)
    assert not restore_purged(plans, scope, plan.id, MODEL, plan.key_id, _SIGNATURE)
    plans.write_read_model(scope, plan.id, MODEL, plan.key_id, _SIGNATURE, NOW)
    cfg = replace(load_settings({}), scope_key=scope, role="app")
    return plan, build_services(cfg, repositories=RuntimeRepositories(plans.store))


def _purge(store, scope, plan_id):
    """Simulate the four detail deletes on this disposable, never-current test plan."""
    if isinstance(store, FixtureStore):
        with store.transaction("publication:" + scope) as state:
            model = state["models"][plan_id]
            model["purged_at"] = NOW.isoformat()
            for name in _DETAIL:
                model["rows"][name].clear()
    else:
        with store.transaction() as cur:
            for name in _DETAIL:
                cur.execute(
                    f"DELETE FROM {store.resolve('focus.' + name)} WHERE PlanId=%s",
                    (plan_id,),
                )
            cur.execute(
                f"UPDATE {store.resolve('focus.PlanProjectionManifest')} SET PurgedAtUtc=SYSUTCDATETIME() WHERE PlanId=%s",
                (plan_id,),
            )


@pytest.mark.sqlserver
def test_missing_details_restored_without_rewriting_history(scenario):
    plans, scope, *_ = scenario
    plan, app = _stored(scenario)
    counts, sha = manifest(plan.id, MODEL)
    assert counts == dict.fromkeys(MODEL, 1)
    assert verify(app, plan.id) == (sha, sha, True)
    assert current_ids(plans, scope) == ()
    with pytest.raises(SqlError, match="PLAN_NOT_ACCEPTED"):
        check_rows(plans, scope.swapcase(), plan.id)
    with pytest.raises(SqlError, match="PLAN_NOT_ACCEPTED"):
        restore_purged(plans, scope + " ", plan.id, MODEL, plan.key_id, _SIGNATURE)
    before = plans.read_model(scope, plan.id)
    _purge(plans.store, scope, plan.id)
    original, actual, valid = verify(app, plan.id)
    assert not valid and original == sha and actual != sha
    with pytest.raises(SqlError, match="READ_MODEL_MISMATCH"):
        restore_purged(plans, scope, plan.id, MODEL, plan.key_id, b"another signature")
    assert verify(app, plan.id) == (sha, actual, False)
    for _ in range(2):
        assert restore_purged(plans, scope, plan.id, MODEL, plan.key_id, _SIGNATURE)
        assert verify(app, plan.id) == (sha, sha, True)
        assert plans.read_model(scope, plan.id) == before
        assert current_ids(plans, scope) == ()
    if isinstance(plans.store, FixtureStore):
        assert plans.store.get("publication:" + scope)["models"][plan.id]["purged_at"]
    else:
        with plans.store.transaction() as cur:
            cur.execute(
                f"SELECT PurgedAtUtc FROM {plans.store.resolve('focus.PlanProjectionManifest')} WHERE PlanId=%s",
                (plan.id,),
            )
            assert cur.fetchone()[0]


@pytest.mark.sqlserver
def test_same_count_different_contents_cannot_be_overwritten(scenario):
    plans, scope, *_ = scenario
    plan, app = _stored(scenario)
    signed = plan.projection_manifest_sha
    plans.finalize(scope, plan.id, 0, NOW)
    assert current_ids(plans, scope) == (plan.id,)
    if isinstance(plans.store, FixtureStore):
        with plans.store.transaction("publication:" + scope) as state:
            state["models"][plan.id]["rows"]["PlanAssignment"][0]["CrewSize"] += 1
    else:
        with plans.store.transaction() as cur:
            cur.execute(
                f"UPDATE {plans.store.resolve('focus.PlanAssignment')} SET CrewSize=CrewSize+1 WHERE PlanId=%s",
                (plan.id,),
            )
    expected, observed, ok = verify(app, plan.id)
    assert not ok and expected == signed and observed != signed
    with pytest.raises(SqlError, match="READ_MODEL_MISMATCH"):
        restore_purged(plans, scope, plan.id, MODEL, plan.key_id, _SIGNATURE)
    assert verify(app, plan.id) == (signed, observed, False)


def test_hash_compatible_across_page_boundaries():
    pid = "PLN-" + "0" * 64
    many = [{**MODEL["PlanDuty"][0], "DutySeq": i} for i in range(800, 0, -1)]
    model = {**MODEL, "PlanDuty": many}
    counts, sha = manifest(pid, model)
    rows = _rows(pid, model)
    assert counts["PlanDuty"] == 800
    assert sha == hash_rows(rows) == content_sha256(_without_nulls(rows))
    assert projection_sha(pid, {**model, "PlanDuty": many[::-1]}) == sha
    assert projection_sha(pid, {**model, "CommitmentResult": []}) != sha
    assert projection_sha("PLN-" + "a" * 64, model) != sha


@pytest.mark.parametrize("mismatch", ["counts", "display_key", "missing_table", "lost_commitments"])
def test_corrupt_metadata_and_missing_retained_rows_cannot_verify(scenario, mismatch):
    plans, scope, *_ = scenario
    if not isinstance(plans.store, FixtureStore):
        pytest.skip("Deliberately corrupt a disposable file only")
    plan, app = _stored(scenario)
    with plans.store.transaction("publication:" + scope) as state:
        model = state["models"][plan.id]
        if mismatch == "counts":
            model["manifest"]["counts"]["PlanAssignment"] = True
        elif mismatch == "display_key":
            model["manifest"]["key_id"] += "-different"
        elif mismatch == "missing_table":
            del model["rows"]["PlanAircraftOutcome"]
        else:
            model["rows"]["CommitmentResult"] = []
    assert not verify(app, plan.id)[2]
    with pytest.raises(SqlError, match="READ_MODEL_MISMATCH"):
        restore_purged(plans, scope, plan.id, MODEL, plan.key_id, _SIGNATURE)


def test_worker_and_cli_are_scope_and_role_bound(scenario, monkeypatch):
    plans, scope, *_ = scenario
    if not isinstance(plans.store, FixtureStore):
        pytest.skip("CLI file target only")
    plan, app = _stored(scenario)
    worker = WorkerRun(
        "WRK-" + "c" * 64,
        "rebuild_projection",
        scope,
        "worker",
        "signer",
        "fixture",
        canonical_bytes({"plan_id": plan.id}),
        None,
        NOW,
    )
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        worker_rebuild(app, worker)
    signer = replace(app, settings=replace(app.settings, role="signer"))
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        worker_rebuild(signer, replace(worker, scope_key="elsewhere"))
    with pytest.raises(SqlError, match="INVALID_ARGUMENTS"):
        worker_rebuild(signer, replace(worker, request_payload=b'{"plan_id":"not-a-plan"}'))
    assert worker_rebuild(signer, replace(worker, cancel_requested_at=NOW))["code"] == "CANCELLED"
    monkeypatch.setattr("focus.publication.projections.load_settings", lambda: app.settings)
    monkeypatch.setattr("focus.publication.projections.fixture_store", lambda cfg: plans.store)
    assert command(["--plan", plan.id])["verified"]
    assert command(["--current-plans"])["code"] == "NO_CURRENT_PLAN"
    plans.finalize(scope, plan.id, 0, NOW)
    assert command(["--current-plans"])["plans"] == [command(["--plan", plan.id])]
    assert command(["--plan", plan.id, "--rebuild"])["code"] == "SIGNER_ROLE_REQUIRED"
    assert command(["--current-plans", "--plan", plan.id])["status"] == "invalid"
    assert command(["--plan", plan.stage_id])["status"] == "invalid"
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        verify(replace(app, settings=replace(app.settings, role="web")), plan.id)


@pytest.mark.sqlserver
def test_head_moves_last_and_forward_only(scenario):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from focus.data.publication_store import finalization
    from focus.data.sql_store import SqlStore

    plans, scope, _, _ = scenario
    options = []
    for key in ("writer-A", "writer-B"):
        plan, proof = _plan(scenario, key)
        plans.record_validation(scope, proof, NOW)
        plans.accept(plan)
        plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"storage-test", NOW)
        options.append(plan.id)
    assert plans.head(scope, "EXECUTABLE") is None
    gate = Barrier(2, timeout=15)

    def finalize(plan_id):
        gate.wait()
        try:
            return plans.finalize(scope, plan_id, 0, NOW)
        except SqlError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as workers:
        outcomes = list(workers.map(finalize, options))
    assert set(outcomes) == {1, "PLAN_HEAD_MOVED"}
    winner, loser = (options[outcomes.index(code)] for code in (1, "PLAN_HEAD_MOVED"))
    assert plans.head(scope, "EXECUTABLE").plan_id == winner
    assert finalization(plans, scope, "EXECUTABLE", loser) is None
    assert finalization(plans, scope, "EXECUTABLE", winner) == (1, NOW)
    assert plans.finalize(scope, winner, 0, NOW) == 1
    assert plans.finalize(scope, loser, 1, NOW) == 2
    assert plans.finalize(scope, loser, 1, NOW) == 2
    assert plans.head(scope, "EXECUTABLE").plan_id == loser
    if isinstance(plans.store, SqlStore):
        with plans.store.transaction() as cur:
            cur.execute(
                "SELECT Version,PlanId,PreviousPlanId FROM focus.PlanHeadHistory WHERE ScopeKey=%s AND Purpose='EXECUTABLE' ORDER BY Version",
                (scope,),
            )
            history = cur.fetchall()
    else:
        rows = plans.store.get("publication:" + scope)["history"]["EXECUTABLE"]
        history = [(r["version"], r["plan_id"], r["previous_plan_id"]) for r in rows]
    assert history == [(1, winner, None), (2, loser, winner)]
