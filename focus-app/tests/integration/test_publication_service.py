"""Run the actual workers against independently recovered, immutable fixture cuts."""

import shutil
from dataclasses import replace

import pytest

from focus.codec import strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.engine.schedule_cli import _launch
from focus.publication import service
from focus.publication.service import Publisher, prepare_publication
from focus.runtime import build_services
from tests.integration.validator_cases import prepare


def role(app, name):
    return replace(app, settings=replace(app.settings, role=name))


def schedule(app, snap, purpose="EXECUTABLE", *, key="first"):
    result = _launch(
        app,
        {
            "source_run": snap.source_run_id,
            "purpose": purpose,
            "budget_seconds": 30,
            "max_moves": 0,
            "solver_enabled": False,
        },
    )
    assert result["status"] == "ok", result.get("code")
    return result["candidate_id"], purpose, key + "-" + purpose


def seed(root):
    app, snap = prepare(root)
    args = schedule(app, snap)
    ready = prepare_publication(app, *args[:2])
    Publisher(role(app, "stager"), prepared=ready).publish(*args, until="readback")
    done = Publisher(role(app, "signer"), accepted_by="fixture-admin").publish(*args, until="accepted")
    return app, snap, args, ready, done


def second(root):
    app, _, _, _, previous = seed(root)
    app, snap = prepare(root, key="second")
    assert snap.sections["incumbent"]["EXECUTABLE"] == previous.plan_id
    args = schedule(app, snap, key="second")
    ready = prepare_publication(app, *args[:2])
    return app, snap, args, ready, previous


def isolated(data, root):
    app, *rest = data
    cfg = replace(app.settings, runtime_dir=root)
    shutil.copytree(app.settings.runtime_dir, root)
    store = FixtureStore(root / cfg.scenario_id)
    return (build_services(cfg, repositories=RuntimeRepositories(store), clock=app.clock), *rest)


@pytest.fixture(scope="module")
def initial(tmp_path_factory):
    return second(tmp_path_factory.mktemp("original"))


@pytest.fixture
def trial(initial, tmp_path):
    return isolated(initial, tmp_path / "recovered")


BOUNDARIES = (
    "stage",
    "readback",
    "sign",
    "accept",
    "read_model",
    "manifest",
    "finalize",
    "client_timeout",
)


class Crash(Exception):
    pass


def state(app):
    return app.repositories.plans.store.get("publication:" + app.settings.scope_key)


def recover_at(trial, stop):
    app, snap, args, ready, previous = trial
    before = state(app)
    seen = []

    def crash(phase):
        seen.append(phase)
        if phase == stop:
            raise Crash(phase)

    stager = role(app, "stager")
    signer = role(app, "signer")
    with pytest.raises(Crash, match=stop):
        Publisher(stager, prepared=ready, checkpoint=crash).publish(*args, until="readback")
        Publisher(signer, accepted_by="fixture-admin", checkpoint=crash).publish(
            *args, until="accepted"
        )
    assert seen == list(BOUNDARIES[: BOUNDARIES.index(stop) + 1])
    interrupted = state(app)
    committed = "finalize" in seen
    assert len(interrupted["plans"]) == 1 + ("accept" in seen)
    assert len(interrupted["models"]) == 1 + ("read_model" in seen)
    assert len(interrupted["history"]["EXECUTABLE"]) == 1 + committed
    head = app.repositories.plans.head(snap.scope, "EXECUTABLE")
    assert head.version == 1 + committed
    assert (head.plan_id == previous.plan_id) == (not committed)
    if stop in ("stage", "readback"):
        Publisher(stager).recover(args[-1])
    recovered = Publisher(signer, accepted_by=None if "accept" in seen else "fixture-admin").recover(
        args[-1]
    )
    assert recovered.current and recovered.head_version == 2
    assert recovered.content_sha == ready.expected.content_sha
    assert recovered.counts["CommitmentResult"] > 0
    assert Publisher(stager).recover(args[-1]).stage_id == recovered.stage_id
    assert Publisher(signer).recover(args[-1]) == recovered
    old = Publisher(signer).recover("first-EXECUTABLE")
    assert old.plan_id == previous.plan_id and not old.current
    after = state(app)
    history = after["history"]["EXECUTABLE"]
    assert len(after["plans"]) == len(after["models"]) == len(history) == 2
    assert [r["plan_id"] for r in history] == [previous.plan_id, recovered.plan_id]
    assert after["heads"]["EXECUTABLE"] == history[-1]
    assert before["goals"] and all(after["goals"][k] == v for k, v in before["goals"].items())
    return {
        "crash_after": stop,
        "interrupted_head_version": head.version,
        "accepted_before_retry": len(interrupted["plans"]) - 1,
        "projected_before_retry": len(interrupted["models"]) - 1,
        "recovered_plan": recovered.plan_id,
        "recovered_version": recovered.head_version,
        "history_rows": len(history),
        "old_goals_unchanged": len(before["goals"]),
        "repeat_stable": True,
        "old_replay_became_current": old.current,
    }


@pytest.mark.parametrize("phase", BOUNDARIES)
def test_a51_crash_at_every_boundary_recovers(trial, phase):
    recover_at(trial, phase)


def test_a143_signer_projects_from_signed_payload_only(trial, monkeypatch):
    from focus.publication.goals import freeze_goals

    app, snap, args, ready, _ = trial
    Publisher(role(app, "stager"), prepared=ready).publish(*args, until="readback")
    get = FixtureStore.get

    def guard(store, slot):
        assert not slot.startswith(("artifact:SNP-", "source:")), slot
        return get(store, slot)

    monkeypatch.setattr(FixtureStore, "get", guard)
    signer = Publisher(role(app, "signer"), accepted_by="fixture-admin")
    done = signer.publish(*args, until="accepted")
    assert done.current
    expected = freeze_goals(ready.raw, done.plan_id, done.accepted_at, app.policies.grading)
    assert len(expected) == done.goals > 0
    assert all(app.repositories.plans.goal(snap.scope, g.id) == g for g in expected)
    rows = service.projections.read_model_rows(ready.raw)
    assert service.projections.manifest(done.plan_id, rows) == (done.counts, done.manifest_sha)
    assert service.projections.verify(app, done.plan_id) == (done.manifest_sha, done.manifest_sha, True)


def test_a52_tamper_replay_wrong_scope_skipped_check_synthetic_unauthorized(trial, monkeypatch):
    app, snap, args, ready, previous = trial
    candidate, purpose, key = args
    sign = role(app, "signer")
    stager = role(app, "stager")
    unauthorized = Publisher(app, accepted_by="fake")
    with pytest.raises(SqlError, match="SIGNER_ROLE_REQUIRED"):
        unauthorized.publish(*args, until="accepted")
    with pytest.raises(SqlError, match="STAGER_ROLE_REQUIRED"):
        unauthorized.publish(*args, until="readback")
    with pytest.raises(SqlError, match="PURPOSE_NOT_PUBLISHABLE"):
        Publisher(stager).publish(candidate, "SCENARIO", key, until="readback")
    with pytest.raises(SqlError, match="STAGE_IDEMPOTENCY_CONFLICT"):
        Publisher(stager, prepared=ready).publish(
            candidate, purpose, "first-EXECUTABLE", until="readback"
        )
    staged = Publisher(stager, prepared=ready).publish(*args, until="readback")
    with pytest.raises(SqlError, match="ACCEPTOR_REQUIRED"):
        Publisher(sign).recover(key)
    wrong = replace(sign, settings=replace(sign.settings, scope_key=snap.scope + "-other"))
    with pytest.raises(SqlError, match="STAGE_NOT_FOUND"):
        Publisher(wrong, accepted_by="fixture-admin").recover(key)
    signer = Publisher(sign, accepted_by="fixture-admin")
    plans = app.repositories.plans
    proof = plans.validation(snap.scope, staged.readback_validation_id)
    skipped = dict(proof.coverage)
    skipped["V5"] = replace(skipped["V5"], status="SKIPPED", reason="TEST")
    invalid = replace(proof, coverage=skipped, required_skips=1, valid=False)
    with monkeypatch.context() as patch:
        original = plans.validation
        patch.setattr(
            plans,
            "validation",
            lambda scope, identity: invalid if identity == proof.id else original(scope, identity),
        )
        with pytest.raises(SqlError, match="NO_CLEAN_READBACK"):
            signer.recover(key)
    with monkeypatch.context() as patch:
        patch.setattr(service.signing, "sign", lambda *args: bytes(32))
        with pytest.raises(SqlError, match="SIGNATURE_VERIFY_FAILED"):
            signer.recover(key)
    with monkeypatch.context() as patch:
        patch.setattr(service.records, "signer_bytes", lambda *_: ready.raw + b" ")
        with pytest.raises(SqlError, match="STAGE_PAYLOAD_SHA_MISMATCH"):
            signer.recover(key)
    from tests.integration.validator_cases import change

    plan = service.serializer.read_document(ready.raw)["plan"]
    first = plan.assignments[0]
    member = first.crew[0]
    virtual = replace(member, person=replace(member.person, namespace="virtual:fixture"))
    forged = change(
        plan, assignments=(replace(first, crew=(virtual, *first.crew[1:])), *plan.assignments[1:])
    )
    assert "SYNTHETIC_IN_EXECUTABLE" in service.publication_capability(forged, proof)
    assert set(state(app)["plans"]) == {previous.plan_id}


def test_atomic_projection_failure_leaves_no_rows(trial, monkeypatch):
    from contextlib import contextmanager

    app, snap, args, ready, previous = trial
    Publisher(role(app, "stager"), prepared=ready).publish(*args, until="readback")
    signer = Publisher(role(app, "signer"), accepted_by="fixture-admin")
    store = app.repositories.plans.store
    transaction = store.transaction

    @contextmanager
    def interrupt(slot):
        with transaction(slot) as doc:
            yield doc
            if slot == "publication:" + snap.scope and len(doc.get("models", {})) > 1:
                raise Crash("uncommitted projection")

    with monkeypatch.context() as patch:
        patch.setattr(store, "transaction", interrupt)
        with pytest.raises(Crash, match="uncommitted projection"):
            signer.publish(*args, until="accepted")
    assert set(state(app)["models"]) == {previous.plan_id}
    assert len(state(app)["plans"]) == 2
    assert app.repositories.plans.head(snap.scope, args[1]).plan_id == previous.plan_id
    done = Publisher(role(app, "signer")).recover(args[-1])
    assert done.head_version == 2 and done.current


def test_executable_first_forecast_second_same_snapshot(trial):
    app, snap, args, ready, previous = trial
    forecast = schedule(app, snap, "FORECAST", key="next")
    with pytest.raises(SqlError, match="EXECUTABLE_FIRST"):
        prepare_publication(app, *forecast[:2])
    Publisher(role(app, "stager"), prepared=ready).publish(*args, until="readback")
    signer = Publisher(role(app, "signer"), accepted_by="fixture-admin")
    done = signer.publish(*args, until="accepted")
    assert done.current and done.plan_id != previous.plan_id
    goals = state(app)["goals"]
    ready = prepare_publication(app, *forecast[:2])
    assert strict_loads(ready.raw)["plan"]["snapshot_id"] == snap.id
    Publisher(role(app, "stager"), prepared=ready).publish(*forecast, until="readback")
    result = signer.publish(*forecast, until="accepted")
    assert result.current and result.goals == 0 and result.delivery is not None
    assert state(app)["goals"] == goals
    assert signer.recover(forecast[-1]).delivery.status == "REPLAY"
