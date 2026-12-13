"""Visibility first, then a bounded projection of a single published card."""

from dataclasses import replace
from decimal import Decimal

from focus.data import gridiron_card_reads as reads
from focus.data.gridiron_game_reads import lineup
from focus.ids import PersonKey
from focus.web.api_gridiron import card_modules
from focus.web.envelope import ApiError, reason

_MESSAGES = {
    "PLAYER_CARDS_DISABLED": ("Individual cards are disabled.", "Open a team summary."),
    "NOT_ENROLLED": ("No active player enrollment.", "Use the team card for this week."),
    "DETAIL_OUT_OF_SCOPE": (
        "Details are restricted to the team's readers.",
        "Choose a team in your scope.",
    ),
    "INDIVIDUAL_LEADERBOARD_DISABLED": (
        "Individual rankings are disabled.",
        "Open the team standings.",
    ),
    "NO_PLANNED_WORK": (
        "No planned work this week — ratings carried forward.",
        "Compare with the prior week.",
    ),
    "INPUT_PURGED": ("Player evidence is no longer retained.", "Open the team summary."),
    "BELOW_MIN_SAMPLE": ("Not enough activity for a player rating.", "Review a later published week."),
    "DEFECT_FEED_NOT_CERTIFIED": (
        "The defect feed is not certified.",
        "Ask the producer to certify this week’s feed.",
    ),
    "SHIFTS_NOT_SCORED": (
        "Some shift results are unavailable.",
        "Check the team's weekly evidence coverage.",
    ),
    "RECONCILIATION_FAILED": (
        "The weekly evidence did not reconcile.",
        "Review the listed check with the evidence producer.",
    ),
    "WEEK_NOT_FROZEN": ("This week has no published ratings.", "Check after the evidence cutoff."),
}

# Formula descriptions are reference 12 §6. Weights and availability come from
# the stored, verified season policy. No weekly values are recalculated here.
_CATALOG = (
    ("PLAYBOOK", "PLAN_ADHERENCE", "Planned work done ÷ expected work, capped at 1."),
    (
        "DRIVE",
        "OUTPUT_ATTAINMENT",
        "Planned work done plus credited extra work, divided by expected work and capped at 1.",
    ),
    (
        "DISCIPLINE",
        "SEQUENCE_DISCIPLINE",
        "1 minus the share of expected minutes affected by sequence events, with the share capped at 1.",
    ),
    (
        "BALL_SECURITY",
        "FIRST_PASS_QUALITY",
        "1 minus defects traced to the team per verified completion, with the ratio capped at 1.",
    ),
    ("COMEBACK", "GATE_RECOVERY", "Behind-gate minutes earned ÷ behind-gate minutes expected."),
    ("SPEED", "LABOR_EFFICIENCY", "Labor efficiency is not adopted."),
    ("PLAYMAKING", "FLOW_IMPACT", "Flow weighting is not adopted."),
    ("TEAMWORK", "CREW_SUPPORT", "No verified source of support attribution."),
)


def _catalog(policy):
    result = []
    for code, measure, formula in _CATALOG:
        unavailable = policy.attributes_unavailable.get(code)
        result.append(
            {
                "code": code,
                "name": code.replace("_", " ").title(),
                "measure": measure,
                "formula": formula,
                "weight": str(policy.attributes_weights_overall.get(code, 0)),
                "unit_weights": {
                    "offense": str(policy.units_offense.get(code, 0)),
                    "defense": str(policy.units_defense.get(code, 0)),
                },
                "availability": "UNAVAILABLE" if unavailable else "AVAILABLE",
                "reason": "UNAVAILABLE_" + unavailable.replace("-", "_") if unavailable else None,
            }
        )
    return result


def _reply(status, codes=(), *, data=None, revision=None, week=None):
    messages = []
    for code in codes:
        message, action = _MESSAGES.get(
            code.partition(":")[0],
            ("The weekly evidence is incomplete.", "Check the source for the selected week."),
        )
        facts = {"cutoff_utc": week.cutoff_utc} if code == "WEEK_NOT_FROZEN" else {}
        messages.append(reason(code, message, action, facts))
    return {"data": data or {}, "status": status, "reasons": messages, "week_revision": revision}


def _formatted(card, week):
    data = card["data"]
    for item in data.get("attributes") or ():
        current, prior = item["rating"], item["prior"]
        item["delta"] = str(Decimal(current) - Decimal(prior)) if current and prior else None
    return _reply(card["status"], card["reasons"], data=data, week=week)


def _caller(ctx, reader, cards, identity):
    scope = ctx.identity.scope
    token = None
    if (
        cards.player_card_gate(reader.gate_context) is None
        and ctx.settings.mode == "fixture"
        and ctx.identity.provider == "fixture"
        and ctx.identity.demo
        and scope.person
    ):
        # Resolve the trusted persona through the demo membership namespace.
        # No native identifier, key or token is ever passed to a serializer.
        native = scope.person
        if ctx.identity.persona == "gr-player" and native == "DEMO-R1-01":
            native = "DEMO-GR-RIV-01"
        if native.startswith("DEMO-GR-"):
            person = PersonKey(native, "fixture-demo").id
            token = identity.identity_token(b"TEST-GRIDIRON-IDENTITY", reader.scope, person)
    return cards.CardCaller(
        scope=ctx.scope_key,
        teams=scope.teams,
        broad=scope.all_teams,
        person_token=token,
        lead_teams=scope.teams if "team_lead" in ctx.identity.grants else frozenset(),
    )


def _repository(ctx, reader, cards, identity, week, *, team_card):
    caller = _caller(ctx, reader, cards, identity)
    weeks = tuple(w for w in reader.weeks if w.number <= week.number)
    return cards.CardReader(
        context=reader.gate_context,
        season=reader.season,
        roster=reader.roster if team_card else (),
        players=reader.aliases if team_card else (),
        enrollments=reader.enrollments
        if team_card and cards.player_card_gate(reader.gate_context) is None
        else (),
        franchises=reader.franchises,
        weeks=weeks,
        history=(),
        caller=caller,
        policy_status=reader.policy_status,
        approval_ref=reader.approval_ref,
        heads=tuple((w.id, w.current_rating_run_id) for w in weeks if w.current_rating_run_id),
    )


def _lineage(repo, reader, selected, **filters):
    heads = tuple(h for w in repo.weeks for h in reader.rating_runs(w))
    return replace(
        repo,
        history=reads.history(reader, heads, selected, **filters),
        created=tuple((h.id, h.created_at) for h in heads),
    )


def _team(reader, params, week, cards, repo, *, receipts):
    team = reader.franchise(params["franchise_id"])
    if not team:
        raise ApiError("FRANCHISE_NOT_FOUND", "Franchise not found.", 404)
    detail = repo.caller.broad or team.focus_team in repo.caller.teams
    revision = params.get("revision", week.revision)
    selected = next((h for h in reader.rating_runs(week) if h.revision == revision), None)
    if selected is None:
        raise ApiError("RATING_REVISION_NOT_FOUND", "Rating revision not found.", 404)
    if receipts:
        if not detail:
            return _reply("blocked", ["DETAIL_OUT_OF_SCOPE"], revision=revision)
        return _reply("ready", data=reads.receipts(reader, selected, team.id), revision=revision)
    repo = _lineage(repo, reader, selected, team=team, detail=detail)
    result = cards.team_card(repo, team.id, week.number, revision=revision)
    data = result["data"]
    if "roster" in data:
        # Roster aliases are public. Only a visible, enrolled synthetic person's
        # own caller or scoped lead gets a link to that private card.
        ids = {}
        if cards.player_card_gate(reader.gate_context) is None:
            lead = team.focus_team in repo.caller.lead_teams
            own = repo.caller.person_token
            if lead:
                ids = {p.alias: p.id for p in reader.aliases if p.kind == "SYNTHETIC_PERSON"}
            elif own:
                player = reader.synthetic_player(token=own)
                if player:
                    ids[player.alias] = player.id
        for entry in data["roster"]:
            entry["player_id"] = ids.get(entry["alias"])
        data["lineup"] = lineup(reader, team.id, week.number, selected.id)
    return _formatted(result, week)


def _player(reader, params, week, cards, repo, *, me):
    caller = repo.caller
    if me:
        player = reader.synthetic_player(token=caller.person_token) if caller.person_token else None
        if not player:
            return _reply("blocked", ["NOT_ENROLLED"])
    else:
        player = reader.synthetic_player(params["player_id"])
        if not player:
            raise LookupError("PLAYER_NOT_FOUND")
    pid = player.id
    repo = replace(
        repo, players=(player,), roster=tuple(e for e in reader.roster if e.player_id == pid)
    )
    cards.player_visibility(repo, pid, week.number, caller)
    repo = replace(repo, enrollments=reader.enrollment_for(pid))
    access = cards.player_access(repo, pid, week.number, caller)
    if not access:
        return _reply("blocked", ["NOT_ENROLLED"])
    if not week.current_rating_run_id:
        return _reply("unknown", ["WEEK_NOT_FROZEN"], week=week)
    player, team, _ = access
    current = reader.rating_runs(week)[-1]
    allowed = {current.id: (pid, team.id)}
    if not me:
        for prior in repo.weeks:
            if not prior.current_rating_run_id or prior.number >= week.number:
                continue
            try:
                permission = cards.player_access(repo, pid, prior.number, caller)
            except LookupError:
                continue  # A transfer does not authorize the previous team's history.
            if permission:
                allowed[prior.current_rating_run_id] = pid, permission[1].id
    repo = _lineage(repo, reader, current, person=allowed, detail=not me)
    result = cards.player_card(repo, pid, week.number, caller)
    if result["status"] == "blocked":
        return _formatted(result, week)
    if me:
        return _reply(
            "ready",
            data={
                "player_id": pid,
                "alias": player.alias,
                "enrollment": "OPT_IN",
                "franchise_id": team.id,
            },
        )
    result["data"].update(player_id=pid, franchise_id=team.id)
    return _formatted(result, week)


def serialize(ctx, op, params, reader):
    cards, _, identity = card_modules()
    if op.name == "get_gridiron_attributes":
        return _reply("ready", data={"attributes": _catalog(reader.policy)})
    if op.name == "get_gridiron_leaders":
        return _reply("blocked", ["INDIVIDUAL_LEADERBOARD_DISABLED"])
    personal = op.name in {"get_gridiron_player_card", "get_gridiron_me"}
    if personal and (gate := cards.player_card_gate(reader.gate_context)):
        return _reply("blocked", [gate])
    week = reader.week(params.get("week"))
    if not week:
        raise ApiError("WEEK_NOT_FOUND", "Week not found.", 404)
    repo = _repository(
        ctx, reader, cards, identity, week, team_card=op.name == "get_gridiron_team_card"
    )
    try:
        if personal:
            return _player(reader, params, week, cards, repo, me=op.name == "get_gridiron_me")
        return _team(reader, params, week, cards, repo, receipts=op.name == "get_gridiron_receipts")
    except LookupError as error:
        if error.args == ("PLAYER_NOT_FOUND",):
            raise ApiError("PLAYER_NOT_FOUND", "Player not found.", 404) from None
        if error.args == ("FRANCHISE_NOT_FOUND",):
            raise ApiError("FRANCHISE_NOT_FOUND", "Franchise not found.", 404) from None
        raise
