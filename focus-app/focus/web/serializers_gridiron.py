"""Read-only responses from a published season. Never execute a weekly worker here."""

from focus.web.api_gridiron import card_modules, read_models
from focus.web.envelope import ApiError, envelope, reason

_GAMES = frozenset(
    {"get_gridiron_schedule", "get_gridiron_standings", "get_gridiron_game", "list_gridiron_plays"}
)
_CARDS = frozenset({"get_gridiron_me", "get_gridiron_player_card"})
_NEED_WEEK = frozenset({"get_gridiron_team_card", "get_gridiron_receipts", "get_gridiron_standings"})


def week_block(week, revision=None):
    if week is None:
        return None
    return {
        "number": week.number,
        "iso_week": week.iso_week,
        "phase": week.phase,
        "state": week.state,
        "rating_revision": revision or week.revision or None,
    }


def context(ctx, reader):
    league, season = reader.league, reader.season
    scope = ctx.identity.scope
    default = next((f.id for f in reader.franchises if f.focus_team in scope.teams), None)
    return {
        "data": {
            "league": {
                "id": league.id,
                "code": league.code,
                "title": league.title,
                "mode": league.mode,
                "timezone": league.timezone,
            },
            "season": {
                "id": season.id,
                "code": season.code,
                "title": reader.season_title,
                "regular_weeks": season.regular_weeks,
                "playoff_slots": season.playoff_franchises,
            },
            "weeks": [week_block(w) for w in reader.weeks],
            "franchises": [
                {
                    "id": f.id,
                    "code": f.code,
                    "name": f.display_name,
                    "short_name": f.short_name,
                    "color": f.color_hex,
                    "ink": f.ink_hex,
                }
                for f in reader.franchises
            ],
            "week_count": len(reader.weeks),
            "franchise_count": len(reader.franchises),
            "default_franchise_id": default or next((f.id for f in reader.franchises), None),
            "gates": {
                "player_cards": card_modules()[0].player_card_gate(reader.gate_context) is None,
                "individual_leaderboard": reader.public_individual_leaderboards
                and reader.policy.individual_leaderboard_enabled,
            },
        }
    }


def response(ctx, reader, result, week=None):
    cards, _, _ = card_modules()
    available = reader is not None and reader.available
    fallback_mode = "FIXTURE" if ctx.settings.mode == "fixture" else "LIVE_TEAM"
    data = result["data"]
    if available and result.get("week_number") is not None:
        week = reader.week(result["week_number"])
    revision = result.get("week_revision") or (data.get("week") or {}).get("rating_revision")
    payload = {
        **data,
        **cards.GAME_ONLY,
        "league_mode": reader.league.mode if available else fallback_mode,
        "policy_status": reader.policy_status if available else "DEMONSTRATION",
        "week": week_block(week, revision),
    }
    document = envelope(
        ctx,
        payload,
        status=result.get("status", "ready"),
        reasons=result.get("reasons", ()),
        policy_id=reader.season.policy_id
        if available
        else "GPO-" + ctx.services.policies.gridiron.content_sha,
        next_cursor=result.get("next_cursor"),
        as_of_utc=ctx.services.clock.now(),
    )
    if reader is not None:
        cards._guard_words(document, {word.casefold() for word in reader.policy.forbidden_terms})
    return document


def _blocked(code):
    messages = {
        "GRIDIRON_LIVE_NOT_CONFIRMED": (
            "The live league is not confirmed.",
            "Use the operational workspace.",
        ),
        "GRIDIRON_DISABLED": ("The league is disabled.", "Use the operational workspace."),
        "PLAYER_CARDS_DISABLED": ("Individual cards are disabled.", "Open the team summary."),
        "INDIVIDUAL_LEADERBOARD_DISABLED": ("Individual rankings are disabled.", "Use team standings."),
    }
    return {"data": {}, "status": "blocked", "reasons": [reason(code, *messages[code])]}


def serialize(ctx, op, params):
    from focus.web.api_gridiron import capabilities

    if not capabilities(ctx.settings, ctx.services.policies.gridiron)["enabled"]:
        return response(ctx, None, _blocked("GRIDIRON_LIVE_NOT_CONFIRMED"))
    season = params.get("season")
    reader = read_models(ctx.services, season if season and season.startswith("GSN-") else None)
    if season and (not reader.available or season not in (reader.season.id, reader.season.code)):
        raise ApiError("SEASON_NOT_FOUND", "Season not found.", 404)
    if not reader.available:
        return response(
            ctx,
            reader,
            {
                "data": {},
                "status": "unknown",
                "reasons": [
                    reason(
                        "WEEK_NOT_FROZEN",
                        "No published season is available.",
                        "Check the weekly publication.",
                    )
                ],
            },
        )
    cards, _, _ = card_modules()
    if gate := cards._league_gate(reader.gate_context):
        return response(ctx, reader, _blocked(gate))
    week = reader.week(params.get("week"))
    if week is None:
        raise ApiError("WEEK_NOT_FOUND", "Week not found.", 404)
    name = op.name
    if name in _CARDS and (gate := cards.player_card_gate(reader.gate_context)):
        result = _blocked(gate)
    elif name == "get_gridiron_leaders" and not (
        reader.public_individual_leaderboards and reader.policy.individual_leaderboard_enabled
    ):
        result = _blocked("INDIVIDUAL_LEADERBOARD_DISABLED")
    elif name in _NEED_WEEK and not week.current_rating_run_id:
        result = {
            "data": {},
            "status": "unknown",
            "reasons": [
                reason(
                    "WEEK_NOT_FROZEN",
                    "This week has no published ratings.",
                    "Check after the evidence cutoff.",
                    {"cutoff_utc": week.cutoff_utc},
                )
            ],
        }
    elif name == "get_gridiron_context":
        result = context(ctx, reader)
    elif name in _GAMES:
        from focus.web import gridiron_games

        result = gridiron_games.serialize(ctx, op, params, reader)
    else:
        from focus.web import gridiron_cards

        result = gridiron_cards.serialize(ctx, op, params, reader)
    return response(ctx, reader, result, week)
