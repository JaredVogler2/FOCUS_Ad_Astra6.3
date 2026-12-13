"""Derive supplementary team recognition from consecutive, sealed GOAL evaluations.

The evaluator supplies the publication-day value and graph evidence. No live clock,
current planning head, personal record or grade enters the award calculation.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from functools import cached_property

from focus.analytics import points
from focus.calendar import parse_shift_id
from focus.codec import _convert
from focus.contracts.evaluation import Evaluation, RecognitionEvent, badge_base_key
from focus.contracts.events import UnitFact
from focus.contracts.planning import EarningUnit
from focus.ids import digest_id, require_id
from focus.policy import Policy, PolicyError

_ZERO = Fraction()
_INVALID = "RECOGNITION_POLICY_INVALID"
_MISSING = "AWARD_EVIDENCE_MISSING"


@dataclass(frozen=True)
class Revision:
    evaluation: Evaluation
    evidence: Mapping | None
    units: Mapping[str, EarningUnit]
    valuation_date: date | None
    unlocks: Mapping[str, tuple[str, str, tuple[str, ...]]] = field(default_factory=dict)
    kept: Mapping[str, str] = field(default_factory=dict)
    scarce: frozenset[str] = frozenset()
    eligible: frozenset[str] = frozenset()
    self_missed: bool = False

    @property
    def plan_id(self):
        shift = self.evidence.get("shift") if self.evidence else None
        if isinstance(shift, Mapping):
            return shift.get("plan_of_record_id")
        return getattr(shift, "plan_of_record_id", None)

    @property
    def production_day(self):
        return parse_shift_id(self.evaluation.shift_id)[1]

    @cached_property
    def earned(self) -> dict[str, UnitFact]:
        if self.evidence is None:
            raise ValueError(_MISSING)
        earned = {}
        for row in self.evidence.get("unit_facts", ()):
            fact = row if isinstance(row, UnitFact) else _convert(row, UnitFact, True)
            if fact.status == "EARNED":
                if fact.unit_id in earned:
                    raise ValueError(_MISSING)
                earned[fact.unit_id] = fact
        return earned


@dataclass(frozen=True, slots=True)
class Level:
    level: int
    xp: Fraction
    into_level: Fraction
    next_threshold: int


@dataclass(frozen=True, slots=True)
class Alert:
    team: str
    week: str
    awards: int
    threshold: int
    code: str | None


def skill_steward_max_holders(policy: Policy) -> int:
    holders = policy.int("badges.skill_steward_max_holders")
    if holders < 1:
        raise ValueError(_INVALID)
    return holders


def badge_rules(policy: Policy) -> tuple[int, Decimal, int, int, str]:
    try:
        run = policy.int("badges.steady_shift_run")
        score = policy.decimal("badges.steady_shift_min_score")
        firebreak = policy.int("badges.firebreak_min_unlocked")
        holders = skill_steward_max_holders(policy)
        tie = policy.str("recognition.monthly_tiebreak")
    except PolicyError as exc:
        raise ValueError(_INVALID) from exc
    if min(run, firebreak) < 1 or not 0 <= score <= 100 or tie != "TEAM_ID_ASCENDING":
        raise ValueError(_INVALID)
    return run, score, firebreak, holders, tie


def _size(policy):
    size = policy.int("xp.level_size")
    if size < 1:
        raise ValueError(_INVALID)
    return size


def _threshold(policy):
    threshold = policy.int("xp.inflation_alert_awards_per_team_week")
    if threshold < 0:
        raise ValueError(_INVALID)
    return threshold


def validate_policy(policy: Policy) -> None:
    try:
        points.validate_recognition_policy(policy)
        badge_rules(policy)
        _size(policy)
        _threshold(policy)
    except (PolicyError, ValueError, TypeError) as exc:
        raise ValueError(_INVALID) from exc


def team_level(total_xp, policy: Policy) -> Level:
    if type(total_xp) not in (int, Fraction, Decimal) or total_xp < 0:
        raise ValueError("INVALID_TEAM_XP")
    xp = Fraction(total_xp)
    size = _size(policy)
    completed, into = divmod(xp, size)
    level = completed + 1
    return Level(level, xp, into, level * size)


class EventStream:
    """One index per evaluator pass. Look up only bases affected by this revision."""

    def __init__(self, events=()):
        self.by_id = {}
        self.latest = {}
        self.reversed = set()
        self.last_revision = {}
        self.extend(events)

    def extend(self, events: Iterable[RecognitionEvent]):
        for event in events:
            rid = event.recognition_event_id
            if rid in self.by_id:
                if self.by_id[rid] != event:
                    raise ValueError("REVISION_CONTENT_CONFLICT")
                continue
            self.by_id[rid] = event
            ctx = event.frozen_context
            if "series_key" in ctx:
                series = (event.scope_key, ctx["series_key"])
                self.last_revision[series] = max(
                    self.last_revision.get(series, 0), int(ctx["evaluation_revision"])
                )
            if event.supersedes:
                self.reversed.add(event.supersedes)
            else:
                key = (event.scope_key, event.base_key)
                if key not in self.latest or self.latest[key].revision < event.revision:
                    self.latest[key] = event

    def __iter__(self):
        return iter(self.by_id.values())

    def live(self, scope, base):
        row = self.latest.get((scope, base))
        if row and row.recognition_event_id not in self.reversed:
            return row
        return None

    def next_revision(self, scope, base):
        row = self.latest.get((scope, base))
        return 1 if row is None else row.revision + 1


def _stream(events):
    return events if isinstance(events, EventStream) else EventStream(events)


def live_events(stream):
    index = _stream(stream)
    return tuple(e for e in index if not e.supersedes and e.recognition_event_id not in index.reversed)


def live_badges(badges):
    latest = {}
    for badge in badges:
        key = (badge.scope_key, badge.team, badge.badge, badge.period)
        if key not in latest or badge.revision > latest[key].revision:
            latest[key] = badge
    return tuple(b for b in latest.values() if not b.revoked)


def award_week(event):
    day = event.frozen_context.get("production_day")
    if not day:
        raise ValueError(_MISSING)
    year, week, _ = date.fromisoformat(day).isocalendar()
    return f"{year:04d}-W{week:02d}"


def inflation_report(events, badges, policy, *, week=None, scope=None, include_below=False):
    """Count issuance by production week. Count a badge only through its active award."""
    threshold = _threshold(policy)
    counts = Counter()
    mirrors = {}
    for row in events:
        if scope is not None and row.scope_key != scope:
            continue
        if row.event_type == "badge_earned":
            mirrors[row.scope_key, row.dedupe_key] = row
        elif row.event_type not in ("excusal_decided", "correction_applied"):
            counts[row.team, award_week(row)] += 1
    for badge in live_badges(badges):
        if scope is not None and badge.scope_key != scope:
            continue
        mirror = mirrors.get((badge.scope_key, badge.dedupe_key))
        if mirror is None:
            raise ValueError(_MISSING)
        counts[badge.team, award_week(mirror)] += 1
    return [
        Alert(team, period, count, threshold, "INFLATION_ALERT" if count > threshold else None)
        for (team, period), count in sorted(counts.items())
        if (week is None or week == period) and (include_below or count > threshold)
    ]


def verified_units(revision):
    e = revision.evaluation
    if e.kind != "GOAL":
        raise ValueError(_MISSING)
    total = _ZERO
    for uid, fact in revision.earned.items():
        unit = revision.units.get(uid)
        if (
            not e.goal_id
            or fact.goal_id != e.goal_id
            or unit is None
            or unit.id != uid
            or fact.standard_person_minutes != unit.standard_person_minutes
            or not fact.event_id
            or fact.effective_at is None
            or fact.effective_at >= e.cutoff_utc
            or not revision.plan_id
        ):
            raise ValueError(_MISSING)
        require_id(fact.event_id, "EVT")
        expected = digest_id(
            "UNIT", (e.goal_id, unit.phase.id, "AMENDMENT" if fact.is_added else unit.segment)
        )
        if uid != expected:
            raise ValueError(_MISSING)
        total += fact.standard_person_minutes
    if e.components.Cp != total:
        raise ValueError(_MISSING)
    return revision.earned


def _frozen(revision, uid, policy):
    unit = revision.units[uid]
    spm = unit.standard_person_minutes
    base = points.recognition_value(spm, None, policy)
    if revision.earned[uid].is_added:
        return base, _ZERO, {"unit_origin": "AMENDMENT", "reason": "GATE_NOT_FROZEN_FOR_AMENDMENT"}
    valuation = revision.valuation_date
    if not valuation or unit.gate_basis != points.gate_basis(policy):
        raise ValueError(_MISSING)
    gate = unit.effective_gate_date
    factor = unit.behind_factor
    if factor != points.behind_factor(
        valuation, gate, policy
    ) or unit.recognition_value != points.recognition_value(spm, factor, policy):
        raise ValueError(_MISSING)
    frozen = {
        "unit_origin": "ORIGINAL",
        "valuation_date": valuation.isoformat(),
        "gate_basis": unit.gate_basis,
        "effective_gate_date": gate.isoformat() if gate is not None else "",
        "behind_factor": str(factor) if factor is not None else "",
    }
    if factor is None:
        frozen["reason"] = "GATE_UNAVAILABLE"
    return base, unit.recognition_value - base, frozen


def _context(revision):
    row = revision.evaluation
    return {
        "production_day": revision.production_day.isoformat(),
        "shift_id": row.shift_id,
        "series_key": row.series_key,
        "evaluation_revision": str(row.revision),
        "evaluation_id": row.evaluation_id,
        "plan_id": revision.plan_id or "",
        "policy_status": row.policy_status,
    }


def _reverse(original, at, policy, ref, context):
    key = "correction:" + original.dedupe_key
    return RecognitionEvent(
        digest_id("REC", (original.scope_key, key)),
        original.scope_key,
        key,
        key,
        "correction_applied",
        original.team,
        original.goal_id,
        -original.value,
        1,
        original.recognition_event_id,
        policy.policy_id,
        at,
        original.earning_unit_ids,
        (ref, original.recognition_event_id),
        {**original.frozen_context, **context},
    )


def correction_events(events, revision, policy):
    """Only unreversed rows from the same scoped team may be supplied."""
    row = revision.evaluation
    context = _context(revision)
    result = []
    for event in events:
        if row.scope_key != event.scope_key or row.team != event.team or event.supersedes:
            raise ValueError(_MISSING)
        result.append(_reverse(event, row.knowledge_time_utc, policy, row.evaluation_id, context))
    return result


def _achievements(revision):
    """Zero-value milestones. A split commitment needs every segment in the slot."""
    earned = revision.earned
    result = {}
    for uid in sorted(revision.unlocks.keys() & earned.keys()):
        release, graph, downstream = revision.unlocks[uid]
        jobs = tuple(sorted(set(downstream)))
        if jobs:
            key = f"unlock:{release}:{graph}"
            result[key] = (
                "dependency_unlocked",
                (uid,),
                (earned[uid].event_id, *jobs),
                {"release_phase_id": release, "graph_revision": graph},
            )
    groups = {}
    for uid, incumbent in revision.kept.items():
        groups.setdefault(incumbent, set()).add(uid)
    for incumbent, units in groups.items():
        if units <= earned.keys():
            ids = tuple(sorted(units))
            key = f"commitment:{revision.plan_id}:{incumbent}"
            result[key] = (
                "commitment_kept",
                ids,
                (*dict.fromkeys(earned[uid].event_id for uid in ids), incumbent),
                {"incumbent_assignment_id": incumbent},
            )
    return result


def recognition_events(
    prev: Revision | None, new: Revision, stream, policy: Policy
) -> list[RecognitionEvent]:
    """Derive one retryable batch without mutating the caller's event index."""
    validate_policy(policy)
    row = new.evaluation
    scope = row.scope_key
    if row.policy_id != policy.policy_id or row.policy_sha != policy.semantic_sha:
        raise ValueError(_INVALID)
    if prev is not None:
        old = prev.evaluation
        if (old.scope_key, old.series_key, old.team, old.shift_id) != (
            scope,
            row.series_key,
            row.team,
            row.shift_id,
        ):
            raise ValueError(_MISSING)
        if old == row:
            return []
        if old.evaluation_id != row.supersedes or old.revision + 1 != row.revision:
            raise ValueError(_MISSING)
    elif row.revision != 1:
        raise ValueError(_MISSING)
    index = _stream(stream)
    # A replay of a historical transition must not re-credit an award reversed
    # by a newer transition, nor reverse a unit which has since earned again.
    if index.last_revision.get((scope, row.series_key), 0) >= row.revision:
        return []
    before = verified_units(prev) if prev else {}
    after = verified_units(new)
    context = _context(new)
    out = []
    revising = set()

    def award(base, kind, units, refs, extra, value=_ZERO):
        if base not in revising and index.live(scope, base):
            return
        n = index.next_revision(scope, base)
        key = f"{base}#r{n}"
        out.append(
            RecognitionEvent(
                digest_id("REC", (scope, key)),
                scope,
                key,
                base,
                kind,
                row.team,
                row.goal_id,
                value,
                n,
                None,
                policy.policy_id,
                row.knowledge_time_utc,
                units,
                (row.evaluation_id, *refs),
                {**context, **extra},
            )
        )

    for uid in sorted(after.keys() - before.keys()):
        base, bonus, frozen = _frozen(new, uid, policy)
        refs = (after[uid].event_id,)
        award(f"completion:{uid}", "completion_credited", (uid,), refs, frozen, base)
        if bonus:
            award(f"gate:{uid}", "gate_recovery", (uid,), refs, frozen, bonus)
    reverse = []
    for uid in sorted(before.keys() - after.keys()):
        for prefix in ("completion", "gate"):
            if live := index.live(scope, f"{prefix}:{uid}"):
                reverse.append(live)

    was = _achievements(prev) if prev else {}
    now = _achievements(new)
    for base in sorted(was):
        # A corrected hard predecessor can change the set of jobs released
        # while the completion itself remains valid. Keep the XP unchanged.
        if (
            base in now
            and was[base][1] == now[base][1]
            and (was[base][0] != "dependency_unlocked" or was[base][2][1:] == now[base][2][1:])
        ):
            continue
        live = index.live(scope, base)
        if live and live.goal_id == prev.evaluation.goal_id:
            reverse.append(live)
            revising.add(base)
    out.extend(correction_events(reverse, new, policy))
    for base in sorted(now):
        award(base, *now[base])
    decisions = new.evidence.get("decisions", ())
    for decision in sorted(decisions, key=lambda d: d["decision_id"]):
        did = require_id(decision["decision_id"], "DEC")
        units = tuple(sorted(set(decision["approved_units"])))
        award("excusal:" + did, "excusal_decided", units, (did,), {"decision": decision["decision"]})
    return out


def badge_events(awards, stream, policy: Policy) -> list[RecognitionEvent]:
    """Mirror each issued badge once and reverse only the superseded mirror."""
    validate_policy(policy)
    events = _stream(stream).by_id
    pending = {}
    for award in sorted(awards, key=lambda a: (a.revision, a.dedupe_key)):
        scope = award.scope_key
        base = badge_base_key(award.badge, award.team, award.period)
        if award.revoked:
            prior = digest_id("REC", (scope, f"{base}#r{award.revision - 1}"))
            old = events.get(prior) or pending.get(prior)
            if old is None or old.event_type != "badge_earned" or old.team != award.team:
                raise ValueError(_MISSING)
            mirror = _reverse(old, award.awarded_at_utc, policy, award.badge_award_id, {})
        else:
            key = award.dedupe_key
            rid = digest_id("REC", (scope, key))
            if rid in events or rid in pending:
                continue
            earned = [events.get(identity) for identity in award.earning_event_ids]
            if (
                not earned
                or not award.earning_evaluation_ids
                or any(
                    row is None
                    or row.scope_key != scope
                    or row.team != award.team
                    or row.event_type
                    not in (
                        "completion_credited",
                        "gate_recovery",
                        "dependency_unlocked",
                        "commitment_kept",
                    )
                    for row in earned
                )
            ):
                raise ValueError(_MISSING)
            latest = max(
                earned,
                key=lambda row: (
                    row.frozen_context["production_day"],
                    row.frozen_context["shift_id"],
                    row.dedupe_key,
                ),
            )
            context = {
                "badge": award.badge,
                "period": award.period,
                "production_day": latest.frozen_context["production_day"],
                "shift_id": latest.frozen_context["shift_id"],
                "policy_status": latest.frozen_context["policy_status"],
            }
            units = tuple(sorted({u for row in earned for u in row.earning_unit_ids}))
            mirror = RecognitionEvent(
                rid,
                scope,
                key,
                base,
                "badge_earned",
                award.team,
                None,
                _ZERO,
                award.revision,
                None,
                policy.policy_id,
                award.awarded_at_utc,
                units,
                (award.badge_award_id, *award.earning_evaluation_ids, *award.earning_event_ids),
                context,
            )
        if mirror.recognition_event_id not in events:
            pending[mirror.recognition_event_id] = mirror
    return list(pending.values())


def badge_awards(*args, **kwargs):
    from focus.analytics.badges import badge_awards as derive

    return derive(*args, **kwargs)
