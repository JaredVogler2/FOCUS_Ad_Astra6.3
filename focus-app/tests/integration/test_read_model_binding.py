"""A170. Fail closed on the HTTP path as soon as an accepted display loses its proof."""

from dataclasses import replace

import pytest

from focus.codec import canonical_bytes
from focus.config import load_settings
from focus.data.fixture_store import FixtureStore
from focus.data.read_models import SqlReadModels
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.runtime import build_services
from focus.web.app import create_app
from focus.web.read_model_guard import bind_plan, read_models_for
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_publication_service import seed
from tests.sql.test_plan_store import MODEL, NOW, _plan, scenario

__all__ = ["scenario"]


def _ctx(scenario):
    plans, scope, _, _ = scenario
    cfg = replace(load_settings({}), scope_key=scope, role="web")
    services = build_services(cfg, repositories=RuntimeRepositories(plans.store))
    return RequestContext(DEMO_PERSONAS["manager"], cfg, services, "binding-test")


def _publish(scenario, version):
    plans, scope, *_ = scenario
    plan, proof = _plan(scenario, f"web-binding-{version}")
    plans.record_validation(scope, proof, NOW)
    plans.accept(plan)
    plans.write_read_model(scope, plan.id, MODEL, plan.key_id, b"a" * 32, NOW)
    plans.finalize(scope, plan.id, version - 1, NOW)
    return plan


def _damage(store, scope, plan, damage):
    if isinstance(store, FixtureStore):
        with store.transaction("publication:" + scope) as pub:
            model = pub["models"][plan.id]
            if damage == "deleted":
                del model["manifest"]
            elif damage == "hash":
                model["manifest"]["sha"] = "b" * 64
            elif damage == "count":
                model["rows"]["PlanAssignment"].pop()
            elif damage == "validation":
                pub["receipts"][plan.readback_validation_id]["content_sha"] = "0" * 64
            else:
                assert damage == "purged"
                model["manifest"]["purged_at"] = NOW.isoformat()
        return
    # tests.conftest._disposable restricts this to a throwaway fixture DB.
    # Every scenario has a fresh random scope. Only its synthetic rows are touched.
    target = store.resolve("focus.PlanProjectionManifest")
    with store.transaction() as cursor:
        if damage == "deleted":
            cursor.execute(f"DELETE FROM {target} WHERE PlanId=%s", (plan.id,))
        elif damage == "hash":
            cursor.execute(f"UPDATE {target} SET ManifestSha=%s WHERE PlanId=%s", ("b" * 64, plan.id))
        elif damage == "count":
            for name in ("PlanCrewMember", "PlanAssignment"):
                cursor.execute(
                    f"DELETE FROM {store.resolve('focus.' + name)} WHERE PlanId=%s", (plan.id,)
                )
        elif damage == "validation":
            cursor.execute(
                f"UPDATE {store.resolve('focus.ValidationReceipt')} SET ContentSha=%s WHERE ValidationId=%s",
                ("0" * 64, plan.readback_validation_id),
            )
        else:
            assert damage == "purged"
            cursor.execute(
                f"UPDATE {target} SET PurgedAtUtc=SYSUTCDATETIME() WHERE PlanId=%s", (plan.id,)
            )


@pytest.mark.sqlserver
@pytest.mark.parametrize("damage", ("deleted", "hash", "count", "validation"))
def test_plan_binding(scenario, damage, monkeypatch):
    plans, scope, run, policy = scenario
    ctx = _ctx(scenario)
    assert bind_plan(ctx).reason == "NO_ACCEPTED_PLAN"
    plan = _publish(scenario, 1)
    binding = bind_plan(ctx)
    assert binding.status == "ready" and binding.reason is None
    assert binding.manifest_sha == plan.projection_manifest_sha
    assert binding.source_run_id == run and binding.policy_id == policy
    assert binding.row_counts == dict.fromkeys(MODEL, 1)
    assert read_models_for(ctx).revision_stamp(scope) == (1, 1, None, None, None, policy)
    client = create_app(services=ctx.services).test_client()
    assert client.post("/auth/demo-login", json={"persona": "manager"}).status_code == 303
    assert client.get("/health/ready").status_code == 200
    data = client.get("/api/v1/context").json["data"]
    assert data["plans"]["EXECUTABLE"]["manifest_ok"]
    assert data["choices"]["teams"] == ["Test β"]
    if isinstance(read_models_for(ctx), SqlReadModels) and damage != "count":
        # Guards on immutable rows survive even a dbo write. Check that refusal,
        # then inject the bad value on the way back from the actual query.
        with pytest.raises(SqlError) as refusal:
            _damage(plans.store, scope, plan, damage)
        assert refusal.value.number == (51651 if damage == "validation" else 51658)
        assert bind_plan(ctx) == binding
        original = SqlReadModels.plan_binding

        def mismatch(repo, pid):
            row = original(repo, pid)
            if pid != plan.id:
                return row
            if damage == "validation":
                return replace(row, readback_content_sha="0" * 64)
            return replace(row, manifest_sha=None if damage == "deleted" else "b" * 64)

        monkeypatch.setattr(SqlReadModels, "plan_binding", mismatch)
    else:
        _damage(plans.store, scope, plan, damage)
    blocked = bind_plan(ctx)
    assert blocked.status == "blocked" and blocked.reason == "READ_MODEL_NOT_VERIFIED"
    ready = client.get("/health/ready")
    assert ready.status_code == 503
    assert [r["code"] for r in ready.json["reasons"]] == ["READ_MODEL_MISSING"]
    for endpoint in ("fleet", "plans/" + plan.id, "jobs"):
        response = client.get("/api/v1/" + endpoint)
        assert response.status_code == 200
        assert response.json["status"] == "blocked" and not response.json["data"]
        assert [r["code"] for r in response.json["reasons"]] == ["READ_MODEL_NOT_VERIFIED"]


@pytest.mark.sqlserver
def test_historical_purge_does_not_shadow_the_current_head(scenario):
    plans, scope, _run, policy = scenario
    ctx = _ctx(scenario)
    first, second = (_publish(scenario, n) for n in (1, 2))
    if isinstance(plans.store, FixtureStore):
        proofs = plans.store.display_rows(scope, second.id, "ValidationReceipt")
        assert [r["id"] for r in proofs if r["kind"] == "READBACK"] == [second.readback_validation_id]
    _damage(plans.store, scope, first, "purged")
    binding = bind_plan(ctx, plan_id=first.id)
    assert binding.status == "unknown" and binding.reason == "READ_MODEL_PURGED"
    assert bind_plan(ctx).plan_id == second.id
    assert bind_plan(ctx).status == "ready"
    assert read_models_for(ctx).revision_stamp(scope) == (1, 2, None, None, None, policy)
    for alias in (scope.swapcase(), scope + " "):
        cfg = replace(ctx.settings, scope_key=alias)
        outside = replace(ctx, settings=cfg, services=replace(ctx.services, settings=cfg))
        assert bind_plan(outside, plan_id=first.id).plan_id is None
        assert bind_plan(outside).plan_id is None


@pytest.mark.sqlserver
def test_unfinalized_projection_never_becomes_visible_by_id(scenario):
    plans, scope, *_ = scenario
    ctx = _ctx(scenario)
    live = _publish(scenario, 1)
    pending, proof = _plan(scenario, "unfinalized-display")
    plans.record_validation(scope, proof, NOW)
    plans.accept(pending)
    plans.write_read_model(scope, pending.id, MODEL, pending.key_id, b"a" * 32, NOW)
    assert bind_plan(ctx).plan_id == live.id
    assert bind_plan(ctx, plan_id=pending.id).plan_id is None
    plans.finalize(scope, pending.id, 1, NOW)
    assert bind_plan(ctx, plan_id=pending.id).status == "ready"


def test_current_purge_blocks_both_explicit_and_default_reads(scenario):
    plans, scope, *_ = scenario
    ctx = _ctx(scenario)
    plan = _publish(scenario, 1)
    _damage(plans.store, scope, plan, "purged")
    assert bind_plan(ctx).status == bind_plan(ctx, plan_id=plan.id).status == "blocked"


def test_unverified_project_receipt_overrides_the_manifest(tmp_path):
    app, snap, _, _, result = seed(tmp_path)
    ctx = RequestContext(DEMO_PERSONAS["manager"], app.settings, app, "binding-test")
    assert bind_plan(ctx).status == "ready"
    store = app.repositories.plans.store
    for i, good in enumerate((False, True, False)):
        proof = {"plan_id": result.plan_id, "verified": good}
        with store.transaction("pipelines:" + snap.scope) as tx:
            tx.setdefault("runs", {})[str(i)] = {
                "sequence": i,
                "executable_plan_id": result.plan_id,
                "steps": {
                    "project_executable": {
                        "Status": "completed",
                        "ReceiptPayload": canonical_bytes(proof).hex(),
                    }
                },
            }
        assert bind_plan(ctx).status == ("ready" if good else "blocked")


def test_scoped_choices_latest_observation_and_revision(tmp_path, monkeypatch):
    app, snap, _, _, result = seed(tmp_path)
    store = app.repositories.plans.store
    ctx = RequestContext(DEMO_PERSONAS["lead-prod-b"], app.settings, app, "context-test")
    repo = read_models_for(ctx)
    assert repo.heads(snap.scope).source.freshness_hours == "0.08"
    assert list(store.display_source_ids(snap.scope)) == [snap.source_run_id]
    assert not list(store.display_source_ids(snap.scope + " "))
    assert not list(store.display_rows(snap.scope + " ", snap.id, "SnapshotJob"))
    assert not list(store.display_rows(snap.scope + " ", result.plan_id, "PlanAssignment"))
    assert not list(store.display_rows(snap.scope + " ", snap.source_run_id, "SourceRun"))
    with store.transaction("observations:" + snap.scope) as tx:
        tx.update(
            head=[2, "id"],
            runs={
                "id": {
                    "value": {
                        "as_of": "2026-10-26T18:30:00Z",
                        "receipts": [
                            {
                                "feed": "attendance_evidence",
                                "status": "CERTIFIED_EMPTY",
                                "complete": True,
                            }
                        ],
                    }
                }
            },
        )
    read = store.display_rows

    def no_full_tables(scope, key, table):
        assert table not in ("PlanAssignment", "FrozenGoal", "SnapshotJob")
        return read(scope, key, table)

    monkeypatch.setattr(store, "display_rows", no_full_tables)
    info = repo.context(snap.scope, repo.heads(snap.scope), ctx.identity.scope, app.clock.now())
    assert info["choices"]["teams"] == ["PROD-B"]
    assert info["choices"]["default_team"] == "PROD-B"
    assert info["shift"]["now"] == "2026-10-26T18:30:00Z"
    assert info["shift"]["current_shift_id"] == "DEMO:2026-10-26:S2"
    assert info["shift"]["next_shift_start_utc"] == "2026-10-27T03:00:00Z"
    assert info["evidence"]["feeds"][0]["status"] == "CERTIFIED_EMPTY"
    for i in range(3):
        with store.transaction("history:" + snap.scope) as tx:
            tx.setdefault("evaluation_heads", {})[str(i)] = [1, "eid"]
        assert repo.revision_stamp(snap.scope)[3:5] == (2, i + 1)


def test_serve_only_intact_table_pages(tmp_path):
    app, snap, _, _, result = seed(tmp_path)
    store = app.repositories.plans.store
    doc = store.display_publication(snap.scope)
    assert b'"gzip"' not in canonical_bytes(doc) and b'"signature"' not in canonical_bytes(doc)
    rows = "PlanAssignment"
    index = doc["tables"][result.plan_id][rows][0]
    page = store._folder("publication:" + snap.scope) / (index["sha"] + ".rows")
    raw = page.read_bytes()
    page.write_bytes(raw.replace(b"PROD-A", b"PROD-B"))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        next(store.display_rows(snap.scope, result.plan_id, rows))
    page.unlink()
    ctx = RequestContext(DEMO_PERSONAS["manager"], app.settings, app, "context-test")
    assert bind_plan(ctx).status == "blocked"
