"""SP-A1. Classify planned work by the effect of a one-shift slip.

Keys are local to the proposed plan. A UNIT identity cannot exist until the
signed payload has a plan identity. Tiers are descriptive and confer no credit.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from focus.contracts.planning import Assignment, CandidatePlan
from focus.ids import require_id
from focus.timebase import to_minute

TIER_RULE_VERSION = "tiers-1"
TIER_HORIZON_MIN = 1440
SLIP_PROBE_MIN = 420
UnitKey = tuple[str, int | None]
Tier = Literal["MUST", "PLAN", "FILL"]


@dataclass(frozen=True, slots=True)
class TierFact:
    tier: Tier | None
    tier_reason: str
    tier_rule_version: str = TIER_RULE_VERSION

    def __post_init__(self):
        reason = self.tier_reason
        if self.tier_rule_version != TIER_RULE_VERSION or type(reason) is not str:
            raise ValueError("INVALID_TIER")
        if self.tier == "MUST" and reason.startswith("GATES:"):
            ids = reason.removeprefix("GATES:").split(",")
            if ids != sorted(set(ids)):
                raise ValueError("INVALID_TIER_SUCCESSORS")
            for phase_id in ids:
                require_id(phase_id, "PHS")
        elif (self.tier, reason) not in {
            ("MUST", "COMMITMENT"),
            ("PLAN", "SUCCESSOR_WITH_SLACK"),
            ("FILL", "NO_SUCCESSOR_IN_HORIZON"),
            (None, "TIER_UNKNOWN"),
        }:
            raise ValueError("INVALID_TIER")


_COMMITTED = TierFact("MUST", "COMMITMENT")
_UNKNOWN = TierFact(None, "TIER_UNKNOWN")
_BUFFERED = TierFact("PLAN", "SUCCESSOR_WITH_SLACK")
_FILL = TierFact("FILL", "NO_SUCCESSOR_IN_HORIZON")


def _defended(result):
    if isinstance(result, Mapping):
        return result["phase"] if result["outcome"] in {"KEPT", "CREW_CHANGED"} else None
    return result.phase if result.outcome in {"KEPT", "CREW_CHANGED"} else None


def _next_work(source, phases, outgoing):
    """Collapse zero-duration RELEASE gates, preserving endpoints and cumulative lag.

    Follow only hard precedence links. A completed release is an independent
    anchor. A missing endpoint or a loop cannot prove the absence of a gate.
    The strongest path to each release wins for a given start/finish bound.
    """
    pending = [(source, None, 0, frozenset())]
    seen = {}
    while pending:
        current, origin, lag, path = pending.pop()
        for edge in outgoing.get(current, ()):
            phase = phases.get(edge.succ)
            if phase is None or edge.succ in path or edge.succ == source:
                yield None
                continue
            start_side = origin or edge.type[0]
            delay = lag + edge.lag_minutes
            if phase.kind != "RELEASE":
                yield edge.succ, start_side, edge.type[1], delay
            elif phase.status != "COMPLETE":
                key = edge.succ, start_side
                if key not in seen or delay > seen[key]:
                    seen[key] = delay
                    pending.append((edge.succ, start_side, delay, path | {edge.succ}))


def _classify(start, finish, successors, placements):
    gated = set()
    planned = False
    unknown = False
    for link in successors:
        if link is None:
            unknown = True
            continue
        successor, left, right, lag = link
        for q_start, q_finish in placements.get(successor, ()):
            if q_start >= finish + TIER_HORIZON_MIN:
                continue
            planned = True
            # FS, SS, FF and SF use the indicated endpoints of both segments.
            slack = (q_start if right == "S" else q_finish) - (start if left == "S" else finish) - lag
            if slack < SLIP_PROBE_MIN:
                gated.add(successor)
    if unknown:
        return _UNKNOWN
    if gated:
        return TierFact("MUST", "GATES:" + ",".join(sorted(gated)))
    return _BUFFERED if planned else _FILL


def obligation_units(candidate: CandidatePlan, snapshot) -> tuple[tuple[Assignment, int | None], ...]:
    """Count continuations even when they fall outside the obligation dates."""
    from focus.publication.serializer import obligation_dates

    if candidate.purpose != "EXECUTABLE":
        return ()
    days = frozenset(obligation_dates(snapshot))
    due = [a for a in candidate.assignments if a.pool.shift_date in days]
    if not due:
        return ()
    keys = {a.phase for a in due}
    counts = Counter(a.phase for a in candidate.assignments if a.phase in keys)
    return tuple((a, a.segment if counts[a.phase] > 1 else None) for a in due)


def _tier_rows(candidate: CandidatePlan, snapshot) -> Iterator[tuple[UnitKey, TierFact]]:
    """Report dependencies for covered units, including successors on later dates."""
    units = obligation_units(candidate, snapshot)
    if not units:
        return
    phases = {row.id: row for row in snapshot.sections.get("phases", ())}
    covered = defaultdict(list)
    for a, segment in units:
        covered[a.phase.id].append((segment, to_minute(a.start), to_minute(a.end)))
    # A defended booking covers its whole phase, including every continuation
    # across breaks. The commitment row links to the first active assignment.
    protected = {p for r in candidate.commitment_results if (p := _defended(r)) in covered}
    # No later assignment can affect any tier. Filter before computing a phase
    # digest or allocating windows for the rest of the through-delivery plan.
    horizon = max(a.end for a, _ in units) + timedelta(minutes=TIER_HORIZON_MIN)
    placements = defaultdict(list)
    for a in candidate.assignments:
        if a.start < horizon:
            placements[a.phase.id].append((to_minute(a.start), to_minute(a.end)))
    edges = getattr(snapshot.sections.get("graph"), "edges", None)
    outgoing = defaultdict(list)
    if edges is not None:
        for e in edges:
            if (
                e.hard
                and e.type in ("FS", "SS", "FF", "SF")
                and (e.pred in covered or (e.pred in phases and phases[e.pred].kind == "RELEASE"))
            ):
                outgoing[e.pred].append(e)
    for ident, segments in covered.items():
        phase = phases.get(ident)
        if phase is not None and not phase.standard_person_minutes:
            continue
        successors = tuple(_next_work(ident, phases, outgoing)) if ident not in protected else ()
        for segment, start, end in segments:
            key = ident, segment
            if ident in protected:
                yield key, _COMMITTED
            elif phase is None or edges is None:
                yield key, _UNKNOWN
            else:
                yield key, _classify(start, end, successors, placements)


def unit_tiers(candidate: CandidatePlan, snapshot) -> dict[UnitKey, TierFact]:
    """Create the publication's plan-local tier mapping in the app role."""
    facts = {}
    for key, tier in _tier_rows(candidate, snapshot):
        if key in facts:
            raise ValueError("DUPLICATE_EARNING_UNIT")
        facts[key] = tier
    return facts


def validate_tiers(candidate: CandidatePlan, snapshot, tiers: dict[UnitKey, TierFact]) -> bool:
    """Compare signed facts to source rules without replacing any supplied tier."""
    pending = set(tiers)
    for key, expected in _tier_rows(candidate, snapshot):
        if key not in pending or tiers[key] != expected:
            return False
        pending.remove(key)
    return not pending
