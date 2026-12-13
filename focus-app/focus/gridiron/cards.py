"""Read approved fields of already stored league rows. No rating or simulation work."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from hmac import compare_digest
from urllib.parse import urlencode

from focus.gridiron.contracts import (
    Enrollment,
    Franchise,
    GateContext,
    LeagueMode,
    Player,
    PlayerKind,
    PlayerStatus,
    RatingRunResult,
    RatingStatus,
    RosterEntry,
    Season,
    WeekWindow,
)
from focus.gridiron.roster import active_in, effective_decision
from focus.performance import score as canonical

GAME_ONLY = {"authority": "GAME_ONLY", "official_employment_grade": False}


@dataclass(frozen=True, slots=True)
class CardCaller:
    """Bound by the host to an authenticated subject with a read grant in scope."""

    scope: str
    teams: frozenset[str] = frozenset()
    lead_teams: frozenset[str] = frozenset()
    person_token: bytes | None = field(default=None, repr=False)
    broad: bool = False


@dataclass(frozen=True, slots=True)
class CardReader:
    """One pre-scoped season read. The head is authoritative even during a new freeze.

    A single frozen revision per week in a standalone fixture needs no head
    map. A database reader supplies explicit heads, including an empty tuple
    for a season with no published weeks. LIVE_TEAM supplies only avatars.
    """

    context: GateContext
    season: Season
    roster: tuple[RosterEntry, ...]
    players: tuple[Player, ...] = field(repr=False)
    enrollments: tuple[Enrollment, ...] = field(repr=False)
    franchises: tuple[Franchise, ...]
    weeks: tuple[WeekWindow, ...]
    history: tuple[RatingRunResult, ...] = field(repr=False)
    caller: CardCaller
    policy_status: str = "DEMONSTRATION"
    approval_ref: str | None = None
    heads: tuple[tuple[str, str], ...] | None = None
    created: tuple[tuple[str, datetime], ...] = ()


def _league_gate(context: GateContext) -> str | None:
    config, policy = context.settings, context.policy
    if config.gridiron_enabled is not True or policy.enabled is not True:
        return "GRIDIRON_DISABLED"
    if config.mode == "live" and not policy.live_confirmed:
        return "GRIDIRON_LIVE_NOT_CONFIRMED"
    if config.mode == "fixture" and context.league.mode == LeagueMode.FIXTURE:
        return None
    if config.mode == "live" and context.league.mode == LeagueMode.LIVE_TEAM:
        return None
    return (
        "PLAYER_CARDS_DISABLED"
        if context.league.mode == LeagueMode.LIVE_PERSONAL
        else "GRIDIRON_DISABLED"
    )


def player_card_gate(context: GateContext) -> str | None:
    """League gate only. Never request a person token or a web identity key here."""
    if reason := _league_gate(context):
        return reason
    policy = context.policy
    if (
        context.league.mode == LeagueMode.FIXTURE
        and context.settings.mode == "fixture"
        and policy.player_cards_fixture_synthetic_enabled is True
        and (policy.player_cards_enabled is False or policy.player_cards_confirmed)
        and policy.player_cards_opt_in_required is True
        and policy.player_cards_visibility == "SELF_AND_OWN_TEAM_LEADS"
    ):
        return None
    # OD-19 remains open. Relabeling a switch alone cannot authorize personal leagues.
    return "PLAYER_CARDS_DISABLED"


def _scope(repo, caller, missing):
    league, policy = repo.context.league, repo.context.policy
    if (
        repo.caller != caller
        or not caller.scope
        or caller.scope != league.scope
        or repo.season.league_id != league.id
        or repo.season.policy_id != policy.policy_id
        or getattr(repo.context.settings, "scope_key", league.scope) != league.scope
    ):
        raise LookupError(missing)


def _week(repo, number):
    if type(number) is not int:
        raise ValueError("INVALID_PARAMETER")
    for item in repo.weeks:
        if item.number == number and item.season_id == repo.season.id:
            return item
    raise LookupError("WEEK_NOT_FOUND")


def _lineage(repo, week):
    """Return only the selected head's published chain. Never choose a head by clock."""
    runs = {run.id: run for run in repo.history if run.week_id == week.id and run.outcome == "FROZEN"}
    if repo.heads is None:
        if len(runs) != 1:
            return ()
        head = next(iter(runs))
    else:
        head = dict(repo.heads).get(week.id)
    lineage = []
    while head:
        run = runs.pop(head, None)
        if not run or (lineage and run.revision != lineage[-1].revision - 1):
            return ()
        lineage.append(run)
        head = run.supersedes
    if lineage and lineage[-1].revision != 1:
        return ()
    return tuple(lineage)


def _guard_words(value, forbidden):
    if isinstance(value, dict):
        for key, item in value.items():
            if key != "official_employment_grade":
                _guard_words(key, forbidden)
            _guard_words(item, forbidden)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _guard_words(item, forbidden)
    elif isinstance(value, str):
        text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", value)
        if not forbidden.isdisjoint(re.split(r"[^a-z0-9]+", text.lower())):
            raise ValueError("GRIDIRON_VOCABULARY")


def _response(repo, result_status, reasons=(), *, week=None, run=None, **payload):
    approved = repo.policy_status == "APPROVED" and repo.approval_ref and repo.approval_ref.strip()
    data = {
        **GAME_ONLY,
        "league_mode": repo.context.league.mode,
        "policy_status": "APPROVED" if approved else "DEMONSTRATION",
        **payload,
    }
    if week:
        data["week"] = {
            "number": week.number,
            "iso_week": week.iso_week,
            "phase": week.phase,
            "rating_revision": run.revision if run else None,
        }
    result = {
        "status": result_status,
        "policy_id": repo.season.policy_id,
        "data": data,
        "reasons": list(reasons),
    }
    _guard_words(result, {word.casefold() for word in repo.context.policy.forbidden_terms})
    return result


def _display(value, places=6):
    return str(canonical.round_half_up(value, places)) if value is not None else None


def _attributes(run, subject, attributes):
    units = {m.code: m.unit for m in run.measures if m.subject_id == subject}
    return [
        {
            "code": attr.code,
            "name": attr.code.replace("_", " ").title(),
            "measure": attr.measure,
            "status": attr.status,
            "weight": _display(attr.weight, 5),
            "raw": _display(attr.raw),
            "sample": _display(attr.sample),
            "sample_unit": units.get(attr.measure),
            "prior": _display(attr.prior, 1),
            "rating": _display(attr.rating, 1),
            "reason": attr.reason,
        }
        for attr in sorted(attributes, key=lambda a: a.code)
    ]


def _through(repo, week, selected):
    for item in sorted(repo.weeks, key=lambda w: w.number):
        if item.season_id == repo.season.id and item.number <= week.number:
            if item.id == week.id:
                yield item, selected
            elif versions := _lineage(repo, item):
                yield item, versions[0]


def _franchises(repo):
    return {fr.id: fr for fr in repo.franchises if fr.league_id == repo.context.league.id}


def _opted_in(repo, player_id, week):
    rows = (
        row
        for row in repo.enrollments
        if row.player_id == player_id and row.season_id == week.season_id
    )
    return effective_decision(rows, week.cutoff_utc) == "OPT_IN"


def _aliases(repo, franchise_id, week):
    players = {p.id: p for p in repo.players if p.league_id == repo.context.league.id}
    synthetic = player_card_gate(repo.context) is None
    roster = []
    for entry in repo.roster:
        if entry.franchise_id != franchise_id or not active_in(entry, week.season_id, week.number):
            continue
        player = players.get(entry.player_id)
        if not player or not (
            player.kind == PlayerKind.AVATAR
            or (
                synthetic
                and player.kind == PlayerKind.SYNTHETIC_PERSON
                and _opted_in(repo, player.id, week)
            )
        ):
            continue
        roster.append({"alias": player.alias, "position": entry.position, "kind": player.kind})
    return sorted(roster, key=lambda row: (row["kind"], row["position"], row["alias"]))


def _summary(row):
    known = row.status != RatingStatus.UNKNOWN
    return {
        "status": row.status,
        "overall": _display(row.overall, 1) if known else None,
        "offense": _display(row.offense, 1) if known else None,
        "defense": _display(row.defense, 1) if known else None,
    }


def team_card(repo: CardReader, franchise_id: str, week: int, *, revision: int | None = None) -> dict:
    _scope(repo, repo.caller, "FRANCHISE_NOT_FOUND")
    if reason := _league_gate(repo.context):
        return _response(repo, "blocked", [reason])
    franchise = _franchises(repo).get(franchise_id)
    if not franchise:
        raise LookupError("FRANCHISE_NOT_FOUND")
    target = _week(repo, week)
    lineage = _lineage(repo, target)
    if not lineage:
        return _response(repo, "unknown", ["WEEK_NOT_FROZEN"], week=target)
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("INVALID_PARAMETER")
    selected = next((r for r in lineage if revision is None or r.revision == revision), None)
    if not selected:
        raise LookupError("RATING_REVISION_NOT_FOUND")
    row = next((r for r in selected.franchises if r.franchise_id == franchise_id), None)
    if not row:
        raise LookupError("FRANCHISE_NOT_FOUND")
    caller = repo.caller
    detail = caller.broad or franchise.focus_team in caller.teams | caller.lead_teams
    reasons = list(row.reasons)
    attributes = receipts = None
    if detail:
        if row.status != RatingStatus.UNKNOWN:
            attributes = _attributes(selected, franchise_id, row.attributes)
        query = urlencode({"week": week, "revision": selected.revision})
        receipts = f"/api/v1/gridiron/franchises/{franchise_id}/receipts?{query}"
    else:
        reasons.append("DETAIL_OUT_OF_SCOPE")
    created = dict(repo.created)
    return _response(
        repo,
        "unknown" if row.status == RatingStatus.UNKNOWN else "ready",
        reasons,
        week=target,
        run=selected,
        summary={
            **_summary(row),
            "canonical_status": row.canonical_status,
            "reasons": list(row.reasons),
        },
        history=[
            {"week": w.number, **_summary(item)}
            for w, run in _through(repo, target, selected)
            for item in run.franchises
            if item.franchise_id == franchise_id
        ],
        revisions=[
            {
                "revision": r.revision,
                "rating_run_id": r.id,
                "reason": r.reason,
                "created_at": created[r.id].isoformat() if r.id in created else None,
            }
            for r in reversed(lineage)
        ],
        roster=_aliases(repo, franchise_id, target),
        attributes=attributes,
        receipts_ref=receipts,
    )


def _entry(repo, player_id, week):
    matches = [
        item
        for item in repo.roster
        if item.player_id == player_id and active_in(item, week.season_id, week.number)
    ]
    return matches[0] if len(matches) == 1 else None


def _player_row(run, player_id, franchise_id):
    return next(
        (p for p in run.players if p.player_id == player_id and p.franchise_id == franchise_id), None
    )


def _player_history(repo, player_id, target, selected, own):
    teams = _franchises(repo)
    rows = []
    for week, run in _through(repo, target, selected):
        entry = _entry(repo, player_id, week)
        team = teams.get(entry.franchise_id) if entry else None
        if not team or (not own and team.focus_team not in repo.caller.lead_teams):
            continue
        if not _opted_in(repo, player_id, week):
            continue
        row = _player_row(run, player_id, team.id)
        if row and row.status != PlayerStatus.EXCLUDED:
            rows.append(
                {
                    "week": week.number,
                    "status": row.status,
                    "overall": _display(row.overall, 1) if row.status == PlayerStatus.READY else None,
                }
            )
    return rows


def player_visibility(repo: CardReader, player_id: str, week: int, caller: CardCaller):
    """Check visibility before requesting any enrollment or private evidence."""
    _scope(repo, caller, "PLAYER_NOT_FOUND")
    if player_card_gate(repo.context):
        return None
    target = _week(repo, week)
    player = next(
        (
            p
            for p in repo.players
            if p.id == player_id
            and p.league_id == repo.context.league.id
            and p.kind == PlayerKind.SYNTHETIC_PERSON
        ),
        None,
    )
    if not player:
        raise LookupError("PLAYER_NOT_FOUND")
    entry = _entry(repo, player_id, target)
    team = _franchises(repo).get(entry.franchise_id) if entry else None
    own = (
        isinstance(caller.person_token, bytes)
        and len(caller.person_token) == 32
        and isinstance(player.token, bytes)
        and compare_digest(player.token, caller.person_token)
    )
    # P28-03. Neither enrollment nor missing evidence is revealed to another team.
    if not own and (not team or team.focus_team not in caller.lead_teams):
        raise LookupError("PLAYER_NOT_FOUND")
    return player, team, own


def player_access(repo: CardReader, player_id: str, week: int, caller: CardCaller):
    """Limit enrollment checks to the caller's visible player and week."""
    visible = player_visibility(repo, player_id, week, caller)
    if not visible or not visible[1] or not _opted_in(repo, player_id, _week(repo, week)):
        return None
    return visible


def player_card(repo: CardReader, player_id: str, week: int, caller: CardCaller) -> dict:
    _scope(repo, caller, "PLAYER_NOT_FOUND")
    if reason := player_card_gate(repo.context):
        return _response(repo, "blocked", [reason])
    target = _week(repo, week)
    access = player_access(repo, player_id, week, caller)
    if not access:
        return _response(repo, "blocked", ["NOT_ENROLLED"], week=target)
    player, team, own = access
    versions = _lineage(repo, target)
    if not versions:
        return _response(repo, "unknown", ["WEEK_NOT_FROZEN"], week=target)
    run = versions[0]
    row = _player_row(run, player_id, team.id)
    if not row:
        return _response(repo, "unknown", ["INPUT_PURGED"], week=target, run=run)
    if row.status == PlayerStatus.EXCLUDED:
        return _response(repo, "blocked", ["NOT_ENROLLED"], week=target, run=run)
    ready = row.status == PlayerStatus.READY
    return _response(
        repo,
        "unknown" if row.status == PlayerStatus.UNKNOWN else "ready",
        row.reasons,
        week=target,
        run=run,
        alias=player.alias,
        status=row.status,
        overall=_display(row.overall, 1) if ready else None,
        attributes=_attributes(run, player_id, row.attributes) if ready else None,
        fits=[
            {"position": item.position, "fit": _display(item.fit, 1)}
            for item in sorted(
                (f for f in run.fits if f.player_id == player_id), key=lambda f: f.position
            )
        ]
        if ready
        else [],
        history=_player_history(repo, player_id, target, run, own),
    )
