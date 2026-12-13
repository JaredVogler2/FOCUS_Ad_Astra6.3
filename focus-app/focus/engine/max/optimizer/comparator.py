"""Rank independently feasible fleet schedules with exact rational costs (C43).

The optimizer gates on validation before calling better(). FEASIBILITY therefore
has no numeric field and can never be traded for a lower cost.
"""

from collections.abc import Mapping
from operator import attrgetter

from focus.economics.types import CostSummary, ObjectiveKey
from focus.engine.ledger import DutyLedger
from focus.ids import digest_id
from focus.policy import Policy, PolicyError, validate_objective_order

_LEVEL_FIELDS = {
    "FEASIBILITY": (),
    "COMMITMENT_DEFENSE": ("commitments_defended", "commitments_exact"),
    "CONTROLLABLE_COST": ("unknown_completion_aircraft", "controllable_known_cents"),
    "NVA_MINUTES": ("travel_plus_wait_minutes",),
    "OT_AND_CHURN": ("ot_minutes", "continuity_breaks"),
    "SCARCITY_AFFINITY_GATE": ("deferred_phases",),
}

# R16.8. PENDING_MOVE is transient. A missing incumbent is treated as lost
# during comparison, but LOST is never an outcome in the frozen key.
COMMITMENT_OUTCOMES = frozenset(
    {
        "KEPT",
        "CREW_CHANGED",
        "MOVED",
        "DEFERRED",
        "UNSAFE",
        "OUT_OF_HORIZON",
        "COMPLETED",
        "PERFORMED",
        "MERGED",
    }
)
_DEFENDED = {"KEPT", "CREW_CHANGED"}


def key_levels(policy: Policy) -> tuple[str, ...]:
    levels = policy.seq("objective.order")
    validate_objective_order(levels)
    if policy.int("economics.monetary_tolerance_cents") != 0:
        raise PolicyError("POLICY_VALUE_FORBIDDEN", "economics.monetary_tolerance_cents")
    return levels


def key_fields(levels: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(name for level in levels for name in _LEVEL_FIELDS[level]) + ("signature",)


def placement_signature(placements: Mapping) -> str:
    """Hash the actual slot and crew for each phase, independent of traversal order."""
    return digest_id("SIG", sorted((p.phase_id, p.start, p.crew) for p in placements.values()))


def continuity_breaks(placements: Mapping) -> dict[str, int]:
    """Count crew membership changes on consecutive WORK phases of each job."""
    rows = [p for p in placements.values() if p.kind == "WORK"]
    rows.sort(key=attrgetter("job", "start", "phase_id"))
    breaks = {}
    previous = None
    for p in rows:
        if previous is None or previous.job != p.job:
            breaks[p.job] = 0
        elif previous.crew != p.crew and set(previous.crew) != set(p.crew):
            # The same people in another role order still form the same crew.
            breaks[p.job] += 1
        previous = p
    return breaks


def _outcomes(commitments) -> Mapping[str, str]:
    """Keep one final result per incumbent, including unsuccessful defenses."""
    if hasattr(commitments, "outcomes"):
        commitments = commitments.outcomes
    if isinstance(commitments, Mapping):
        outcomes = commitments
    else:
        outcomes = {}
        for row in commitments:
            if row.incumbent_assignment_id in outcomes:
                raise ValueError("COMMITMENT_RESULT_DUPLICATE")
            outcomes[row.incumbent_assignment_id] = row.outcome
    if any(outcome not in COMMITMENT_OUTCOMES for outcome in outcomes.values()):
        raise ValueError("COMMITMENT_OUTCOME_INVALID")
    return outcomes


def evaluate_key(
    policy: Policy, decode, summary: CostSummary, commitments, ledger: DutyLedger
) -> ObjectiveKey:
    """Read the decode, the exact evaluator summary and the physical duty ledger.

    Commitments are an iterable of CommitmentResult records or an outcome map.
    Derive totals from those outcomes so each protected incumbent has an identity.
    """
    fields = key_fields(key_levels(policy))
    outcomes = _outcomes(commitments)
    if hasattr(decode, "placements"):
        signature = placement_signature(decode.placements)
        breaks = sum(continuity_breaks(decode.placements).values())
    else:
        signature, breaks = decode.signature, decode.continuity_breaks
    duties = ledger.all_items()
    shifts = {(item.person, item.shift_id) for item in duties}
    values = {
        "commitments_defended": -sum(outcome in _DEFENDED for outcome in outcomes.values()),
        "commitments_exact": -sum(outcome == "KEPT" for outcome in outcomes.values()),
        "unknown_completion_aircraft": len(summary.unknown_lines),
        "controllable_known_cents": summary.controllable_known_cents,
        "travel_plus_wait_minutes": sum(i.minutes for i in duties if i.kind in ("TRAVEL", "WAIT")),
        "ot_minutes": sum(ledger.duty_minutes(p, s)[1] for p, s in sorted(shifts)),
        "continuity_breaks": breaks,
        "deferred_phases": len(decode.deferred),
        "signature": signature,
    }
    return ObjectiveKey(tuple((k, values[k]) for k in fields), summary.unknown_lines, outcomes)


def improved_level(a: ObjectiveKey, b: ObjectiveKey) -> str | None:
    """First differing field in policy order, before applying either veto."""
    first = None
    for (name, left), (other, right) in zip(a.fields, b.fields, strict=True):
        if name != other:
            raise ValueError("OBJECTIVE_ORDER_MISMATCH")
        if first is None and left != right:
            first = name
    return first


def better(candidate: ObjectiveKey, best: ObjectiveKey) -> bool:
    """Require strict improvement without trading away a protected commitment.

    At the cost level and below, making any additional aircraft unknown bars
    improvement even if other aircraft have become known in the same move.
    """
    level = improved_level(candidate, best)
    if level is None or dict(candidate.fields)[level] > dict(best.fields)[level]:
        return False
    order = tuple(name for name, _ in candidate.fields)
    if order.index(level) >= order.index("unknown_completion_aircraft") and not (
        candidate.unknown <= best.unknown
    ):
        return False
    for assignment, outcome in best.commitment_outcomes.items():
        new = candidate.commitment_outcomes.get(assignment, "LOST")
        if outcome == "KEPT" and new != "KEPT":
            return False
        if outcome == "CREW_CHANGED" and new not in _DEFENDED:
            return False
    return True
