"""A53. A signed publication is an immutable target, never evidence of current readiness."""

from base64 import b64encode
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes, strict_loads
from focus.config import load_settings
from focus.data.acquisition import AcquireRequest, Dependencies, acquire_admit
from focus.data.dispatch_store import DispatchStore
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.snapshot_store import Snapshots
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.engine.schedule_cli import _launch
from focus.ids import digest_id
from focus.publication.dispatch import dispatch_check, worker_dispatch_check
from focus.publication.service import Publisher, prepare_publication
from focus.runtime import WorkerRun, build_services
from focus.validation.decode import decode_candidate
from tests.integration.test_economic_steering import steering_context
from tests.integration.test_validation_dispatch import _source


def _as(app, role):
    return replace(app, settings=replace(app.settings, role=role))


def _accepted(root):
    snap = steering_context(root).snapshot
    repos = RuntimeRepositories(FixtureStore(root / "journal"))
    app = build_services(
        load_settings({"FOCUS_RUNTIME_DIR": str(root.resolve()), "FOCUS_ROLE": "app"}),
        repositories=repos,
    )
    result = _launch(
        app,
        {
            "source_run": snap.source_run_id,
            "purpose": "EXECUTABLE",
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok" and result["validation"].valid
    candidate = result["candidate_id"]
    plan = decode_candidate(repos.plans.read_candidate(snap.scope, candidate))
    args = candidate, plan.purpose, "dispatch-plan"
    transfer = prepare_publication(app, *args[:2])
    Publisher(_as(app, "stager"), prepared=transfer).publish(*args, until="readback")
    signer = Publisher(_as(app, "signer"), accepted_by="fixture-admin")
    done = signer.publish(*args, until="accepted")
    assert done.current and len(plan.assignments) == 3
    return app, done.plan_id, plan.assignments


def _promote(root, app, **changes):
    _source(root, **changes)
    # Advance the fixture capture and synthetic source host clocks together.
    cutoff = app.clock.now() - timedelta(minutes=1)
    for path in (root / "fixtures/inputs/tiny").glob("*.json"):
        doc = strict_loads(path.read_bytes())
        receipt = doc["receipt"]
        for key in ("captured_at_utc", "covered_through_utc"):
            if key in receipt:
                receipt[key] = cutoff.isoformat()
        path.write_bytes(canonical_bytes(doc))
    store = app.repositories.plans.store
    req = AcquireRequest("fixture", app.settings.scope_key, cutoff, root.name, scenario="tiny")
    deps = Dependencies(
        replace(app.settings, app_root=root),
        app.policies,
        Sources(store, clock=FixedClock(cutoff)),
        Snapshots(store),
    )
    result = acquire_admit(req, deps)
    assert result.outcome == "PROMOTED", result
    return result


def _publication(app):
    # Fixture validations share the journal. Include every pre-existing receipt,
    # assignment, goal, signed stage, projection and head in this comparison.
    state = app.repositories.plans.store.get("publication:" + app.settings.scope_key)
    state["receipts"] = {k: v for k, v in state["receipts"].items() if v["kind"] != "DISPATCH"}
    return sha256(canonical_bytes(state)).hexdigest()


def _checked(app, plan_id, action):
    check = dispatch_check(app, plan_id, action.id)
    store = DispatchStore(app.repositories.plans.store, app.settings.scope_key)
    saved, repair = store.read(check.id)
    assert saved == check
    if check.allowed:
        assert repair is None and check.repair_request_id is None
    else:
        assert repair.dispatch_check_id == check.id and repair.id == check.repair_request_id
        assert repair.reason_code == check.reasons[0]
    proof = check.conflicting_receipt or app.repositories.plans.validation(
        app.settings.scope_key, check.validation_id
    )
    assert proof.kind == "DISPATCH" and not proof.required_skips
    assert proof.valid == check.allowed
    return check


def adverse_trial(root):
    app, plan_id, actions = _accepted(root)
    frozen = _publication(app)
    first, _, last = actions
    clean = _checked(app, plan_id, first)
    assert clean.allowed and clean.rank == 1 and not clean.reasons
    assert clean == _checked(app, plan_id, first)
    newer = replace(app, clock=FixedClock(app.clock.now() + timedelta(minutes=2)))
    fresh = _promote(root / "revoked", newer, revoked=True)
    revoked = _checked(newer, plan_id, first)
    assert revoked.source_run_id == fresh.run_id != clean.source_run_id
    assert not revoked.allowed and revoked.reasons[0] == "CERT_REVOKED"
    newer = replace(app, clock=FixedClock(app.clock.now() + timedelta(minutes=5)))
    adverse = _promote(root / "adverse", newer, revoked=True, adverse=True)
    blocked = _checked(newer, plan_id, last)
    assert blocked.source_run_id == adverse.run_id != revoked.source_run_id
    assert not blocked.allowed and {
        "CERT_REVOKED",
        "ATTENDANCE_WITHDRAWN",
        "CREW_INCOMPLETE",
        "SHORTAGE_REOPENED",
        "PART_NOT_RECEIVED",
        "PREDECESSOR_INCOMPLETE",
        "CALENDAR_NOT_WORKING",
        "CS_WINDOW_CLOSED",
        "PERSON_OVERLAP",
    } <= set(blocked.reasons)
    assert frozen == _publication(newer)
    return {
        "synthetic": True,
        "before": clean,
        "after": revoked,
        "dependent": blocked,
        "publication_before_sha256": frozen,
        "publication_after_sha256": _publication(newer),
    }


def test_a53_adverse_facts_after_acceptance_block_dispatch(tmp_path):
    adverse_trial(tmp_path)


def _request(app, plan_id, actions, team):
    scope = app.settings.scope_key
    kind = "dispatch_check"
    key = "check-scope"
    payload = canonical_bytes(
        {
            "op": "create_dispatch_check",
            "body": {
                "plan_id": plan_id,
                "assignment_ids": [a.id for a in actions],
                "idempotency_key": key,
            },
            "_server": {
                "grants": ["team_lead"],
                "requested_by": "lead",
                "scope": {"all_teams": False, "teams": [team], "person": None, "label": team},
            },
        }
    )
    return WorkerRun(
        digest_id("WRK", (kind, scope, key)),
        kind,
        scope,
        key,
        "app",
        "lead",
        payload,
        None,
        app.clock.now(),
    )


def test_scoped_worker_dispatch_replay_and_expiry(tmp_path):
    app, plan_id, actions = _accepted(tmp_path)
    scope = app.settings.scope_key
    first, second, _ = actions
    request = _request(app, plan_id, [second, first], first.pool.team)
    store = DispatchStore(app.repositories.plans.store, scope)
    with pytest.raises(SqlError, match="APP_ROLE_REQUIRED"):
        dispatch_check(_as(app, "web"), plan_id, first.id)
    with pytest.raises(SqlError, match="NOT_EXECUTABLE_CAPABILITY"):
        dispatch_check(app, digest_id("PLN", "other"), first.id)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        worker_dispatch_check(app, replace(request, scope_key="another-site"))
    with pytest.raises(SqlError, match="INVALID_DISPATCH_REQUEST"):
        worker_dispatch_check(app, replace(request, requested_by="other"))
    with pytest.raises(SqlError, match="INVALID_ASSIGNMENTS"):
        worker_dispatch_check(app, _request(app, plan_id, [first] * 51, first.pool.team))
    with pytest.raises(SqlError, match="ASSIGNMENT_NOT_FOUND"):
        worker_dispatch_check(app, _request(app, plan_id, actions, "other-team"))
    result = worker_dispatch_check(app, request)
    assert [check["rank"] for check in result["checks"]] == [2, 1]
    assert all(c["allowed"] and c["validation_persisted"] for c in result["checks"])
    assert result == worker_dispatch_check(app, request)
    clean, repair = store.read(result["checks"][1]["id"])
    assert clean.allowed and repair is None
    with pytest.raises(SqlError, match="DISPATCH_ID_REUSED_WITH_DIFFERENT_CONTENT"):
        store.record(replace(clean, rank=8), 1, 1)
    with pytest.raises(SqlError, match="PLAN_HEAD_MOVED"):
        store.record(clean, 2, 1)
    with pytest.raises(SqlError, match="SOURCE_HEAD_VERSION_CONFLICT"):
        store.record(clean, 1, 2)
    with pytest.raises(SqlError, match="DISPATCH_NOT_FOUND"):
        DispatchStore(store.store, scope + "other").read(clean.id)

    # The VAL key binds the action and the current source, not the clock.
    # Later evidence of expiry must never revive the old clean receipt.
    elapsed = _checked(replace(app, clock=FixedClock(first.end)), plan_id, first)
    assert not elapsed.allowed and "ASSIGNMENT_ELAPSED" in elapsed.reasons
    assert elapsed.validation_id == clean.validation_id
    assert not elapsed.validation_persisted and elapsed.conflicting_receipt
    assert app.repositories.plans.validation(scope, clean.validation_id).valid
    assert store.read(clean.id) == (clean, None)

    with store.store.transaction("publication:" + scope) as state:
        original_signature = state["plans"][plan_id]["signature"]
        state["plans"][plan_id]["signature"] = b64encode(bytes(32)).decode()
    pending = actions[-1]
    with pytest.raises(SqlError, match="ACCEPTANCE_RECEIPT_MISMATCH"):
        dispatch_check(app, plan_id, pending.id)
    with pytest.raises(SqlError, match="DISPATCH_NOT_FOUND"):
        store.read(digest_id("DCK", (plan_id, pending.id, app.clock.now())))
    with store.store.transaction("publication:" + scope) as state:
        state["plans"][plan_id]["signature"] = original_signature
        stage = state["plans"][plan_id]["stage_id"]
        state["stages"][stage]["gzip"] = "AAAA"
    with pytest.raises(SqlError, match="ACCEPTED_PLAN_MISMATCH"):
        dispatch_check(app, plan_id, first.id)


if __name__ == "__main__":
    from pathlib import Path
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as tmp:
        print(canonical_bytes(adverse_trial(Path(tmp))).decode())
