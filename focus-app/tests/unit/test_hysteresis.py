"""C28/C29. Calendar-date decisions and events, before any storage or retry."""

from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta
from hashlib import sha256

import pytest

from focus.codec import canonical_bytes, decode_canonical
from focus.config import load_settings
from focus.engine.hysteresis import (
    DeliveryState,
    HysteresisPolicy,
    Observation,
    cohort_observation,
    observe,
)
from focus.policy import PolicyError, load_policy_set

LINE = 1301
BASE = date(2026, 12, 10)
SEEDED = DeliveryState(LINE, BASE, BASE)


@pytest.fixture(scope="module")
def hp():
    policy = load_policy_set(load_settings({})).planning
    loaded = HysteresisPolicy.from_policy(policy)
    assert loaded == HysteresisPolicy(2, 7, 2, 1)
    return loaded


def _day(number):
    return date(2026, 12, number)


def test_a49_hysteresis_sequence(hp):
    state = SEEDED
    for plan, projected, decision, committed, pending, event in (
        ("P1", 11, "HOLD", 10, None, None),
        ("P2", 12, "PENDING", 10, 12, None),
        ("P3", 13, "CONFIRMED", 13, None, "COMMITMENT_CHANGED"),
        ("P4", 19, "PENDING", 13, 19, None),
        ("P5", 20, "BAD_NEWS", 20, None, "COMMITMENT_BAD_NEWS"),
        ("P6", 19, "HOLD", 20, None, None),
        ("P7", 17, "PENDING", 20, 17, None),
        ("P7", 17, "REPLAY", 20, 17, None),
        ("P8", 17, "CONFIRMED", 17, None, "COMMITMENT_CHANGED"),
        ("P9", 17, "HOLD", 17, None, "COMMITMENT_SAFETY_ALERT"),
    ):
        alert = "unsafe previously assigned crew" if plan == "P9" else None
        obs = observe(state, plan, _day(projected), hp, alert, len(state.counted))
        assert obs.decision == decision
        assert obs.state.current_date == _day(committed)
        assert obs.state.original_date == BASE
        assert obs.state.raw_projection == _day(projected)
        assert obs.state.pending_target == (_day(pending) if pending else None)
        assert obs.state.confirmations == int(pending is not None)
        assert obs.state.last_plan_id == plan
        assert obs.state.alert == alert
        assert [e.kind for e in obs.events] == ([event] if event else [])
        if event:
            (change,) = obs.events
            assert (change.from_date, change.to_date) == (state.current_date, obs.state.current_date)
        if decision == "REPLAY":
            assert obs.state is state
        else:
            assert obs.state.counted == (*state.counted, (plan, decision))
        delta = projected - state.current_date.day
        if pending:
            assert obs.state.risk == f"pending {delta:+d} days, 1/2 confirmations"
        elif delta and decision == "HOLD":
            assert obs.state.risk == f"raw projection {delta:+d} days (held)"
        else:
            assert obs.state.risk is None
        state = obs.state
    assert len(state.counted) == 9


@pytest.mark.parametrize("days", [2, 3, 7, 30, 365])
def test_a49_improvements_also_wait(hp, days):
    improved = BASE - timedelta(days=days)
    first = observe(SEEDED, "p1", improved, hp)
    assert first.decision == "PENDING" and first.state.current_date == BASE
    assert first.state.raw_projection == first.state.pending_target == improved
    second = observe(first.state, "p2", improved, hp)
    assert second.decision == "CONFIRMED" and second.state.current_date == improved
    assert second.events[0].kind == "COMMITMENT_CHANGED"


def test_a49_safety_alert_immediate(hp):
    first = observe(SEEDED, "P1", BASE, hp, "blocked")
    assert first.decision == "HOLD" and first.state.alert == "blocked"
    assert [(e.kind, e.detail) for e in first.events] == [("COMMITMENT_SAFETY_ALERT", "blocked")]
    same = observe(first.state, "P2", _day(12), hp, "blocked")
    assert same.decision == "PENDING" and not same.events
    changed = observe(same.state, "P3", _day(18), hp, "expired")
    assert [e.kind for e in changed.events] == ["COMMITMENT_SAFETY_ALERT", "COMMITMENT_BAD_NEWS"]
    cleared = observe(changed.state, "P4", _day(18), hp)
    assert cleared.state.alert is None and not cleared.events
    raised = observe(cleared.state, "P5", None, hp, "expired")
    assert raised.events[0].kind == "COMMITMENT_SAFETY_ALERT"
    assert raised.decision == "UNKNOWN"


def test_original_date_never_changes(hp):
    state = DeliveryState(LINE)
    for plan, projected, decision, current in (
        ("P0", None, "UNKNOWN", None),
        ("P1", BASE, "ESTABLISHED", BASE),
        ("P2", _day(17), "BAD_NEWS", _day(17)),
        ("P3", _day(20), "PENDING", _day(17)),
        ("P4", _day(21), "CONFIRMED", _day(21)),
    ):
        obs = observe(state, plan, projected, hp)
        assert obs.decision == decision
        assert obs.state.current_date == current
        assert obs.state.original_date == (BASE if current else None)
        if decision == "ESTABLISHED":
            assert obs.events[0].kind == "COMMITMENT_ESTABLISHED"
            assert obs.events[0].from_date is None and obs.events[0].to_date == BASE
        state = obs.state


def test_unknown_projection_holds_and_shows_risk(hp):
    pending = observe(SEEDED, "p1", _day(14), hp).state
    unknown = observe(pending, "p2", None, hp)
    assert unknown.decision == "UNKNOWN" and not unknown.events
    assert unknown.state.risk.startswith("PROJECTION_UNKNOWN:")
    assert unknown.state.raw_projection is None and unknown.state.current_date == BASE
    assert unknown.state.confirmations == 1 and unknown.state.pending_target == _day(14)
    replay = observe(unknown.state, "p1", _day(23), hp, "stale")
    assert replay.decision == "REPLAY" and replay.state is unknown.state and not replay.events
    assert observe(unknown.state, "p3", _day(13), hp).decision == "CONFIRMED"


def test_disagreement_restarts_pending_and_hold_clears_it(hp):
    first = observe(SEEDED, "p1", _day(12), hp).state
    second = observe(first, "p2", _day(14), hp).state
    assert second.pending_target == _day(14) and second.confirmations == 1
    held = observe(second, "p3", _day(11), hp).state
    assert held.pending_target is None and held.confirmations == 0
    assert observe(held, "p4", _day(14), hp).decision == "PENDING"


def test_cohort_absence_differs_from_unknown_return(hp):
    assert cohort_observation(DeliveryState(LINE), "P0", {}, hp) is None
    pending = observe(SEEDED, "P1", _day(15), hp).state
    left = cohort_observation(pending, "P2", {}, hp)
    assert left.decision == "COHORT_EXIT" and not left.state.in_cohort
    assert left.events[0].kind == "COMMITMENT_COHORT_EXIT"
    assert left.state.pending_target == _day(15)
    assert cohort_observation(left.state, "P3", {}, hp) is None
    assert cohort_observation(left.state, "P2", {LINE: BASE}, hp).decision == "REPLAY"
    back = cohort_observation(left.state, "P4", {LINE: None}, hp, "immediate")
    assert back.decision == "UNKNOWN" and back.state.in_cohort and back.state.current_date == BASE
    assert [e.kind for e in back.events] == ["COMMITMENT_COHORT_REENTRY", "COMMITMENT_SAFETY_ALERT"]
    confirmed = cohort_observation(back.state, "P5", {LINE: _day(16)}, hp)
    assert [e.kind for e in confirmed.events] == ["COMMITMENT_CHANGED"]
    assert confirmed.state.original_date == BASE
    again = cohort_observation(left.state, "P4", {LINE: _day(17)}, hp)
    assert [e.kind for e in again.events] == ["COMMITMENT_COHORT_REENTRY", "COMMITMENT_BAD_NEWS"]


def test_change_identity_includes_scope_kind_and_source_version(hp):
    def decision(scope, version):
        return observe(SEEDED, "P1", _day(17), hp, "urgent", version, scope=scope)

    obs = decision("SITE=A", 4)
    assert decode_canonical(canonical_bytes(obs), Observation) == obs == decision("SITE=A", 4)
    alert, change = obs.events
    assert change.dedupe_key == "commitment:1301:P1:COMMITMENT_BAD_NEWS:4"
    wire = b'["SITE=A","commitment:1301:P1:COMMITMENT_BAD_NEWS:4"]'
    assert change.id == "EVT-" + sha256(wire).hexdigest()
    assert (
        len(
            {
                change.id,
                alert.id,
                decision("SITE=B", 4).events[1].id,
                decision("SITE=A", 5).events[1].id,
            }
        )
        == 4
    )
    with pytest.raises(FrozenInstanceError):
        obs.state.current_date = BASE


def test_custom_policy_changes_confirmation_count_and_tolerance():
    hp = HysteresisPolicy(1, 4, 3, 0)
    state = SEEDED
    for plan, target, confirmations in [("1", 11, 1), ("2", 12, 1), ("3", 12, 2), ("4", 12, 0)]:
        state = observe(state, plan, _day(target), hp).state
        assert state.confirmations == confirmations
    assert state.current_date == _day(12)
    assert observe(state, "5", _day(16), hp).decision == "BAD_NEWS"


def test_recent_decisions_are_bounded_and_replay_idempotent(hp):
    state = SEEDED
    for i in range(100):
        state = observe(state, str(i), BASE, hp).state
    assert len(state.counted) == 64 and state.counted[0] == ("36", "HOLD")
    assert observe(state, "36", _day(17), hp).state is state


@pytest.mark.parametrize(
    "field,value",
    [("hold_days", 0), ("bad_news_days", 1), ("confirmations", 0), ("tolerance_days", -1)],
)
def test_inconsistent_thresholds_are_forbidden(hp, field, value):
    with pytest.raises(PolicyError, match="POLICY_VALUE_FORBIDDEN"):
        replace(hp, **{field: value})


def test_invalid_state_and_clock_inputs_are_not_observations(hp):
    with pytest.raises(ValueError, match="INVALID_DELIVERY_STATE"):
        replace(SEEDED, confirmations=1)
    with pytest.raises(ValueError, match="DUPLICATE_DELIVERY_PLAN"):
        replace(SEEDED, counted=(("A", "HOLD"), ("A", "HOLD")))
    with pytest.raises(ValueError, match="INVALID_DELIVERY_PROJECTION"):
        observe(SEEDED, "p1", datetime(2026, 12, 11), hp)
    with pytest.raises(ValueError, match="INVALID_DELIVERY_VERSION"):
        cohort_observation(SEEDED, "p1", {}, hp, version=-1)
    with pytest.raises(ValueError, match="INVALID_DELIVERY_PLAN"):
        observe(SEEDED, "", BASE, hp)
