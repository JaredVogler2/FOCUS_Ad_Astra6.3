"""Apply delivery hysteresis to finalized forecasts and recover interrupted writes."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal
from zoneinfo import ZoneInfo

from focus.calendar import site_timezone
from focus.clock import Clock, SystemClock
from focus.codec import Record, canonical_bytes, decode_canonical
from focus.data.history_store import CommitmentRepository, DeliveryObservation
from focus.data.history_store import DeliveryEvent as StoredEvent
from focus.data.sql import SqlError
from focus.engine.hysteresis import (
    Decision,
    DeliveryEvent,
    DeliveryState,
    HysteresisPolicy,
    cohort_observation,
)
from focus.ids import digest_id
from focus.policy import Policy, PolicyError


@dataclass(frozen=True, slots=True)
class DeliveryReceipt(Record):
    plan_id: str
    status: Literal["RECORDED", "REJECTED", "REPLAY"]
    aircraft_observed: int
    # Source versions are the same ones used in the events' dedupe keys.
    decisions: tuple[tuple[int, Decision, int], ...]


def _state(line: int, row: tuple[int, object] | None) -> tuple[int, DeliveryState]:
    if row is None:
        return 0, DeliveryState(line)
    version, payload = row
    state = decode_canonical(canonical_bytes(payload), DeliveryState)
    if state.line != line or (version == 0) != (state.current_date is None):
        raise SqlError("INVALID_DELIVERY_STATE")
    return version, state


class DeliveryCommitments:
    """Signer-side recording. UI reads never call the write path."""

    def __init__(
        self, history: CommitmentRepository, scope: str, policy: Policy, *, clock: Clock | None = None
    ):
        self.history = history
        self.scope = scope
        self.clock = clock or SystemClock()
        self.hp = HysteresisPolicy.from_policy(policy)
        self.zone = ZoneInfo(site_timezone(policy))
        self.policy_sha = policy.semantic_sha
        self.purpose = policy.str("forecast.delivery_commitment_purpose")
        if self.purpose not in ("EXECUTABLE", "FORECAST"):
            raise PolicyError("POLICY_VALUE_FORBIDDEN", "forecast.delivery_commitment_purpose")

    def receipt(self, plan_id: str) -> DeliveryReceipt | None:
        data = self.history.delivery_receipt(self.scope, plan_id, purpose=self.purpose)
        if data is None:
            return None
        receipt = DeliveryReceipt(data["plan_id"], "RECORDED", data["count"], data["detail"])
        if (
            data["scope"] != self.scope
            or receipt.plan_id != plan_id
            or len(receipt.decisions) != receipt.aircraft_observed
            or len({line for line, _, _ in receipt.decisions}) != receipt.aircraft_observed
        ):
            raise SqlError("INVALID_DELIVERY_RECEIPT")
        return receipt

    def state(self, line: int) -> DeliveryState:
        return self._read(line)[1]

    def _read(self, line: int) -> tuple[int, DeliveryState]:
        rows = self.history.delivery_states(self.scope, self.purpose, line=line)
        return _state(line, rows.get(line))

    def events(self, line: int | None = None) -> list[DeliveryEvent]:
        # The signer can read its own observation payloads. It needs no
        # general SELECT grant on the event log, which also has personal data.
        result = []
        for row in self.history.delivery_observations(self.scope, self.purpose, line=line):
            for stored in row.events:
                event = decode_canonical(canonical_bytes(stored.detail), DeliveryEvent)
                if (
                    row.scope != self.scope
                    or event.line != row.line
                    or event.plan_id != row.plan_id
                    or event.kind != stored.kind
                    or event.version != row.expected_version
                    or event.id != digest_id("EVT", (self.scope, event.dedupe_key))
                ):
                    raise SqlError("INVALID_DELIVERY_EVENT")
                result.append(event)
        return result

    def projections(self, plan_id: str) -> dict[int, date | None]:
        finishes = self.history.delivery_outcomes(self.scope, self.purpose, plan_id, self.policy_sha)
        return {
            line: end.astimezone(self.zone).date() if end is not None else None
            for line, end in finishes.items()
        }

    def record_accepted_plan(
        self,
        plan_id: str,
        projections: Mapping[int, date | None],
        *,
        rejected: bool = False,
        safety_alerts: Mapping[int, str] | None = None,
    ) -> DeliveryReceipt:
        if rejected:
            return DeliveryReceipt(plan_id, "REJECTED", 0, ())
        if previous := self.receipt(plan_id):
            return replace(previous, status="REPLAY")

        # Never infer a cohort exit from an omitted entry or an unfinalized plan.
        # Unknown finishes stay explicitly present with value None.
        authoritative = self.projections(plan_id)
        if any(type(n) is not int for n in projections) or authoritative != projections:
            raise SqlError("DELIVERY_PROJECTIONS_MISMATCH")
        alerts = dict(safety_alerts or {})
        for line, alert in alerts.items():
            if (
                type(line) is not int
                or line not in authoritative
                or type(alert) is not str
                or not alert.strip()
                or "\0" in alert
                or len(alert.encode("utf-16le")) > 800
            ):
                raise ValueError("INVALID_DELIVERY_ALERT")

        states = self.history.delivery_states(self.scope, self.purpose)
        # A crash can leave observations without a receipt. The durable replay
        # key also covers UNKNOWN without a committed date and completed exits.
        already = self.history.delivery_observations(self.scope, self.purpose, plan_id=plan_id)
        recorded = {o.line: (o.line, o.decision, o.expected_version) for o in already}
        for line in sorted((authoritative.keys() | states.keys()) - recorded.keys()):
            observation = self._record_line(
                line, plan_id, authoritative, alerts.get(line), _state(line, states.get(line))
            )
            if observation is not None:
                recorded[line] = (line, observation.decision, observation.expected_version)

        decisions = tuple(recorded[line] for line in sorted(recorded))
        receipt = DeliveryReceipt(plan_id, "RECORDED", len(decisions), decisions)
        self.history.record_delivery_receipt(
            self.scope,
            plan_id,
            receipt.aircraft_observed,
            decisions,
            self.clock.now(),
            purpose=self.purpose,
        )
        return receipt

    def _record_line(
        self,
        line: int,
        plan_id: str,
        projections: Mapping[int, date | None],
        alert: str | None,
        current: tuple[int, DeliveryState],
    ) -> DeliveryObservation | None:
        for attempt in range(3):
            version, state = current
            obs = cohort_observation(
                state, plan_id, projections, self.hp, alert, version, scope=self.scope
            )
            if obs is None:
                return None
            if obs.decision == "REPLAY":
                return self._existing(line, plan_id)
            after = obs.state
            delta = None
            if after.raw_projection is not None and state.current_date is not None:
                delta = (after.raw_projection - state.current_date).days
            row = DeliveryObservation(
                self.scope,
                line,
                plan_id,
                version,
                obs.decision,
                after.raw_projection,
                delta,
                after.current_date,
                after.original_date,
                after.pending_target,
                after.confirmations,
                after,
                self.clock.now(),
                after.risk,
                after.alert,
                tuple(StoredEvent(event.kind, event) for event in obs.events),
            )
            try:
                replayed = self.history.record_delivery_observation(row, purpose=self.purpose)
                return self._existing(line, plan_id) if replayed else row
            except SqlError as exc:
                if exc.number == 51420 and attempt < 2:
                    current = self._read(line)
                    continue
                # A competing worker may have committed this same observation
                # at a different instant. Reconcile by its immutable replay key.
                if exc.number == 51407 or exc.code == "DELIVERY_RECEIPT_SEALED":
                    return self._existing(line, plan_id)
                raise
        raise AssertionError("unreachable")

    def _existing(self, line: int, plan_id: str) -> DeliveryObservation:
        rows = self.history.delivery_observations(self.scope, self.purpose, plan_id=plan_id, line=line)
        if len(rows) != 1:
            raise SqlError("DELIVERY_OBSERVATION_MISSING")
        return rows[0]
