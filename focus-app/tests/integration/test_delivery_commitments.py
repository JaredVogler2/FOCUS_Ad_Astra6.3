"""Stage 16 delivery persistence on the real publication protocol.

As in stage 04, all validation receipts and test signatures here are synthetic.
FOCUS_CONTRACT_SQL=1 repeats the cases on the disposable SQL Server 2022 store.
"""

import os
from base64 import b64encode
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import pytest

from focus.clock import FixedClock
from focus.codec import canonical_bytes
from focus.contracts.planning import PublishedPlan
from focus.data.history_store import DeliveryObservation, History
from focus.data.plan_store import projection_sha
from focus.data.sql import SqlError, decode_payload, encode_payload
from focus.data.sql_store import SqlStore
from focus.engine.delivery import DeliveryCommitments
from focus.engine.hysteresis import DeliveryState
from focus.ids import digest_id
from focus.policy import load_policy
from tests.sql import test_plan_store
from tests.sql.test_plan_store import MODEL, NOW, _candidate, _receipt

# Bind two independent instances of the stage 04 accepted-artifact fixture.
scenario = second_scope = test_plan_store.scenario

ROOT = Path(__file__).resolve().parents[2]
DAY = date(2026, 12, 10)
NEXT = DAY + timedelta(days=3)
LINE = 1301


def _publish(scenario, key, projections, *, purpose="FORECAST", finalize=True):
    """Use a finish on the following UTC date to distinguish local and UTC projections."""
    plans, scope, _, _ = scenario
    _, fields, _ = _candidate(scenario, purpose)
    fields.update(AircraftTotal=len(projections), CostUnknownAircraft=len(projections))
    rows = []
    for line, projected in sorted(projections.items()):
        row = dict(MODEL["PlanAircraftOutcome"][0], LineNumber=line)
        if projected is not None:
            end = datetime.combine(projected + timedelta(days=1), time(1), UTC)
            row.update(FinishState="CONDITIONAL", FinishUtc=end, CriticalityState="NO_RATE_OR_DUE_DATE")
        rows.append(row)
    model = {"PlanAircraftOutcome": rows}
    payload = encode_payload({"fields": fields, "key": key, "model": model})
    candidate = plans.put_candidate(scope, payload, fields)
    for kind in ("FINAL", "DETACHED"):
        plans.record_validation(scope, _receipt(candidate, fields, payload, kind), NOW)
    stage = plans.stage(
        scope, candidate, purpose, load_policy(ROOT, "rebuild-v1").semantic_sha, key, payload.raw, NOW
    )
    assert plans.read_stage(scope, stage) == payload.raw
    readback = _receipt(candidate, fields, payload, "READBACK", stage)
    plans.record_validation(scope, readback, NOW)
    key_id = "TEST-delivery"
    identity = digest_id("PLN", (stage, payload.content_sha, key_id))
    plan = PublishedPlan(
        identity,
        stage,
        candidate,
        readback.id,
        scope,
        purpose,
        payload.content_sha,
        key_id,
        b64encode(b"synthetic").decode(),
        projection_sha(identity, model),
        "fixture",
        NOW,
    )
    plans.accept(plan)
    plans.write_read_model(scope, identity, model, key_id, b"synthetic", NOW)
    if finalize:
        prior = plans.head(scope, purpose)
        plans.finalize(scope, identity, 0 if prior is None else prior.version, NOW)
    return identity


def _recorder(scenario):
    plans, scope, _, _ = scenario
    return DeliveryCommitments(
        History(plans.store), scope, load_policy(ROOT, "rebuild-v1"), clock=FixedClock(NOW)
    )


@pytest.fixture
def recorder(scenario):
    return _recorder(scenario)


def _record(scenario, recorder, key, projected, **kwargs):
    projections = {LINE: projected}
    return recorder.record_accepted_plan(_publish(scenario, key, projections), projections, **kwargs)


def test_a50_replay_and_reject_do_not_count(scenario, recorder):
    first = _record(scenario, recorder, "first", DAY)
    pending = _record(scenario, recorder, "second", NEXT)
    assert pending.decisions == ((LINE, "PENDING", 1),)
    before = recorder.state(LINE)
    assert before.confirmations == 1
    fresh = _recorder(scenario)
    assert fresh.receipt(pending.plan_id) == pending
    for prior in (first, pending):
        assert fresh.record_accepted_plan(prior.plan_id, {}) == replace(prior, status="REPLAY")
        assert fresh.record_accepted_plan(prior.plan_id, {}, rejected=True).status == "REJECTED"
    assert fresh.record_accepted_plan("rejected", {LINE: NEXT}, rejected=True).aircraft_observed == 0
    assert fresh.state(LINE) == before
    assert fresh.history.delivery_state(fresh.scope, LINE)[0] == 2
    confirmed = _record(scenario, fresh, "third", NEXT)
    assert confirmed.decisions == ((LINE, "CONFIRMED", 2),)
    assert (fresh.state(LINE).original_date, fresh.state(LINE).current_date) == (DAY, NEXT)


def test_authority_requires_finalization_purpose_bound_policy_and_complete_local_dates(
    scenario, recorder
):
    scope = recorder.scope
    dates = {LINE: DAY, LINE + 1: None}
    executable = _publish(scenario, "executable", dates, purpose="EXECUTABLE")
    unfinalized = _publish(scenario, "pending", dates, finalize=False)
    for plan in (digest_id("PLN", "not-accepted"), executable, unfinalized):
        with pytest.raises(SqlError, match="DELIVERY_REQUIRES_FINALIZED_PLAN"):
            recorder.record_accepted_plan(plan, dates)
        assert recorder.receipt(plan) is None
    plan = _publish(scenario, "forecast", dates)
    assert recorder.projections(plan) == dates
    with pytest.raises(SqlError, match="DELIVERY_POLICY_MISMATCH"):
        recorder.history.delivery_outcomes(scope, "FORECAST", plan, "0" * 64)
    for wrong in ({LINE: DAY}, {LINE: NEXT, LINE + 1: None}, {LINE: DAY, LINE + 1: DAY}):
        with pytest.raises(SqlError, match="DELIVERY_PROJECTIONS_MISMATCH"):
            recorder.record_accepted_plan(plan, wrong)
    with pytest.raises(ValueError, match="INVALID_DELIVERY_ALERT"):
        recorder.record_accepted_plan(plan, dates, safety_alerts={LINE + 1: "x" * 401})
    assert not recorder.events()
    assert recorder.history.delivery_state(scope, LINE) is None
    assert not recorder.history.delivery_observations(scope, "FORECAST")
    receipt = recorder.record_accepted_plan(plan, dates)
    assert receipt.decisions == ((LINE, "ESTABLISHED", 0), (LINE + 1, "UNKNOWN", 0))


def test_legacy_observations_cannot_authorize_replay_or_state(scenario, recorder):
    # The generic stage 04 procedures require PublishedPlan but do not assert
    # finalization or purpose. Simulate such historical writes to both stores.
    history, scope = recorder.history, recorder.scope
    for purpose, finalize, line in (("FORECAST", False, LINE), ("EXECUTABLE", True, LINE + 1)):
        plan = _publish(scenario, purpose, {line: DAY}, purpose=purpose, finalize=finalize)
        state = DeliveryState(line, DAY, DAY, DAY, last_plan_id=plan)
        row = DeliveryObservation(
            scope, line, plan, 0, "ESTABLISHED", DAY, None, DAY, DAY, None, 0, state, NOW
        )
        assert not history.record_delivery_observation(row)
        history.record_delivery_receipt(scope, plan, 1, ((line, "ESTABLISHED", 0),), NOW)
        assert history.delivery_receipt(scope, plan)
        assert history.delivery_state(scope, line)[0] == 1
        assert recorder.receipt(plan) is None
        assert recorder.state(line) == DeliveryState(line)
        assert not recorder.events()
        with pytest.raises(SqlError, match="DELIVERY_REQUIRES_FINALIZED_PLAN"):
            recorder.record_accepted_plan(plan, {line: DAY})
    assert not history.delivery_states(scope, "FORECAST")
    assert not history.delivery_observations(scope, "FORECAST")


def test_historical_finalization_recovery_never_regresses_later_delivery(scenario, recorder):
    first = _publish(scenario, "first", {LINE: DAY})
    missed = _publish(scenario, "missed", {LINE: NEXT})
    last = _publish(scenario, "latest", {LINE: NEXT})
    # All three are finalized at the same instant. Only history version orders them.
    assert recorder.record_accepted_plan(first, {LINE: DAY}).status == "RECORDED"
    assert recorder.record_accepted_plan(last, {LINE: NEXT}).decisions == ((LINE, "PENDING", 1),)
    with pytest.raises(SqlError, match="DELIVERY_PLAN_SUPERSEDED"):
        recorder.record_accepted_plan(missed, {LINE: NEXT})
    assert recorder.receipt(missed) is None
    assert recorder.record_accepted_plan(first, {}).status == "REPLAY"
    assert recorder.state(LINE).confirmations == 1


def test_a50_cohort_exit_and_reentry_keep_history(scenario, recorder):
    first = _record(scenario, recorder, "first", DAY)
    other = {LINE + 1: NEXT}
    outside = _publish(scenario, "exit", other)
    receipt = recorder.record_accepted_plan(outside, other)
    assert receipt.decisions == ((LINE, "COHORT_EXIT", 1), (LINE + 1, "ESTABLISHED", 0))
    assert recorder.state(LINE).in_cohort is False
    unchanged = _publish(scenario, "absent", other)
    assert recorder.record_accepted_plan(unchanged, other).decisions == ((LINE + 1, "HOLD", 1),)
    _record(scenario, recorder, "back", None)
    current = recorder.state(LINE)
    assert current.in_cohort and current.original_date == current.current_date == DAY
    assert current.risk.startswith("PROJECTION_UNKNOWN")
    assert current.counted[0] == (first.plan_id, "ESTABLISHED")
    assert [event.kind for event in recorder.events(LINE)] == [
        "COMMITMENT_ESTABLISHED",
        "COMMITMENT_COHORT_EXIT",
        "COMMITMENT_COHORT_REENTRY",
    ]


def test_unknown_before_first_date_keeps_immediate_safety_and_risk(scenario, recorder):
    alerts = {LINE: "quality review"}
    for index in (1, 2):
        receipt = _record(scenario, recorder, str(index), None, safety_alerts=alerts)
        assert receipt.decisions == ((LINE, "UNKNOWN", 0),)
        assert recorder.history.delivery_state(recorder.scope, LINE) is None
        state = recorder.state(LINE)
        assert state.alert == alerts[LINE] and state.risk.startswith("PROJECTION_UNKNOWN")
        assert state.current_date is state.original_date is None
        assert len(state.counted) == index
    _record(scenario, recorder, "established", DAY, safety_alerts=alerts)
    assert [e.kind for e in recorder.events()] == ["COMMITMENT_SAFETY_ALERT", "COMMITMENT_ESTABLISHED"]
    assert recorder.state(LINE).original_date == DAY


def test_a50_crash_after_event_before_ack_recovers_once(scenario, recorder, monkeypatch):
    dates = {LINE: DAY, LINE + 1: NEXT}
    plan = _publish(scenario, "crash", dates)
    write = recorder.history.record_delivery_observation

    def interrupt(row, **kwargs):
        assert not write(row, **kwargs)
        raise RuntimeError("crash after first commit")

    monkeypatch.setattr(recorder.history, "record_delivery_observation", interrupt)
    with pytest.raises(RuntimeError, match="crash after first commit"):
        recorder.record_accepted_plan(plan, dates)
    fresh = _recorder(scenario)
    assert fresh.receipt(plan) is None
    assert fresh.history.delivery_state(fresh.scope, LINE + 1) is None
    assert len(fresh.events()) == 1
    restored = fresh.record_accepted_plan(plan, dates)
    assert restored.decisions == ((LINE, "ESTABLISHED", 0), (LINE + 1, "ESTABLISHED", 0))
    assert fresh.receipt(plan) == restored
    assert _recorder(scenario).record_accepted_plan(plan, dates) == replace(restored, status="REPLAY")
    assert len(fresh.events()) == 2
    assert fresh.history.delivery_state(fresh.scope, LINE)[0] == 1


def test_events_dedupe_by_version_derived_id(scenario, recorder, monkeypatch):
    _record(scenario, recorder, "established", DAY)
    plan = _publish(scenario, "urgent", {LINE: DAY + timedelta(days=7)})

    def interrupt(*args, **kwargs):
        raise RuntimeError("receipt unavailable")

    monkeypatch.setattr(recorder.history, "record_delivery_receipt", interrupt)
    with pytest.raises(RuntimeError, match="receipt unavailable"):
        recorder.record_accepted_plan(plan, recorder.projections(plan), safety_alerts={LINE: "review"})
    fresh = _recorder(scenario)
    assert fresh.receipt(plan) is None
    assert fresh.record_accepted_plan(plan, fresh.projections(plan)).decisions == (
        (LINE, "BAD_NEWS", 1),
    )
    assert fresh.state(LINE).original_date == DAY
    events = fresh.events()
    assert len(events) == 3
    assert [e.kind for e in events[1:]] == ["COMMITMENT_SAFETY_ALERT", "COMMITMENT_BAD_NEWS"]
    for event in events[1:]:
        assert event.dedupe_key == f"commitment:{LINE}:{plan}:{event.kind}:1"
        assert event.id == digest_id("EVT", (fresh.scope, event.dedupe_key))


def test_version_conflict_rereads_and_rederives(scenario, recorder, monkeypatch):
    _record(scenario, recorder, "established", DAY)
    pending = _publish(scenario, "pending", {LINE: NEXT})
    final = _publish(scenario, "final", {LINE: NEXT})
    write = recorder.history.record_delivery_observation
    calls = []

    def race(row, **kwargs):
        calls.append((row.decision, row.expected_version))
        if len(calls) == 1:
            _recorder(scenario).record_accepted_plan(pending, {LINE: NEXT})
        return write(row, **kwargs)

    monkeypatch.setattr(recorder.history, "record_delivery_observation", race)
    assert recorder.record_accepted_plan(final, {LINE: NEXT}).decisions == ((LINE, "CONFIRMED", 2),)
    assert calls == [("PENDING", 1), ("CONFIRMED", 2)]
    assert recorder.state(LINE).current_date == NEXT


def test_version_conflict_stops_after_three_attempts(scenario, recorder, monkeypatch):
    first = _publish(scenario, "always-contended", {LINE: DAY})
    calls = []

    def contended(row, **kwargs):
        calls.append(row)
        raise SqlError("COMMITMENT_VERSION_MOVED", 51420)

    monkeypatch.setattr(recorder.history, "record_delivery_observation", contended)
    with pytest.raises(SqlError, match="51420"):
        recorder.record_accepted_plan(first, {LINE: DAY})
    assert len(calls) == 3
    assert recorder.receipt(first) is None and not recorder.events()


def test_scopes_are_isolated(scenario, second_scope, recorder):
    other = _recorder(second_scope)
    first = _record(scenario, recorder, "same-key", DAY)
    second = _record(second_scope, other, "same-key", NEXT)
    assert first.plan_id != second.plan_id
    assert recorder.receipt(second.plan_id) is other.receipt(first.plan_id) is None
    with pytest.raises(SqlError, match="DELIVERY_REQUIRES_FINALIZED_PLAN"):
        recorder.record_accepted_plan(second.plan_id, {LINE: NEXT})
    assert recorder.state(LINE).current_date == DAY
    assert other.state(LINE).current_date == NEXT
    assert len(recorder.events()) == len(other.events()) == 1
    assert recorder.events()[0].id != other.events()[0].id


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.getenv("FOCUS_CONTRACT_SQL") != "1", reason="requires disposable SQL Server 2022"
)
def test_sql_procedure_replay_is_noop(scenario, recorder, monkeypatch, capsys):
    store = recorder.history.store
    if not isinstance(store, SqlStore):
        pytest.skip("procedure output is SQL-only")
    plan = _publish(scenario, "sql-replay", {LINE: DAY})
    write = recorder.history.record_delivery_observation
    results = []

    def replay_unsealed(row, **kwargs):
        results.append(write(row, **kwargs))
        results.append(write(row, **kwargs))
        return results[0]

    monkeypatch.setattr(recorder.history, "record_delivery_observation", replay_unsealed)
    receipt = recorder.record_accepted_plan(plan, {LINE: DAY}, safety_alerts={LINE: "synthetic alert"})
    assert results == [False, True]
    assert receipt.aircraft_observed == 1 and recorder.receipt(plan) == receipt
    events = recorder.events()
    assert len(events) == 2
    with store.transaction() as cur:
        cur.execute(
            f"SELECT EventId,DedupeKey,ContentSha,Payload FROM {store.resolve('focus.Event')} "
            "WHERE ScopeKey=%s AND LineNumber=%s",
            (recorder.scope, LINE),
        )
        rows = {r[0]: r[1:] for r in cur}
        assert len(rows) == 2
        for event in events:
            key, digest, raw = rows[event.id]
            assert key == event.dedupe_key
            assert canonical_bytes(decode_payload(raw, digest)["event"]["detail"]) == canonical_bytes(
                event
            )
        cur.execute(
            f"SELECT Decision,FromVersion FROM {store.resolve('focus.DeliveryCommitmentObservation')} "
            "WHERE ScopeKey=%s AND AcceptedPlanId=%s",
            (recorder.scope, plan),
        )
        assert list(cur) == [("ESTABLISHED", 0)]
        cur.execute(
            f"SELECT OriginalDate,CurrentDate,Version FROM {store.resolve('focus.DeliveryCommitment')} "
            "WHERE ScopeKey=%s AND LineNumber=%s",
            (recorder.scope, LINE),
        )
        assert list(cur) == [(DAY, DAY, 1)]
    with capsys.disabled():
        print(
            "S16SQL",
            canonical_bytes(
                {
                    "receipt": receipt,
                    "replayed_output": results,
                    "event_ids": tuple(event.id for event in events),
                    "state_version": 1,
                }
            ).decode(),
        )
