"""Check an opt-in synthetic board against ordinary, independently scoped dispatch."""

from base64 import b64encode
from dataclasses import replace
from datetime import timedelta
from gzip import compress
from unittest.mock import Mock

import pytest

from focus.codec import canonical_bytes
from focus.data import snapshot_builder, snapshot_store
from focus.data.dispatch_store import DispatchStore
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.publication import dispatch
from tests.integration.test_dispatch_accepted import _accepted, _as, _promote, _publication
from tests.integration.test_scoped_sql_payload import RAW, SID, app  # noqa: F401


@pytest.fixture
def board(tmp_path):
    services, plan_id, actions = _accepted(tmp_path)
    ids = tuple(a.id for a in actions)
    teams = frozenset(a.pool.team for a in actions)
    assert len(teams) == 1
    return services, plan_id, ids, teams


def _spy(monkeypatch, owner, name):
    observed = Mock(wraps=getattr(owner, name))
    monkeypatch.setattr(owner, name, observed)
    return observed


def _after_batch(monkeypatch, callback):
    # Simulate a source revision, clock change or corruption between checks.
    original = dispatch._dispatch
    seen = []

    def check(*args, replay=None):
        seen.append(replay)
        result = original(*args, replay=replay)
        callback(len(seen), result)
        return result

    monkeypatch.setattr(dispatch, "_dispatch", check)
    return seen


def _closed(replays):
    replay = replays[0]
    assert all(r is replay for r in replays)
    assert replay.original is replay.current is replay.services is None


def test_same_bytes_two_batches_and_new_invocation_rebuilds(board, monkeypatch):
    svc, plan_id, ids, teams = board
    frozen = _publication(svc)
    rebuild = _spy(monkeypatch, snapshot_builder, "rebuild_from_run")
    verify = _spy(monkeypatch, dispatch, "validate_dispatch_batch")
    accepted = _spy(monkeypatch, dispatch, "_accepted")
    reference = [
        c for batch in (ids[:2], ids[2:]) for c in dispatch._dispatch(svc, plan_id, batch, teams)
    ]
    assert rebuild.call_count == verify.call_count == accepted.call_count == 2
    for observer in (rebuild, verify, accepted):
        observer.reset_mock()
    result = dispatch._dispatch_batches(*board, batch_size=2)
    assert canonical_bytes(result) == canonical_bytes(reference)
    assert [c.allowed for c in result] == [True, True, False]
    assert rebuild.call_count == 1
    assert verify.call_count == accepted.call_count == 2
    first, second = verify.call_args_list
    assert first.args[0] is second.args[0]
    assert first.kwargs["inp"] is not second.kwargs["inp"]
    assert first.args[2] is not second.args[2]
    assert dispatch._dispatch_batches(*board, batch_size=2) == reference
    assert rebuild.call_count == 2 and verify.call_count == accepted.call_count == 4
    assert frozen == _publication(svc)


def test_clock_expiry_is_rechecked_even_when_both_cuts_are_unchanged(board, monkeypatch):
    svc, pid, ids, teams = board
    clock = Mock()
    clock.now.return_value = svc.clock.now()
    caller = replace(svc, clock=clock)
    rebuild = _spy(monkeypatch, snapshot_builder, "rebuild_from_run")

    def advance(n, checks):
        if n == 1:
            assert checks[0].allowed
            clock.now.return_value += timedelta(hours=25)

    seen = _after_batch(monkeypatch, advance)
    first, later = dispatch._dispatch_batches(caller, pid, ids[:2], teams, batch_size=1)
    assert first.allowed and not later.allowed and "SOURCE_STALE" in later.reasons
    assert first.source_run_id == later.source_run_id
    assert rebuild.call_count == 1
    _closed(seen)


def test_updated_source_keeps_original_and_rechecks_new_current(board, tmp_path, monkeypatch):
    svc, pid, ids, teams = board
    clock = Mock()
    clock.now.return_value = svc.clock.now()
    caller = replace(svc, clock=clock)
    frozen = _publication(svc)
    promoted = []
    with monkeypatch.context() as m:
        verify = _spy(m, dispatch, "validate_dispatch_batch")
        replays = []
        rebuild = snapshot_builder.rebuild_from_run

        def rebuilding(run, *args, **kwargs):
            if args[0].store is svc.repositories.plans.store:
                replays.append(run)
            return rebuild(run, *args, **kwargs)

        m.setattr(snapshot_builder, "rebuild_from_run", rebuilding)

        def promote(n, _):
            if n == 1:
                clock.now.return_value += timedelta(minutes=2)
                promoted.append(_promote(tmp_path / "revoked", caller, revoked=True))

        seen = _after_batch(m, promote)
        result = dispatch._dispatch_batches(caller, pid, ids, teams, batch_size=1)
    first, second, last = result
    assert first.allowed and not second.allowed and "CERT_REVOKED" in second.reasons
    assert first.source_run_id != second.source_run_id == last.source_run_id == promoted[0].run_id
    assert replays == [first.source_run_id, second.source_run_id]
    checks = verify.call_args_list
    assert len(checks) == 3
    assert checks[0].args[0] is checks[1].args[0] is checks[2].args[0]
    assert checks[0].kwargs["current_snapshot"] is checks[0].args[0]
    assert checks[1].kwargs["current_snapshot"] is checks[2].kwargs["current_snapshot"]
    assert checks[1].kwargs["current_snapshot"] is not checks[0].args[0]
    assert (second, last) == dispatch._dispatch(caller, pid, ids[1:], teams)
    assert frozen == _publication(svc)
    _closed(seen)


@pytest.mark.parametrize(
    ("fault", "code"),
    [
        ("scope", "SNAPSHOT_NOT_FOUND"),
        ("capture", "DATASET_HASH_MISMATCH"),
        ("journal", "SNAPSHOT_REBUILD_MISMATCH"),
        ("header", "SNAPSHOT_REBUILD_MISMATCH"),
        ("code", "SNAPSHOT_REBUILD_MISMATCH"),
        ("team", "ASSIGNMENT_NOT_FOUND"),
        ("signature", "ACCEPTANCE_RECEIPT_MISMATCH"),
        ("head", "NOT_EXECUTABLE_CAPABILITY"),
    ],
)
def test_batch_two_never_uses_stale_authority_or_input(board, monkeypatch, fault, code):
    svc, pid, ids, _ = board
    scope = svc.settings.scope_key
    store = svc.repositories.plans.store
    get = store.get
    verify = _spy(monkeypatch, dispatch, "validate_dispatch_batch")

    def altered(slot):
        state = get(slot)
        if slot.startswith("capture:") and fault == "capture":
            state["gzip"] = "YQ=="
        if slot.startswith("artifact:SNP-"):
            if fault == "scope":
                state["scope"] += " "
            elif fault == "header":
                state["fields"]["CensusJobs"] += 1
        if slot.startswith("source:RUN-"):
            if fault == "journal":
                state["datasets"]["master_task_list"]["receipt"]["receipt"]["changed"] = True
            elif fault == "code":
                state["code_ref"] = "changed"
        if slot == "publication:" + scope:
            if fault == "team":
                for a in state["models"][pid]["rows"]["PlanAssignment"]:
                    a["Team"] = "wrong"
            elif fault == "signature":
                state["plans"][pid]["signature"] = b64encode(bytes(32)).decode()
        return state

    def mutate(n, _):
        if n == 1:
            if fault == "head":
                monkeypatch.setattr(svc.repositories.plans, "head", lambda *_: None)
            else:
                monkeypatch.setattr(store, "get", altered)

    seen = _after_batch(monkeypatch, mutate)
    with pytest.raises(SqlError, match=code):
        dispatch._dispatch_batches(*board, batch_size=2)
    _closed(seen)
    assert len(seen) == 2 and verify.call_count == 1
    with pytest.raises(SqlError, match="DISPATCH_NOT_FOUND"):
        DispatchStore(store, scope).read(digest_id("DCK", (pid, ids[-1], svc.clock.now())))


def test_changed_current_capture_stops_batch_even_if_original_is_intact(board, tmp_path, monkeypatch):
    svc, pid, ids, teams = board
    store = svc.repositories.plans.store
    get = store.get
    fresh = _promote(tmp_path / "current", svc, revoked=True)
    verify = _spy(monkeypatch, dispatch, "validate_dispatch_batch")

    def altered(slot):
        state = get(slot)
        if slot == "source:" + fresh.run_id:
            state["datasets"]["master_task_list"]["receipt"]["receipt"]["tampered"] = True
        return state

    def mutate(n, checks):
        if n == 1:
            assert checks[0].source_run_id == fresh.run_id and "CERT_REVOKED" in checks[0].reasons
            monkeypatch.setattr(store, "get", altered)

    seen = _after_batch(monkeypatch, mutate)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        dispatch._dispatch_batches(svc, pid, ids, teams, batch_size=2)
    _closed(seen)
    assert verify.call_count == 1


def test_process_scope_role_and_per_batch_limit(board, monkeypatch):
    svc, pid, ids, teams = board
    for caller in (_as(svc, "web"), replace(svc, settings=replace(svc.settings, mode="live"))):
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            dispatch._dispatch_batches(caller, pid, ids, teams)
    for other in (None, frozenset(), teams.union({"other"})):
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            dispatch._dispatch_batches(svc, pid, ids, other)
    for size in (0, True, 51):
        with pytest.raises(SqlError, match="INVALID_ASSIGNMENTS"):
            dispatch._dispatch_batches(*board, batch_size=size)
    with pytest.raises(SqlError, match="INVALID_ASSIGNMENTS"):
        dispatch._dispatch_batches(svc, pid, ids + ids, teams, batch_size=1)
    replay = snapshot_store._DispatchReplay(svc)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        replay.read(replace(svc), SID)
    monkeypatch.setattr(snapshot_store, "getpid", lambda: replay.pid + 1)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        replay.read(svc, SID)
    replay.close()


def test_scoped_sql_rereads_digest_and_rejects_wire_change(app):  # noqa: F811
    svc = app.services
    svc.settings.mode = "fixture"
    replay = snapshot_store._DispatchReplay(svc)
    try:
        assert replay.read(svc, SID) is app.snapshot
        assert replay.read(svc, SID) is app.snapshot
        app.db.blob = compress(RAW, mtime=1)
        with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
            replay.read(svc, SID)
        app.db.scope = svc.settings.scope_key.lower()
        with pytest.raises(SqlError, match="SNAPSHOT_NOT_FOUND"):
            replay.read(svc, SID)
        assert app.db.reads == ["gzip", "hash", "hash"] and len(app.db.checks) == 4
        assert app.rebuild.call_count == app.journal.call_count == 1
    finally:
        replay.close()


def test_isolated_wire_rejection_discards_both_cuts_and_requires_full_retry(app):  # noqa: F811
    svc = app.services
    svc.settings.mode = "fixture"
    replay = snapshot_store._DispatchReplay(svc)
    raw = app.db.blob
    assert replay.read(svc, SID) is app.snapshot
    assert replay.read(svc, SID, current=True) is app.snapshot
    app.db.blob = compress(RAW, mtime=1)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        replay.read(svc, SID, current=True)
    assert replay.original is replay.current is None
    app.db.blob = raw
    assert replay.read(svc, SID) is app.snapshot
    assert app.db.reads == ["gzip", "gzip", "hash", "gzip"]
    assert app.rebuild.call_count == 3
    replay.close()
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        replay.read(svc, SID)


@pytest.mark.parametrize(
    "change", ["mode", "role", "scope_key", "thread", "pid", "policies", "catalog", "factory", "limit"]
)
def test_isolated_retry_cannot_change_authority(app, monkeypatch, change):  # noqa: F811
    svc = app.services
    svc.settings.mode = "fixture"
    replay = snapshot_store._DispatchReplay(svc)
    replay.read(svc, SID)
    app.db.blob = compress(RAW, mtime=1)
    with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
        replay.read(svc, SID)
    if change == "thread":
        previous = snapshot_store.get_ident()
        monkeypatch.setattr(snapshot_store, "get_ident", lambda: previous + 1)
    elif change == "pid":
        monkeypatch.setattr(snapshot_store, "getpid", lambda: replay.pid + 1)
    elif change == "catalog":
        app.db.catalog = object()
    elif change == "factory":
        app.db.factory = Mock(settings=svc.settings)
    elif change == "limit":
        svc.repositories.plans.limit += 1
    elif change == "policies":
        svc.policies = object()
    else:
        setattr(svc.settings, change, "other")
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        replay.read(svc, SID)
    assert replay.services is replay.owner is replay.original is replay.current is None
    assert app.db.reads == ["gzip", "hash"]
