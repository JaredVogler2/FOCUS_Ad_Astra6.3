"""Freeze each team's shift obligation from the signed executable plan.

Drafts use phase and segment membership because the eventual plan id hashes
the signed bytes. The signer gives each unit its durable id and values the
signed station gate on the actual acceptance date. No snapshot is used then.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

from focus.analytics.points import GateBasis, freeze_recognition, gate_basis
from focus.calendar import build_shift, parse_shift_id
from focus.codec import _convert, _plain, content_sha256
from focus.contracts.planning import CandidatePlan, EarningUnit, FrozenGoal
from focus.ids import PhaseKey, digest_id, require_id
from focus.policy import Policy
from focus.timebase import Interval, as_utc, from_minute, to_minute
from focus.valuation.priority import Tier, TierFact, UnitKey, obligation_units


@dataclass(frozen=True, slots=True)
class _Unit:
    phase: PhaseKey
    segment: int | None
    standard_person_minutes: Fraction
    gate_basis: GateBasis
    gate_date: date | None
    tier: Tier | None
    tier_reason: str
    tier_rule_version: str

    @property
    def key(self) -> UnitKey:
        return self.phase.id, self.segment


@dataclass(frozen=True, slots=True)
class _Draft:
    team: str
    shift_id: str
    window: Interval
    ot_window: Interval | None
    membership_sha: str
    b0: Fraction
    units: tuple[_Unit, ...]


def _windows(snapshot, pool, authorizations):
    shift = build_shift(
        pool.shift_date, pool.shift_number, snapshot.sections["calendars"].shift_policy, snapshot.site
    )
    window = Interval(from_minute(shift.start), from_minute(shift.end))
    if pool.id not in authorizations:
        raise ValueError("GOAL_POOL_MISSING")
    ot = authorizations[pool.id]
    if ot is None:
        return shift.id, window, None
    if (
        not shift.ot_windows
        or ot[0] != shift.end
        or ot[1] > min(shift.end + shift.maximum_ot_minutes, shift.ot_windows[-1][1])
    ):
        raise ValueError("INVALID_OT_WINDOW")
    return shift.id, window, Interval(window.end, from_minute(ot[1]))


def _authorizations(snapshot, used):
    """Pool admission already caps the team authorization to its allowed interval."""
    by_pool = {}
    for member in snapshot.sections["pools"].book.member_rows:
        if member.pool_id not in used or not member.executable:
            continue
        span = member.ot_window
        if (span[1] - span[0] if span else 0) != member.ot_cap or by_pool.setdefault(
            member.pool_id, span
        ) != span:
            raise ValueError("OT_AUTHORIZATION_MISMATCH")
    return by_pool


def _station_gate(snapshot, phase):
    # DC-10. An unresolved earliest load does not erase an independently sourced gate.
    station = snapshot.census.by_id[phase.job].station
    fact = snapshot.sections["cs_facts"].cs_facts.get((phase.line, station or ""))
    return fact.gate_date if fact and fact.status in ("ADMITTED", "GAP") else None


def goal_drafts(candidate: CandidatePlan, snapshot, tiers: dict[UnitKey, TierFact]) -> tuple[dict, ...]:
    """Supply exact assessment inputs while the pipeline still has the snapshot."""
    if candidate.purpose != "EXECUTABLE":
        if tiers:
            raise ValueError("GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS")
        return ()
    if snapshot.grading_policy is None:
        raise ValueError("GRADING_POLICY_REQUIRED")
    basis = gate_basis(snapshot.grading_policy)
    due = obligation_units(candidate, snapshot)
    keys = {a.phase for a, _ in due}
    phases = {p.key: p for p in snapshot.sections["phases"] if p.key in keys}
    grouped = defaultdict(list)
    used = set()
    for a, segment in due:
        phase = phases.get(a.phase)
        if phase is None or phase.elapsed_minutes <= 0 or phase.kind == "RELEASE":
            raise ValueError("INVALID_EARNING_PHASE")
        if not phase.standard_person_minutes:
            continue
        key = phase.id, segment
        if key in used or key not in tiers:
            raise ValueError("GOAL_MEMBERSHIP_MISMATCH")
        used.add(key)
        fact = tiers[key]
        minutes = to_minute(a.end) - to_minute(a.start)
        unit = _Unit(
            a.phase,
            segment,
            Fraction(phase.standard_person_minutes * minutes, phase.elapsed_minutes),
            basis,
            _station_gate(snapshot, phase),
            fact.tier,
            fact.tier_reason,
            fact.tier_rule_version,
        )
        grouped[a.pool, a.shift_id].append((a.start, a.id, unit))
    if tiers.keys() != used:
        raise ValueError("GOAL_MEMBERSHIP_MISMATCH")
    authorizations = _authorizations(snapshot, {pool.id for pool, _ in grouped})
    result = []
    for pool, shift_id in sorted(grouped, key=lambda k: (k[1], k[0].team)):
        expected, window, ot = _windows(snapshot, pool, authorizations)
        if expected != shift_id:
            raise ValueError("GOAL_SHIFT_MISMATCH")
        units = tuple(row[2] for row in sorted(grouped[pool, shift_id]))
        membership = content_sha256(tuple(u.key for u in units))
        b0 = sum((u.standard_person_minutes for u in units), Fraction())
        result.append(_plain(_Draft(pool.team, shift_id, window, ot, membership, b0, units)))
    return tuple(result)


def _read_drafts(drafts):
    if type(drafts) not in (tuple, list):
        raise ValueError("INVALID_GOAL_DRAFTS")
    labels = set()
    keys = set()
    for row in drafts:
        draft = _convert(row, _Draft, True)
        label = draft.team, draft.shift_id
        site, _, _ = parse_shift_id(draft.shift_id)
        if label in labels or not draft.team.strip() or not draft.units:
            raise ValueError("INVALID_GOAL_DRAFT")
        labels.add(label)
        if draft.ot_window and draft.ot_window.start != draft.window.end:
            raise ValueError("INVALID_OT_WINDOW")
        members = tuple(unit.key for unit in draft.units)
        if content_sha256(members) != draft.membership_sha:
            raise ValueError("GOAL_MEMBERSHIP_MISMATCH")
        if sum(u.standard_person_minutes for u in draft.units) != draft.b0:
            raise ValueError("GOAL_EFFORT_MISMATCH")
        for key, unit in zip(members, draft.units, strict=True):
            if (
                key in keys
                or unit.phase.job.site != site
                or unit.phase.kind == "RELEASE"
                or unit.standard_person_minutes <= 0
                or (unit.segment is not None and unit.segment < 1)
            ):
                raise ValueError("INVALID_EARNING_UNIT")
            keys.add(key)
            TierFact(unit.tier, unit.tier_reason, unit.tier_rule_version)
        yield draft


def tier_facts(drafts) -> dict[UnitKey, TierFact]:
    """Strictly recover the stored tiers for repeat checks without running the graph algorithm."""
    return {
        unit.key: TierFact(unit.tier, unit.tier_reason, unit.tier_rule_version)
        for draft in _read_drafts(drafts)
        for unit in draft.units
    }


def _freeze_unit(unit: _Unit, goal: str, accepted_at: datetime, grading: Policy, zone: str):
    recognition = freeze_recognition(unit, accepted_at, grading, timezone=zone)
    return EarningUnit(
        digest_id("UNIT", (goal, *unit.key)),
        unit.phase.job,
        unit.phase,
        unit.segment,
        unit.standard_person_minutes,
        recognition.basis,
        recognition.effective_gate_date,
        recognition.behind_factor,
        recognition.value,
        unit.tier,
        unit.tier_reason,
        unit.tier_rule_version,
    )


def freeze_goals(
    plan_payload: bytes, plan_id: str, accepted_at_utc: datetime, grading_policy: Policy
) -> tuple[FrozenGoal, ...]:
    """Read the validated signed bytes, binding the grading revision and local acceptance day."""
    from focus.publication.serializer import read_document

    if type(plan_payload) is not bytes:
        raise TypeError("INVALID_PLAN_PAYLOAD")
    return freeze_document(read_document(plan_payload), plan_id, accepted_at_utc, grading_policy)


def freeze_document(
    doc: dict, plan_id: str, accepted_at_utc: datetime, grading_policy: Policy
) -> tuple[FrozenGoal, ...]:
    """Signer fast path. Only for a document already decoded by read_document."""
    require_id(plan_id, "PLN")
    instant = as_utc(accepted_at_utc)
    if not isinstance(doc, dict) or not isinstance(doc.get("plan"), CandidatePlan):
        raise TypeError("INVALID_PLAN_DOCUMENT")
    if doc["purpose"] != "EXECUTABLE" or doc["plan"].purpose != "EXECUTABLE":
        raise ValueError("GOALS_ARE_FROZEN_ONLY_FROM_EXECUTABLE_PLANS")
    if (
        grading_policy.purpose != "GRADING"
        or doc["grading_policy_id"] != grading_policy.policy_id
        or doc["grading_policy_sha"] != grading_policy.semantic_sha
    ):
        raise ValueError("GRADING_POLICY_MISMATCH")
    zone = doc["timezone"]
    days = frozenset(doc["obligation_dates"])
    drafts = doc["goal_drafts"]
    del doc
    goals = []
    for draft in _read_drafts(drafts):
        _, day, _ = parse_shift_id(draft.shift_id)
        if day.isoformat() not in days or draft.window.start.astimezone(ZoneInfo(zone)).date() != day:
            raise ValueError("GOAL_SHIFT_MISMATCH")
        goal_id = digest_id("GOAL", (plan_id, draft.team, draft.shift_id))
        units = tuple(_freeze_unit(u, goal_id, instant, grading_policy, zone) for u in draft.units)
        goals.append(
            FrozenGoal(
                goal_id,
                plan_id,
                draft.team,
                draft.shift_id,
                draft.window,
                draft.ot_window,
                units,
                draft.b0,
                content_sha256(tuple(u.id for u in units)),
                grading_policy.policy_id,
            )
        )
    return tuple(goals)
