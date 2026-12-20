"""Fixture process reuse must expire sooner than any of its authority."""

from base64 import b64decode, b64encode
from dataclasses import fields, is_dataclass, replace
from datetime import date, time, timedelta
from decimal import Decimal
from enum import Enum
from fractions import Fraction
from types import MappingProxyType

import pytest

from focus.data import snapshot_store as ss
from focus.data.readiness import DispositionBook
from focus.data.sql import SqlError
from tests.integration import test_cycle_replay as cycles
from tests.integration.test_pipeline_flow import worker

admitted = cycles.admitted
rebuilds = cycles.rebuilds


def _audit(value, seen):
    """Check every reachable input, including non-serialized derived indexes."""
    if isinstance(value, (str, int, bytes, Enum, date, time, timedelta, Decimal, Fraction, type(None))):
        return
    if id(value) in seen:
        return
    seen.add(id(value))
    if isinstance(value, DispositionBook):
        assert value.sealed
        for name in value.__slots__:
            _audit(getattr(value, name), seen)
    elif is_dataclass(value):
        assert value.__dataclass_params__.frozen
        for f in fields(value):
            _audit(getattr(value, f.name), seen)
    elif type(value) is MappingProxyType:
        for key, item in value.items():
            _audit(key, seen)
            _audit(item, seen)
    else:
        assert isinstance(value, (tuple, frozenset)), type(value)
        for item in value:
            _audit(item, seen)


def test_retained_binding_has_no_mutable_consumer_state(admitted):
    app = worker(admitted, "app")
    with ss.cycle_replay(app.services) as cycle:
        cycles._publish(admitted, app)
        saved = cycle.saved
        _audit(saved, set())
        assert saved.revisions[:2] == (1, 10)
        assert saved.permitted == ("DISPATCH", "FORECAST")
        assert len(saved.compressed_sha) == 32
        book = saved.snapshot.dispositions
        with pytest.raises(TypeError):
            book._final["other"] = "ADMITTED"
        with pytest.raises(AttributeError):
            book._sealed = False
        with pytest.raises(AttributeError):
            del book._reasons
        with pytest.raises(AttributeError):
            saved.snapshot.census.job_index._index = {}
        with pytest.raises(AttributeError):
            saved.compressed_sha = None
        board = ss._DispatchReplay(app.services)
        assert board.read(app.services, saved.snapshot.id) is saved.snapshot
        assert cycles._pair(app, "forecast")["status"] == "ok"
        assert cycle.saved is None
        with pytest.raises(SqlError, match="SOURCE_HEAD_MOVED"):
            board.read(app.services, saved.snapshot.id)
    assert board.original is None


@pytest.mark.parametrize("fault", ["head", "scope", "grant", "payload", "pid"])
def test_changed_authority_or_payload_stops_use_and_evicts(admitted, monkeypatch, fault):
    app = worker(admitted, "app")
    svc = app.services
    sources = svc.repositories.sources
    with ss.cycle_replay(svc) as cycle:
        cycles._publish(admitted, app)
        sid = cycle.saved.snapshot.id
        if fault == "head":
            previous = sources.head(app.scope)
            monkeypatch.setattr(
                sources, "head", lambda _: replace(previous, version=previous.version + 1)
            )
        elif fault == "scope":
            # Model misbinding in the host even if the service instance is unchanged.
            # This fixture owns a fresh service object for this one test.
            object.__setattr__(svc, "settings", replace(svc.settings, scope_key="other"))
        elif fault == "grant":

            def denied(scope):
                raise SqlError("ROLE_MISMATCH")

            monkeypatch.setattr(sources, "head", denied)
        elif fault == "pid":
            monkeypatch.setattr(ss, "getpid", lambda: cycle.pid + 1)
        else:
            get = sources.store.get

            def rewrapped(slot):
                state = get(slot)
                if slot == "artifact:" + sid:
                    # Change only the gzip member time. The raw payload remains identical.
                    blob = bytearray(b64decode(state["gzip"]))
                    blob[4] ^= 1
                    state["gzip"] = b64encode(blob).decode("ascii")
                return state

            monkeypatch.setattr(sources.store, "get", rewrapped)
        board = ss._DispatchReplay(svc)
        code = {"head": "SOURCE_HEAD_MOVED", "payload": "SNAPSHOT_REBUILD_MISMATCH"}.get(
            fault, "ROLE_MISMATCH"
        )
        with pytest.raises(SqlError, match=code):
            board.read(svc, sid)
        assert cycle.saved is None and board.original is board.services is None
        assert not svc.repositories.plans.head(app.scope, "FORECAST")


@pytest.mark.parametrize("code", ["LEASED", "CONTENDED", "LEASE_LOST", "STEP_FAILED", "died"])
def test_partial_pair_is_never_a_resident_hit(admitted, monkeypatch, code):
    app = worker(admitted, "app")
    run = app.run_step

    def fail(spec, row):
        if spec.name != "validate_forecast":
            return run(spec, row)
        if code == "died":
            raise SystemExit
        if code == "STEP_FAILED":
            return code
        raise SqlError(code)

    with ss.cycle_replay(app.services) as cycle:
        cycles._publish(admitted, app)
        assert cycle.saved
        monkeypatch.setattr(app, "run_step", fail)
        if code in ("LEASE_LOST", "died"):
            with pytest.raises(SystemExit if code == "died" else SqlError):
                cycles._pair(app, "forecast")
        else:
            result = cycles._pair(app, "forecast")
            assert result["code"] == code
        assert cycle.saved is None and ss._paired.get() is None
        assert not app.services.repositories.plans.head(app.scope, "FORECAST")


def test_restarted_worker_and_authorized_cache_miss_start_cold(admitted, rebuilds):
    first = worker(admitted, "app")
    with ss.cycle_replay(first.services) as cycle:
        cycles._publish(admitted, first)
        assert cycle.saved and rebuilds.call_count == 1
    app = worker(admitted, "app")
    with ss.cycle_replay(app.services) as other:
        result = cycles._pair(app, "forecast")
        assert result["status"] == "ok" and result["verified_input_reused"]
        assert rebuilds.call_count == 2 and not other.saved
