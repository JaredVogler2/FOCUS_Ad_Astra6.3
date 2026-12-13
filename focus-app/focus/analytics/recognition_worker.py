"""Replay the committed evaluation chain after scoring, never within its transaction."""

from calendar import monthrange
from collections import defaultdict
from dataclasses import replace
from datetime import date
from functools import lru_cache
from zoneinfo import ZoneInfo

from focus.analytics import progression
from focus.calendar import ShiftPolicy, parse_shift_id, shifts_between
from focus.codec import content_sha256
from focus.data import performance_store, publication_store
from focus.data.observation_store import Observations
from focus.data.sql import SqlError
from focus.performance import history
from focus.performance.context import plan_inputs
from focus.performance.evaluation import _sealed_history
from focus.performance.registry import load_registry
from focus.timebase import as_utc, to_minute


def _unreviewed(team, proof):
    """Only an attributed miss counts. An unreported cause cannot establish fault."""
    missed = {
        f["unit_id"] for f in proof["unit_facts"] if f["status"] == "MISSED" and not f["approved"]
    }
    reviewed = {
        cid
        for d in proof.get("decisions", ())
        if d["decision"] in {"APPROVED", "REJECTED"}
        for cid in d["claim_ids"]
    }
    return any(
        (claim["origin_team"] == team or claim.get("cause") == "SAME_TEAM_PREDECESSOR")
        and claim["claim_id"] not in reviewed
        and missed.intersection(claim["units"])
        for claim in proof.get("claims", ())
    )


def _at_cut(svc, known):
    """Resolve approved additions, including teams absent from the original plan."""
    scope = svc.settings.scope_key
    obs = Observations(svc.repositories.plans.store)
    events = _sealed_history(obs, scope, obs.latest_at(scope, known), known)
    return load_registry(svc, known).with_amendments(events.amendments), events


def _loader(svc):
    """Reuse one obligation registry per evidence cut and one expanded accepted plan."""
    from focus.analytics.recognition_inputs import prepare_inputs

    scope = svc.settings.scope_key
    zone = ZoneInfo(ShiftPolicy.from_policy(svc.policies.planning).timezone)
    plans = svc.repositories.plans

    @lru_cache(maxsize=1)
    def context(known):
        return _at_cut(svc, known)

    @lru_cache(maxsize=1)
    def accepted_inputs(pid):
        # Only these sealed inputs are independent of observation time.
        accepted = publication_store.accepted_plan(plans, scope, pid)
        return accepted.accepted_at.astimezone(zone).date(), *plan_inputs(svc, pid)

    @lru_cache(maxsize=1)
    def prepare(known, pid):
        registry, events = context(known)
        valuation, candidate, snapshot = accepted_inputs(pid)
        return valuation, prepare_inputs(registry, events, candidate, snapshot, known)

    def load(e):
        data = history.evidence(svc, e)
        if not data or "unit_facts" not in data:
            return progression.Revision(e, None, {}, None)
        if content_sha256(data) != e.evidence_sha:
            raise SqlError("INVALID_EVIDENCE")
        if e.goal_id is None:
            if e.components.Cp or data["unit_facts"]:
                raise SqlError("AWARD_EVIDENCE_MISSING")
            return progression.Revision(e, data, {}, None)
        registry, _ = context(e.knowledge_time_utc)
        goal = registry.goal_of_record(e.team, e.shift_id)
        if (
            not goal
            or goal.id != e.goal_id
            or goal.plan_id != data["shift"]["plan_of_record_id"]
            or e.goal_set_sha != content_sha256((goal, registry.amendments.get(goal.id, ())))
        ):
            raise SqlError("AWARD_EVIDENCE_MISSING")
        units = {u.id: u for u in registry.units_for(goal)}
        if set(units) != {u["unit_id"] for u in data["unit_facts"]}:
            raise SqlError("AWARD_EVIDENCE_MISSING")
        valuation, project = prepare(e.knowledge_time_utc, goal.plan_id)
        return progression.Revision(
            e, data, units, valuation, **project(goal), self_missed=_unreviewed(e.team, data)
        )

    return load


def _badge_inputs(revision):
    """Drop full proofs and unearned unit payloads after deriving the transition.

    Streaks and monthly awards need shift totals and exact earned lineage. Keep
    the complete eligibility and commitment sets, including any missed segment.
    """
    if revision.evidence is None:
        return revision
    earned = progression.verified_units(revision)
    return replace(
        revision,
        evidence={
            "shift": {"plan_of_record_id": revision.plan_id},
            "unit_facts": tuple(earned.values()),
        },
        units={uid: revision.units[uid] for uid in earned},
        unlocks={k: v for k, v in revision.unlocks.items() if k in earned},
    )


def _closed_months(svc, at, current):
    """Require the final overnight shift, every known obligation and complete decisions."""
    calendar = ShiftPolicy.from_policy(svc.policies.planning)
    zone = ZoneInfo(calendar.timezone)
    today = at.astimezone(zone).date()
    if not any(r.production_day.replace(day=1) < today.replace(day=1) for r in current):
        return set()
    expected = defaultdict(set)
    actual = defaultdict(set)
    registry, _ = _at_cut(svc, at)
    for g in registry.goals.values():
        if registry.is_of_record(g) and registry.units_for(g):
            day = parse_shift_id(g.shift_id)[1]
            goal_sha = content_sha256((g, registry.amendments.get(g.id, ())))
            expected[day.year, day.month].add((g.team, g.shift_id, g.id, goal_sha))
    missing = set()
    for revision in current:
        e = revision.evaluation
        day = revision.production_day
        key = (day.year, day.month)
        actual[key].add((e.team, e.shift_id, e.goal_id, e.goal_set_sha))
        if (
            e.status == "unknown"
            or not revision.evidence
            or e.cutoff_utc > at
            or e.knowledge_time_utc > at
            or "WINDOW_OPEN" in e.status_reasons
        ):
            missing.add(key)

    closed = set()
    for key, members in actual.items():
        if key in missing or not expected[key] <= members:
            continue
        year, month = key
        last = date(year, month, monthrange(year, month)[1])
        if today <= last:
            continue
        if any(s.end > to_minute(at) for s in shifts_between(last, last, calendar, svc.settings.site)):
            continue
        closed.add(f"{year:04d}-{month:02d}")
    return closed


def reconcile(svc, as_of):
    """Recover missing batches as well as the latest transition, in revision order."""
    from focus.analytics.badges import badge_awards
    from focus.data.recognition_store import RecognitionStore

    if svc.settings.role != "evaluator":
        raise SqlError("ROLE_MISMATCH")
    at = as_utc(as_of)
    scope = svc.settings.scope_key
    store = svc.repositories.plans.store
    policy = svc.policies.grading
    progression.validate_policy(policy)
    repository = RecognitionStore(store, role=svc.settings.role)
    snapshot = repository.snapshot(scope)
    if any(
        event.policy_id != policy.policy_id or event.created_at_utc > at for event in snapshot.events
    ):
        raise SqlError("RECOGNITION_CONTEXT_MISMATCH")
    stream = progression.EventStream(snapshot.events)
    pending = []
    current = []
    prior = {}
    heads = {}
    reasons = set()
    load = _loader(svc)
    for row in performance_store.revisions(store, scope, None, None, None, ascending=True):
        e = row.evaluation
        if e.knowledge_time_utc > at:
            raise SqlError("RECOGNITION_CONTEXT_MISMATCH")
        if e.policy_id != policy.policy_id or e.policy_sha != policy.semantic_sha:
            raise SqlError("RECOGNITION_POLICY_INVALID")
        new = load(e)
        previous = prior.get(e.series_key)
        committed = stream.last_revision.get((scope, e.series_key), 0)
        if new.evidence is None or (
            previous is not None and previous.evidence is None and committed < e.revision
        ):
            # Keep a broken chain out of every downstream decision. A badge
            # must never move ahead of a missing completion reversal.
            reasons.add("AWARD_EVIDENCE_MISSING")
            new = progression.Revision(e, None, {}, None)
        else:
            batch = progression.recognition_events(previous, new, stream, policy)
            pending.extend(batch)
            stream.extend(batch)
            new = _badge_inputs(new)
        if row.is_current:
            current.append(new)
            heads[e.series_key] = e.evaluation_id
            prior.pop(e.series_key, None)
        else:
            prior[e.series_key] = new
    if prior:
        raise SqlError("RECOGNITION_HISTORY_INCOMPLETE")
    badges = badge_awards(
        current,
        stream,
        snapshot.badges,
        policy,
        closed_months=_closed_months(svc, at, current),
        as_of=at,
        flags=reasons,
    )
    pending.extend(progression.badge_events(badges, stream, policy))
    # A new correction can commit while a large graph is being checked.
    appended = repository.append(
        scope, pending, badges, expected_version=snapshot.version, expected_heads=heads
    )
    return {
        "status": "COMPLETED",
        "events_appended": appended.events,
        "badges_appended": appended.badges,
        "reasons": sorted(reasons),
        "policy_status": progression_label(policy),
    }


def progression_label(policy):
    from focus.performance.score import policy_status

    return policy_status(policy)


def after_evaluation(svc, as_of):
    """An optional award write cannot roll back or conceal the grade already committed."""
    try:
        return reconcile(svc, as_of)
    except Exception as exc:  # noqa: BLE001 - supplementary failure boundary
        # Intentionally isolate this supplementary worker. Only bounded, known codes
        # may reach the public receipt, never SQL errors, credentials, or raw inputs.
        code = exc.code if isinstance(exc, SqlError) else str(exc) if type(exc) is ValueError else None
        if code not in {
            "AWARD_EVIDENCE_MISSING",
            "RECOGNITION_POLICY_INVALID",
            "HEAD_MOVED",
            "RECOGNITION_CONTEXT_MISMATCH",
            "RECOGNITION_HISTORY_INCOMPLETE",
            "REVISION_CONTENT_CONFLICT",
            "ROLE_MISMATCH",
        }:
            code = "RECOGNITION_UNAVAILABLE"
        return {"status": "RETRY", "events_appended": None, "badges_appended": None, "reasons": [code]}
