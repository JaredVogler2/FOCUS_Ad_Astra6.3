"""Pure delivery-date decisions for distinct accepted forecasts (C28 and C29)."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from focus.codec import Record
from focus.ids import digest_id
from focus.policy import Policy, PolicyError

# The repository checks the permanent observation key, including plans older
# than this bounded window in the versioned state payload.
_RECENT_PLANS = 64

type Decision = Literal[
    "ESTABLISHED", "HOLD", "PENDING", "CONFIRMED", "BAD_NEWS", "UNKNOWN", "COHORT_EXIT"
]
type EventKind = Literal[
    "COMMITMENT_ESTABLISHED",
    "COMMITMENT_CHANGED",
    "COMMITMENT_BAD_NEWS",
    "COMMITMENT_SAFETY_ALERT",
    "COMMITMENT_COHORT_EXIT",
    "COMMITMENT_COHORT_REENTRY",
]


@dataclass(frozen=True, slots=True)
class HysteresisPolicy(Record):
    hold_days: int
    bad_news_days: int
    confirmations: int
    tolerance_days: int

    def __post_init__(self):
        Record.__post_init__(self)
        if self.hold_days < 1:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "forecast.hysteresis_days")
        if self.bad_news_days < self.hold_days:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "forecast.bad_news_days")
        if self.confirmations < 1:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "forecast.confirmation_runs")
        if self.tolerance_days < 0:
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "forecast.tolerance_days")

    @classmethod
    def from_policy(cls, policy: Policy) -> "HysteresisPolicy":
        return cls(
            policy.int("forecast.hysteresis_days"),
            policy.int("forecast.bad_news_days"),
            policy.int("forecast.confirmation_runs"),
            policy.int("forecast.tolerance_days"),
        )


@dataclass(frozen=True, slots=True)
class DeliveryState(Record):
    line: int
    original_date: date | None = None
    current_date: date | None = None
    raw_projection: date | None = None
    pending_target: date | None = None
    confirmations: int = 0
    counted: tuple[tuple[str, Decision], ...] = ()
    last_plan_id: str | None = None
    in_cohort: bool = True
    alert: str | None = None
    risk: str | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        if self.confirmations < 0 or (self.pending_target is None) != (self.confirmations == 0):
            raise ValueError("INVALID_DELIVERY_STATE")
        if len({plan for plan, _ in self.counted}) != len(self.counted):
            raise ValueError("DUPLICATE_DELIVERY_PLAN")


def _key(line: int, plan_id: str, kind: EventKind, version: int) -> str:
    return f"commitment:{line}:{plan_id}:{kind}:{version}"


@dataclass(frozen=True, slots=True)
class DeliveryEvent(Record):
    id: str
    line: int
    plan_id: str
    kind: EventKind
    from_date: date | None
    to_date: date | None
    version: int
    detail: str

    @property
    def dedupe_key(self) -> str:
        return _key(self.line, self.plan_id, self.kind, self.version)


@dataclass(frozen=True, slots=True)
class Observation(Record):
    state: DeliveryState
    decision: Decision | Literal["REPLAY"]
    detail: str
    events: tuple[DeliveryEvent, ...]


def _event(state, plan_id, kind, to_date, detail, scope, version):
    key = _key(state.line, plan_id, kind, version)
    return DeliveryEvent(
        digest_id("EVT", (scope, key)),
        state.line,
        plan_id,
        kind,
        state.current_date,
        to_date,
        version,
        detail,
    )


def _replay(state, plan_id):
    if any(previous == plan_id for previous, _ in state.counted):
        return Observation(state, "REPLAY", "accepted plan already counted", ())
    return None


def _validate_source(plan_id, version):
    if type(version) is not int or not 0 <= version < 2**63 - 1:
        raise ValueError("INVALID_DELIVERY_VERSION")
    if type(plan_id) is not str or not plan_id.strip():
        raise ValueError("INVALID_DELIVERY_PLAN")


def _record(state, plan_id, decision, detail, events, **changes):
    counted = (*state.counted, (plan_id, decision))[-_RECENT_PLANS:]
    next_state = replace(state, last_plan_id=plan_id, counted=counted, **changes)
    return Observation(next_state, decision, detail, tuple(events))


def observe(
    state: DeliveryState,
    plan_id: str,
    projected: date | None,
    hp: HysteresisPolicy,
    safety_alert: str | None = None,
    version: int = 0,
    *,
    scope: str = "",
) -> Observation:
    """Observe one aircraft's local finish date at the source state version."""
    if replay := _replay(state, plan_id):
        return replay
    _validate_source(plan_id, version)
    current = state.current_date
    events = []
    if safety_alert and safety_alert != state.alert:
        events.append(
            _event(state, plan_id, "COMMITMENT_SAFETY_ALERT", current, safety_alert, scope, version)
        )

    def done(decision, detail, **changes):
        return _record(
            state,
            plan_id,
            decision,
            detail,
            events,
            raw_projection=projected,
            alert=safety_alert,
            **changes,
        )

    def commit(decision, kind, detail, **changes):
        events.append(_event(state, plan_id, kind, projected, detail, scope, version))
        return done(
            decision,
            detail,
            current_date=projected,
            pending_target=None,
            confirmations=0,
            risk=None,
            **changes,
        )

    if projected is None:
        risk = "PROJECTION_UNKNOWN: no projected delivery date in the accepted plan"
        return done("UNKNOWN", risk, risk=risk)
    if type(projected) is not date:
        raise ValueError("INVALID_DELIVERY_PROJECTION")
    if current is None:
        return commit(
            "ESTABLISHED",
            "COMMITMENT_ESTABLISHED",
            "first projected delivery date",
            original_date=state.original_date or projected,
            in_cohort=True,
        )
    delta = (projected - current).days
    if abs(delta) < hp.hold_days:
        risk = f"raw projection {delta:+d} days (held)" if delta else None
        return done(
            "HOLD", risk or "projection unchanged", pending_target=None, confirmations=0, risk=risk
        )
    if delta >= hp.bad_news_days:
        return commit("BAD_NEWS", "COMMITMENT_BAD_NEWS", f"delivery delayed by {delta} days")

    pending = state.pending_target
    agrees = pending is not None and abs((projected - pending).days) <= hp.tolerance_days
    confirmations = state.confirmations + 1 if agrees else 1
    if confirmations >= hp.confirmations:
        return commit("CONFIRMED", "COMMITMENT_CHANGED", f"{confirmations} accepted projections agree")
    risk = f"pending {delta:+d} days, {confirmations}/{hp.confirmations} confirmations"
    return done("PENDING", risk, pending_target=projected, confirmations=confirmations, risk=risk)


def cohort_observation(
    state: DeliveryState,
    plan_id: str,
    projections: Mapping[int, date | None],
    hp: HysteresisPolicy,
    safety_alert: str | None = None,
    version: int = 0,
    *,
    scope: str = "",
) -> Observation | None:
    """A missing aircraft leaves once. An explicit unknown finish stays in the cohort."""
    current = state.current_date
    if state.line not in projections:
        if replay := _replay(state, plan_id):
            return replay
        if not state.in_cohort or current is None:
            return None
        _validate_source(plan_id, version)
        detail = "aircraft left the accepted forecast"
        event = _event(state, plan_id, "COMMITMENT_COHORT_EXIT", current, detail, scope, version)
        return _record(
            state,
            plan_id,
            "COHORT_EXIT",
            detail,
            (event,),
            raw_projection=None,
            alert=None,
            risk=None,
            in_cohort=False,
        )

    obs = observe(state, plan_id, projections[state.line], hp, safety_alert, version, scope=scope)
    if obs.decision == "REPLAY" or state.in_cohort or current is None:
        return obs
    detail = "aircraft returned to the accepted forecast"
    event = _event(state, plan_id, "COMMITMENT_COHORT_REENTRY", current, detail, scope, version)
    return replace(obs, state=replace(obs.state, in_cohort=True), events=(event, *obs.events))
