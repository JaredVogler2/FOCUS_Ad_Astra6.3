"""Read-only proof of forecast observations for a synthetic initial cut and its successor."""

from focus.codec import canonical_bytes, content_sha256
from focus.data.history_store import History
from focus.engine.delivery import DeliveryCommitments
from focus.engine.hysteresis import DeliveryState, cohort_observation


def _require(ok):
    if not ok:
        raise ValueError("DELIVERY_HISTORY_MISMATCH")


def _leg(recorder, plan_id, states):
    """Replay the policy from outcomes and previous state, never from the decision being checked."""
    history, scope = recorder.history, recorder.scope
    projections = recorder.projections(plan_id)
    receipt = recorder.receipt(plan_id)
    observations = history.delivery_observations(scope, "FORECAST", plan_id=plan_id)
    rows = {o.line: o for o in observations}
    _require(receipt is not None and len(rows) == len(observations))
    facts = []
    for line in sorted(projections.keys() | states.keys()):
        version, previous = states.get(line, (0, DeliveryState(line)))
        wanted = cohort_observation(
            previous, plan_id, projections, recorder.hp, version=version, scope=scope
        )
        if wanted is None:
            _require(line not in projections and line not in rows)
            continue
        _require(line in rows)
        row = rows[line]
        after = wanted.state
        delta = None
        if after.raw_projection is not None and previous.current_date is not None:
            delta = (after.raw_projection - previous.current_date).days
        _require(
            row.scope == scope
            and row.plan_id == plan_id
            and row.expected_version == version
            and row.decision == wanted.decision
            and row.raw_projection == projections.get(line) == after.raw_projection
            and row.current == after.current_date
            and row.original == after.original_date
            and row.pending == after.pending_target
            and row.confirmations == after.confirmations
            and row.delta_days == delta
            and row.alert is None
            and row.risk == after.risk
            and canonical_bytes(row.state) == canonical_bytes(after)
            and [e.kind for e in row.events] == [e.kind for e in wanted.events]
            and canonical_bytes([e.detail for e in row.events]) == canonical_bytes(wanted.events)
        )
        states[line] = (version + int(after.current_date is not None), after)
        facts.append(
            (
                line,
                row.decision,
                version,
                row.raw_projection,
                row.current,
                row.original,
                row.pending,
                row.confirmations,
                row.delta_days,
                row.risk,
                after.in_cohort,
            )
        )
    _require(
        len(rows) == len(facts) == receipt.aircraft_observed
        and canonical_bytes(receipt.decisions) == canonical_bytes([f[:3] for f in facts])
    )
    return {
        "plan_id": plan_id,
        "active": sorted(projections),
        "unknown": sorted(line for line, day in projections.items() if day is None),
        "exits": [line for line, row in sorted(rows.items()) if row.decision == "COHORT_EXIT"],
        "decisions": [list(f[:3]) for f in facts],
        "state_sha": content_sha256(facts),
        "history_sha": content_sha256((receipt, observations)),
    }


def review(store, scope, policy, plan_ids):
    """The trial owns only one or two accepted forecasts. Verify their immutable receipts and state."""
    _require(1 <= len(plan_ids) <= 2 and len(set(plan_ids)) == len(plan_ids))
    recorder = DeliveryCommitments(History(store), scope, policy)
    _require(recorder.purpose == "FORECAST")
    states = {}
    legs = [_leg(recorder, pid, states) for pid in plan_ids]
    stored = recorder.history.delivery_states(scope, "FORECAST")
    _require(
        states.keys() == stored.keys()
        and all(
            canonical_bytes(value) == canonical_bytes(stored[line]) for line, value in states.items()
        )
    )
    return legs


def checked_count(legs, current_id, aircraft):
    """Prove every active line exactly once plus each explicit departure with a prior commitment."""
    _require(len(legs) == 2 and legs[1]["plan_id"] == current_id != legs[0]["plan_id"])
    committed = set()
    for leg in legs:
        active, unknown = set(leg["active"]), set(leg["unknown"])
        exits = committed - active
        _require(
            sorted(active) == leg["active"]
            and len(active) == aircraft
            and sorted(unknown) == leg["unknown"]
            and unknown <= active
            and sorted(exits) == leg["exits"]
            and [r[0] for r in leg["decisions"]] == sorted(active | exits)
        )
        for line, decision, version in leg["decisions"]:
            _require(
                type(line) is int
                and type(version) is int
                and version == int(line in committed)
                and (decision == "COHORT_EXIT") == (line in exits)
                and (decision == "UNKNOWN") == (line in unknown)
                and (decision == "ESTABLISHED") == (line in active - unknown - committed)
                and decision
                in {"UNKNOWN", "ESTABLISHED", "COHORT_EXIT", "HOLD", "PENDING", "CONFIRMED", "BAD_NEWS"}
            )
        committed.update(active - unknown)
    return len(legs[1]["decisions"])
