"""Stored, team-scoped recognition reads (reference 11 §7.6).

The web caller resolves Scope before using these services. Recognition is a
list over authorized teams, never a personal grade. Lifetime XP and active
badges survive a change to the ISO week filter for activity and inflation.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from itertools import chain

from focus.analytics import points, progression
from focus.data.recognition_store import RecognitionStore
from focus.performance.score import policy_status
from focus.web.envelope import ApiError
from focus.web.security import Scope

READ_ROLES = frozenset({"web", "app", "evaluator"})


def recognition_policy(services):
    """Envelope metadata shared with the CLI. No new fields in §7.6 data."""
    policy = services.policies.grading
    return {
        "policy_id": policy.policy_id,
        "status": policy_status(policy),
        "notice": "Team recognition only. XP is never certification.",
    }


def _selection(scope, team, week):
    if not isinstance(scope, Scope) or not (scope.all_teams or scope.teams):
        raise ApiError("OUT_OF_SCOPE", "A team scope is required.", 403)
    if team is not None:
        if (
            not isinstance(team, str)
            or not team.isprintable()
            or not team.strip()
            or len(team.encode("utf-16le")) > 160
        ):
            raise ApiError("INVALID_PARAMETER", "Invalid team.", 400)
        if not scope.all_teams and team not in scope.teams:
            raise ApiError("OUT_OF_SCOPE", "Team outside your scope.", 403)
        teams = (team,)
    else:
        teams = None if scope.all_teams else tuple(sorted(scope.teams))
    if week is not None:
        try:
            if not isinstance(week, str) or not re.fullmatch(r"[0-9]{4}-W[0-9]{2}", week):
                raise ValueError
            date.fromisocalendar(int(week[:4]), int(week[6:]), 1)
        except ValueError:
            raise ApiError("INVALID_PARAMETER", "Use a valid ISO week such as 2026-W44.", 400) from None
    return teams


def _read(services, scope, team, week, *, totals):
    cfg = services.settings
    if cfg.role not in READ_ROLES:
        raise ApiError("ROLE_MISMATCH", "Recognition reader role required.", 403)
    teams = _selection(scope, team, week)
    store = RecognitionStore(services.repositories.plans.store, role=cfg.role)
    if totals:
        result = store.snapshot(cfg.scope_key, teams=teams)
        rows = chain(result.events, result.badges)
        if teams is not None and not result.xp.keys() <= set(teams):
            raise ApiError("OUT_OF_SCOPE", "Team outside your scope.", 403)
    else:
        result = store.events(cfg.scope_key, teams=teams)
        rows = result
    allowed = None if teams is None else frozenset(teams)
    if any(
        row.scope_key != cfg.scope_key or (allowed is not None and row.team not in allowed)
        for row in rows
    ):
        raise ApiError("OUT_OF_SCOPE", "Team outside your scope.", 403)
    return result


def _events(records, week):
    selected = (r for r in records if week is None or progression.award_week(r) == week)
    return [
        {
            "type": e.event_type,
            "team": e.team,
            "value": e.value,
            "units": e.earning_unit_ids,
            "created_at": e.created_at_utc,
            "revision": e.revision,
        }
        for e in sorted(
            selected, key=lambda r: (r.created_at_utc, r.recognition_event_id), reverse=True
        )
    ]


def get_recognition(services, scope, *, team=None, week=None):
    """Historical stream, including reversals. Always show the actual stored values."""
    records = _read(services, scope, team, week, totals=False)
    return {"events": _events(records, week)}


def arena_recognition(services, scope, *, team=None, week=None):
    """Recognition half of Arena. Standings come from canonical performance."""
    return {"recent_events": get_recognition(services, scope, team=team, week=week)["events"]}


def _badge(row):
    return {
        "badge": row.badge,
        "badge_award_id": row.badge_award_id,
        "period": row.period,
        "revision": row.revision,
        "awarded_at": row.awarded_at_utc,
        "earning_evaluation_ids": row.earning_evaluation_ids,
        "earning_event_ids": row.earning_event_ids,
    }


def _progression(services, snapshot, week):
    policy = services.policies.grading
    points.validate_recognition_policy(policy)
    if any(e.policy_id != policy.policy_id for e in snapshot.events):
        raise ApiError("POLICY_MISMATCH", "Recognition uses a different policy revision.", 409)
    badges = defaultdict(list)
    by_key = {r.dedupe_key: r for r in snapshot.events if r.event_type == "badge_earned"}
    for badge in progression.live_badges(snapshot.badges):
        mirror = by_key.get(badge.dedupe_key)
        if (
            mirror is None
            or mirror.team != badge.team
            or badge.team not in snapshot.xp
            or badge.badge_award_id not in mirror.evidence_refs
        ):
            raise ValueError("AWARD_EVIDENCE_MISSING")
        badges[badge.team].append(
            {
                **_badge(badge),
                "policy_id": mirror.policy_id,
                "units": mirror.earning_unit_ids,
            }
        )

    levels = {}
    rows = []
    for team, amount in sorted(snapshot.xp.items()):
        level = progression.team_level(amount, policy)
        levels[team] = level.into_level
        rows.append(
            {
                "team": team,
                "xp": level.xp,
                "level": level.level,
                "next_threshold": level.next_threshold,
                "badges": sorted(badges[team], key=lambda b: (b["badge"], b["period"], b["revision"])),
            }
        )
    alerts = progression.inflation_report(
        snapshot.events,
        snapshot.badges,
        policy,
        scope=services.settings.scope_key,
        week=week,
        include_below=True,
    )
    counts = [
        {"team": a.team, "week": a.week, "awards": a.awards, "threshold": a.threshold, "code": a.code}
        for a in sorted(alerts, key=lambda a: (a.week, a.team))
    ]
    return {"teams": rows, "inflation": {"awards_per_team_week": counts}}, levels


def get_progression(services, scope, *, team=None, week=None):
    """Exact totals verified against vTeamXp and current badges with earning lineage."""
    snapshot = _read(services, scope, team, week, totals=True)
    data, _ = _progression(services, snapshot, week)
    return data


def recognition_report(services, scope, *, team=None, week=None):
    """One consistent CLI read, including discovery of revoked badge revisions."""
    snapshot = _read(services, scope, team, week, totals=True)
    data, levels = _progression(services, snapshot, week)
    history = [
        {**_badge(b), "team": b.team, "revoked": b.revoked, "supersedes": b.supersedes}
        for b in sorted(snapshot.badges, key=lambda b: (b.team, b.badge, b.period, b.revision))
    ]
    return {
        "policy": recognition_policy(services),
        "week": week,
        "events": _events(snapshot.events, week),
        **data,
        "into_level": levels,
        "badge_history": history,
    }
