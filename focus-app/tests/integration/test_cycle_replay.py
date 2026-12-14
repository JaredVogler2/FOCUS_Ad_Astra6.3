"""A synthetic app worker can retain one checked cut, but no dispatch or decision."""

from dataclasses import replace
from unittest.mock import Mock

import pytest

from focus.codec import strict_loads
from focus.data import snapshot_store as ss
from focus.data.sql import SqlError
from tests.integration import test_paired_replay as pairs
from tests.integration.test_pipeline_flow import progress, worker

_pair = pairs._pair
admitted = pairs.admitted
rebuilds = pairs.rebuilds


def _publish(ctx, app):
    result = _pair(app)
    assert result["status"] == "ok" and result["verified_input_reused"]
    progress(ctx, "stager", "signer")
    assert app.run_role(step="project_executable")["status"] == "ok"


def test_revalidate_unchanged_cut_in_each_role_invocation(admitted, rebuilds, monkeypatch):
    app = worker(admitted, "app")
    services = app.services
    sid = strict_loads(app.steps()[0].receipt)["snapshot_id"]
    original = ss._AppReplay.recheck
    checked = Mock()

    def recheck(pair, *args):
        result = original(pair, *args)
        checked(result.id)
        return result

    monkeypatch.setattr(ss._AppReplay, "recheck", recheck)
    with ss.cycle_replay(services) as state:
        _publish(admitted, app)
        assert checked.call_count == 1 and state.saved.snapshot.id == sid
        board = ss._DispatchReplay(services)
        assert board.read(services, sid) is state.saved.snapshot
        assert board.read(services, sid) is state.saved.snapshot
        assert checked.call_count == 3
        board.close()
        result = _pair(app, "forecast")
        assert result["status"] == "ok" and result["verified_input_reused"]
        assert checked.call_count == 5
        assert state.counts == {"rebuilt": 1, "schedule": 1, "dispatch": 1}
    assert state.saved is state.services is None
    assert rebuilds.call_count == 1
    assert ss._DispatchReplay(services).read(services, sid).id == sid
    assert rebuilds.call_count == 2


@pytest.mark.parametrize("fault", ["snapshot", "capture"])
def test_tamper_after_executable_stops_dispatch_and_forecast(admitted, monkeypatch, fault):
    app = worker(admitted, "app")
    services = app.services
    sid = strict_loads(app.steps()[0].receipt)["snapshot_id"]
    store = services.repositories.sources.store
    get = store.get

    def corrupted(slot):
        data = get(slot)
        if fault == "snapshot" and slot == "artifact:" + sid:
            data["fields"]["CensusJobs"] += 1
        if fault == "capture" and slot.startswith("capture:"):
            data["gzip"] = "YQ=="
        return data

    with ss.cycle_replay(services) as cycle:
        _publish(admitted, app)
        monkeypatch.setattr(store, "get", corrupted)
        with pytest.raises(SqlError):
            ss._DispatchReplay(services).read(services, sid)
        result = _pair(app, "forecast")
        assert result["status"] == "error" and not result["completed"]
        assert not services.repositories.plans.head(app.scope, "FORECAST")
        assert cycle.counts == {"rebuilt": 1, "schedule": 0, "dispatch": 0}


def test_no_cross_worker_or_snapshot_borrow(admitted, monkeypatch):
    app = worker(admitted, "app")
    svc = app.services
    for other in (
        worker(admitted, "stager").services,
        replace(svc, settings=replace(svc.settings, mode="live")),
    ):
        with pytest.raises(SqlError, match="ROLE_MISMATCH"), ss.cycle_replay(other):
            pytest.fail("unsafe context")
    with ss.cycle_replay(svc) as cycle:
        _publish(admitted, app)
        sid = cycle.saved.snapshot.id
        with pytest.raises(SqlError, match="ROLE_MISMATCH"), ss.cycle_replay(svc):
            pytest.fail("nested context")
        stranger = worker(admitted, "app").services
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            ss._DispatchReplay(stranger).read(stranger, sid)
        with pytest.raises(SqlError, match="SNAPSHOT_REBUILD_MISMATCH"):
            ss._DispatchReplay(svc).read(svc, "SNP-" + "0" * 64)
        monkeypatch.setattr(ss, "getpid", lambda: cycle.pid + 1)
        with pytest.raises(SqlError, match="ROLE_MISMATCH"):
            ss._DispatchReplay(svc).read(svc, sid)
