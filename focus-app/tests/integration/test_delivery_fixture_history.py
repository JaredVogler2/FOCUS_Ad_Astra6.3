"""Delivery recording validates each current publication revision without re-decoding it per line."""

from dataclasses import replace

import pytest

from focus.codec import strict_loads
from focus.data.fixture_store import FixtureStore, _pointer
from focus.data.history_store import DeliveryObservation
from focus.data.sql import SqlError
from tests.integration.test_delivery_commitments import DAY, LINE, NOW, _publish, _recorder
from tests.sql import test_plan_store

scenario = test_plan_store.scenario


@pytest.fixture
def store(tmp_path):
    return FixtureStore(tmp_path / "delivery-history")


def _row(scope, plan):
    return DeliveryObservation(
        scope, LINE, plan, 0, "ESTABLISHED", DAY, None, DAY, DAY, None, 0, {"synthetic": True}, NOW
    )


def test_fifty_aircraft_read_one_publication_document(scenario, store, monkeypatch):
    dates = {LINE + i: (DAY if i % 4 else None) for i in range(50)}
    plan = _publish(scenario, "fleet", dates)
    recorder = _recorder(scenario)
    get, revision = store.get, store.revision_id
    publication = "publication:" + recorder.scope
    reads = []
    checks = []

    def counted_get(slot):
        if slot == publication:
            reads.append(slot)
        return get(slot)

    def counted_revision(slot):
        if slot == publication:
            checks.append(slot)
        return revision(slot)

    monkeypatch.setattr(store, "get", counted_get)
    monkeypatch.setattr(store, "revision_id", counted_revision)
    accepted = recorder.record_accepted_plan(plan, dates)
    assert accepted.aircraft_observed == len(dates)
    assert len(checks) >= len(dates) + 1
    assert recorder.record_accepted_plan(plan, {}) == replace(accepted, status="REPLAY")
    assert len(recorder.history.delivery_observations(recorder.scope, "FORECAST")) == len(dates)
    assert len(recorder.events()) == sum(day is not None for day in dates.values())
    assert reads == [publication]


@pytest.mark.parametrize("damage", ["payload", "summary"])
def test_cached_plan_cannot_hide_fixture_damage(scenario, store, damage):
    dates = {LINE: DAY}
    plan = _publish(scenario, "cut", dates)
    recorder = _recorder(scenario)
    scope, history = recorder.scope, recorder.history
    assert recorder.projections(plan) == dates
    slot = "publication:" + scope
    folder = store._folder(slot)
    path = folder / "HEAD"
    pointer = strict_loads(path.read_bytes())
    if damage == "payload":
        # The pointer does not move. The next write must still verify its bytes.
        with (folder / (pointer["sha"] + ".json")).open("ab") as stream:
            stream.write(b" ")
    else:
        # Even a self-consistent summary must match the same committed contents.
        assert pointer["display"]
        path.write_bytes(_pointer(slot, pointer["version"], pointer["sha"], {}))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        history.record_delivery_observation(_row(scope, plan), purpose="FORECAST")
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        history.record_delivery_receipt(scope, plan, 0, (), NOW, purpose="FORECAST")
    assert not store.get("history:" + scope)


def test_concurrent_finalize_during_index_read_preserves_exact_scope(scenario, store, monkeypatch):
    plan = _publish(scenario, "concurrent", {LINE: DAY}, finalize=False)
    recorder = _recorder(scenario)
    scope, history = recorder.scope, recorder.history
    plans = scenario[0]
    original = store.get
    reads = []

    def finalize_after_read(slot):
        publication = original(slot)
        if slot == "publication:" + scope:
            reads.append(slot)
            if len(reads) == 1:
                assert plans.finalize(scope, plan, 0, NOW) == 1
        return publication

    monkeypatch.setattr(store, "get", finalize_after_read)
    observation = _row(scope, plan)
    with pytest.raises(SqlError, match="DELIVERY_REQUIRES_FINALIZED_PLAN"):
        history.record_delivery_observation(observation, purpose="FORECAST")
    assert not history.record_delivery_observation(observation, purpose="FORECAST")
    assert len(reads) == 2
    with pytest.raises(SqlError, match="DELIVERY_REQUIRES_FINALIZED_PLAN"):
        history.record_delivery_observation(observation, purpose="EXECUTABLE")
    with pytest.raises(SqlError, match="REQUIRES_AN_ACCEPTED_PLAN"):
        history.record_delivery_observation(replace(observation, scope=scope + " "), purpose="FORECAST")
    assert not history.delivery_observations(scope + " ", "FORECAST")


def test_newer_receipt_blocks_remaining_observations_on_old_cut(scenario):
    dates = {LINE: DAY}
    first = _publish(scenario, "old", dates)
    stale = _recorder(scenario)
    assert stale.projections(first) == dates
    new = _publish(scenario, "new", dates)
    fresh = _recorder(scenario)
    assert fresh.record_accepted_plan(new, dates).status == "RECORDED"
    with pytest.raises(SqlError, match="DELIVERY_PLAN_SUPERSEDED"):
        stale.history.record_delivery_observation(_row(stale.scope, first), purpose="FORECAST")
    with pytest.raises(SqlError, match="DELIVERY_PLAN_SUPERSEDED"):
        stale.history.record_delivery_receipt(stale.scope, first, 0, (), NOW, purpose="FORECAST")
    assert stale.receipt(first) is None
