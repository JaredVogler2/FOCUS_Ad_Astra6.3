"""Reconcile team badges against current, verified evidence without rewriting history."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from focus.analytics.progression import EventStream, Revision, badge_rules, verified_units
from focus.calendar import parse_shift_id
from focus.codec import content_sha256
from focus.contracts.evaluation import BadgeAward, RecognitionEvent, badge_base_key
from focus.ids import digest_id
from focus.policy import Policy
from focus.timebase import as_utc

_MISSING = "AWARD_EVIDENCE_MISSING"


@dataclass(frozen=True, slots=True)
class _Shift:
    revision: Revision
    completions: dict[str, str] | None

    @property
    def row(self):
        return self.revision.evaluation

    @property
    def final(self):
        return self.row.status != "unknown" and "WINDOW_OPEN" not in self.row.status_reasons


def _event(stream, revision, base, kind, uid):
    row = revision.evaluation
    event = stream.live(row.scope_key, base)
    if (
        event is None
        or event.event_type != kind
        or event.policy_id != row.policy_id
        or event.goal_id != row.goal_id
        or event.team != row.team
        or event.frozen_context.get("plan_id") != revision.plan_id
        or event.frozen_context.get("evaluation_id") not in event.evidence_refs
        or event.frozen_context.get("shift_id") != row.shift_id
        or event.frozen_context.get("production_day") != revision.production_day.isoformat()
        or uid not in event.earning_unit_ids
    ):
        return None
    return event


def _completions(revision, stream):
    if revision.evidence is None:
        return None
    try:
        earned = verified_units(revision)
    except ValueError:
        return None
    result = {}
    for uid in earned:
        event = _event(stream, revision, f"completion:{uid}", "completion_credited", uid)
        if not event or event.value <= 0:
            return None
        result[uid] = event.recognition_event_id
    return result


class _Ledger:
    """One pending transition per team and badge period, keyed independently of input order."""

    def __init__(self, scope, badges, as_of, flags):
        self.scope = scope
        self.as_of = as_of
        self.flags = flags
        self.heads = {}
        self.pending = {}
        self.qualified_releases = set()
        for badge in badges:
            if badge.scope_key != scope or badge.awarded_at_utc > as_of:
                continue
            key = badge.badge, badge.team, badge.period
            old = self.heads.get(key)
            if old is None or badge.revision > old.revision:
                self.heads[key] = badge
            elif badge.revision == old.revision and badge != old:
                raise ValueError("REVISION_CONTENT_CONFLICT")

    def decide(self, badge, team, period, *, evaluations=(), events=()):
        """Omit a decision to defer. An explicit empty decision revokes an active badge."""
        key = badge, team, period
        prior = self.heads.get(key)
        revoke = not evaluations
        if badge == "Firebreak" and not revoke:
            self.qualified_releases.add(key)
        active = prior is not None and not prior.revoked
        if active == (not revoke):
            return
        if revoke:
            evaluations, events = prior.earning_evaluation_ids, prior.earning_event_ids
        if not events:
            self.flags.add(_MISSING)
            return
        revision = prior.revision + 1 if prior else 1
        dedupe = f"{badge_base_key(badge, team, period)}#r{revision}"
        self.pending[key] = BadgeAward(
            digest_id("BDG", (self.scope, dedupe)),
            self.scope,
            dedupe,
            badge,
            team,
            period,
            revision,
            revoke,
            prior.badge_award_id if prior else None,
            self.as_of,
            tuple(evaluations),
            tuple(sorted(set(events))),
        )

    def shift(self, badge, shift, units, supporting=()):
        e = shift.row
        if units:
            self.decide(
                badge,
                e.team,
                e.shift_id,
                evaluations=(e.evaluation_id,),
                events=(*(shift.completions[uid] for uid in units), *supporting),
            )
        elif shift.final:
            self.decide(badge, e.team, e.shift_id)


def _individual(ledger, shift, stream, minimum):
    """Current, credited unit proofs; score coverage is required for CommitmentKeeper."""
    if shift.completions is None:
        return
    row = shift.row
    revision = shift.revision
    earned = revision.earned
    recovery = {}
    for uid, fact in earned.items():
        if not fact.is_added and revision.units[uid].behind_factor:
            gate = _event(stream, revision, f"gate:{uid}", "gate_recovery", uid)
            if gate is None:
                ledger.flags.add(_MISSING)
                break
            recovery[uid] = gate.recognition_event_id
    else:
        ledger.shift("Recovery", shift, recovery, recovery.values())

    if shift.final:
        eligible = revision.eligible
        qualifies = not revision.self_missed and all(
            uid in earned and not earned[uid].is_added for uid in eligible
        )
        if not qualifies or not eligible:
            ledger.shift("CommitmentKeeper", shift, ())
        else:
            kept = set()
            for uid in eligible & revision.kept.keys():
                incumbent = revision.kept[uid]
                event = _event(
                    stream,
                    revision,
                    f"commitment:{revision.plan_id}:{incumbent}",
                    "commitment_kept",
                    uid,
                )
                if event is None or incumbent not in event.evidence_refs:
                    ledger.flags.add(_MISSING)
                    break
                kept.add(event.recognition_event_id)
            else:
                ledger.shift("CommitmentKeeper", shift, eligible, kept)

    scarce = revision.scarce
    ledger.shift("SkillSteward", shift, scarce if scarce <= earned.keys() else ())

    for uid in sorted(revision.unlocks.keys() & earned.keys()):
        release, graph, jobs = revision.unlocks[uid]
        distinct = set(jobs)
        if len(distinct) < minimum:
            continue
        period = f"{release}:{graph}"
        unlock = _event(stream, revision, f"unlock:{period}", "dependency_unlocked", uid)
        if not unlock or not distinct.issubset(unlock.evidence_refs):
            ledger.flags.add(_MISSING)
            continue
        if not period.isascii() or len(period) > 160:
            period = "sha256:" + content_sha256((release, graph))
        ledger.decide(
            "Firebreak",
            row.team,
            period,
            evaluations=(row.evaluation_id,),
            events=(shift.completions[uid], unlock.recognition_event_id),
        )


def _revoked_unlocks(ledger, stream, shifts):
    """Require an actual correction for a prior release. A missing graph proves nothing."""
    for (badge, team, period), prior in ledger.heads.items():
        if badge != "Firebreak" or prior.revoked or (badge, team, period) in ledger.qualified_releases:
            continue
        for ref in prior.earning_event_ids:
            event = stream.by_id.get(ref)
            if not event or event.event_type != "dependency_unlocked" or ref not in stream.reversed:
                continue
            shift = shifts.get((team, event.frozen_context.get("shift_id")))
            if shift and shift.completions is not None and shift.final:
                ledger.decide(badge, team, period)


def _multi(ledger, badge, team, period, shifts):
    if any(shift.completions is None for shift in shifts):
        ledger.flags.add(_MISSING)
        return
    ledger.decide(
        badge,
        team,
        period,
        evaluations=tuple(s.row.evaluation_id for s in shifts),
        events=tuple(event for s in shifts for event in s.completions.values()),
    )


def _streaks(ledger, team, shifts, length, floor):
    run = []
    deferred = False
    for shift in shifts:
        row = shift.row
        # A new score can arrive before the corresponding completion reversal.
        # Keep streak awards unchanged until the missing transition is verified.
        if not shift.final or shift.completions is None:
            ledger.flags.add("STREAK_DEFERRED_UNKNOWN")
            deferred = True
            run.clear()
            continue
        if row.status == "neutral" or not row.components.B:
            ledger.decide("SteadyShift", team, row.shift_id)
            continue
        if row.score < floor:
            deferred = False
            run.clear()
        elif not deferred:
            run.append(shift)
        if not deferred and len(run) == length:
            _multi(ledger, "SteadyShift", team, row.shift_id, run)
            run.clear()
        elif not deferred:
            ledger.decide("SteadyShift", team, row.shift_id)


def _champion(ledger, month, shifts, closed):
    if month not in closed or not all(s.final for s in shifts):
        ledger.flags.add("MONTH_NOT_CLOSED")
        return
    if any(s.completions is None for s in shifts):
        ledger.flags.add(_MISSING)
        return
    totals = defaultdict(Fraction)
    for shift in shifts:
        totals[shift.row.team] += shift.row.components.Cp
    winner = min(totals, key=lambda team: (-totals[team], team))
    for team, minutes in totals.items():
        if team == winner and minutes > 0:
            contributing = [s for s in shifts if s.row.team == team and s.row.components.Cp > 0]
            _multi(ledger, "MonthlyChampion", team, month, contributing)
        else:
            ledger.decide("MonthlyChampion", team, month)


def badge_awards(
    revisions: Iterable[Revision],
    events: Iterable[RecognitionEvent],
    badges: Iterable[BadgeAward],
    policy: Policy,
    *,
    closed_months: Collection[str],
    as_of: datetime,
    flags: set[str] | None = None,
) -> list[BadgeAward]:
    """Current heads in one scope. The evaluator certifies complete, closed production months."""
    as_of = as_utc(as_of)
    run, floor, minimum, _, _ = badge_rules(policy)

    def order(revision):
        row = revision.evaluation
        if row.kind != "GOAL" or row.knowledge_time_utc > as_of:
            raise ValueError(_MISSING)
        return (*parse_shift_id(row.shift_id)[1:], row.team)

    ordered = sorted(revisions, key=order)
    if not ordered:
        return []
    scope = ordered[0].evaluation.scope_key
    ledger = _Ledger(scope, badges, as_of, flags if flags is not None else set())
    if isinstance(events, EventStream) and all(
        e.scope_key == scope and e.created_at_utc <= as_of for e in events
    ):
        stream = events
    else:
        stream = EventStream(e for e in events if e.scope_key == scope and e.created_at_utc <= as_of)
    by_team = defaultdict(list)
    by_month = defaultdict(list)
    shifts = {}
    for revision in ordered:
        row = revision.evaluation
        if row.scope_key != scope:
            raise ValueError("SCOPE_MISMATCH")
        if row.policy_id != policy.policy_id or row.policy_sha != policy.semantic_sha:
            raise ValueError("RECOGNITION_POLICY_INVALID")
        key = row.team, row.shift_id
        if key in shifts:
            raise ValueError("DUPLICATE_TEAM_SHIFT")
        shift = _Shift(revision, _completions(revision, stream))
        if shift.completions is None:
            ledger.flags.add(_MISSING)
        shifts[key] = shift
        by_team[row.team].append(shift)
        by_month[revision.production_day.isoformat()[:7]].append(shift)
        _individual(ledger, shift, stream, minimum)
    _revoked_unlocks(ledger, stream, shifts)
    for team, series in by_team.items():
        _streaks(ledger, team, series, run, floor)
    for month, members in by_month.items():
        _champion(ledger, month, members, closed_months)
    # A winner transition always revokes the previous winner before issuing the replacement.
    return sorted(ledger.pending.values(), key=lambda b: (not b.revoked, b.dedupe_key))
