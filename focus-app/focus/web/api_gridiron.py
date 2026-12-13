"""Optional league operations. All authentication uses the main operation registry."""


def capabilities(settings, bundle):
    disabled = {"enabled": False, "player_cards": False}
    if not settings.gridiron_enabled:
        return disabled
    try:
        from focus.gridiron.policy import GridironPolicy
    except ModuleNotFoundError as error:
        if error.name in ("focus.gridiron", "focus.gridiron.policy"):
            return disabled
        raise
    policy = GridironPolicy.from_policy(bundle)
    fixture = settings.mode == "fixture"
    if not policy.enabled or not (fixture or policy.live_confirmed):
        return disabled
    return {
        "enabled": True,
        "player_cards": (
            policy.player_cards_fixture_synthetic_enabled
            if fixture
            else policy.player_cards_enabled and policy.player_cards_confirmed
        ),
    }


def card_modules():
    """Keep the optional package behind this single web import boundary."""
    from focus.gridiron import cards, contracts, identity

    return cards, contracts, identity


def read_models(services, season_id=None):
    from focus.data.read_models import GridironReadModels
    from focus.gridiron import contracts
    from focus.gridiron.policy import GridironPolicy

    return GridironReadModels(
        services,
        contracts=contracts,
        policy=GridironPolicy.from_policy(services.policies.gridiron),
        season_id=season_id,
    )


def with_league(services, registry):
    """Install optional GET operations in an app-local copy of the FOCUS registry."""
    from focus.web.operations import ALL_READERS, Operation, Registry
    from focus.web.schema import object_schema

    if not services.settings.gridiron_enabled:
        return registry
    try:
        from focus.gridiron.policy import GridironPolicy
    except ModuleNotFoundError as exc:
        if exc.name in ("focus.gridiron", "focus.gridiron.policy"):
            return registry
        raise
    if not GridironPolicy.from_policy(services.policies.gridiron).enabled:
        return registry
    result = Registry(registry)
    shared = "League Season Policy vLeagueWeek Franchise SeasonFranchise RatingRun"
    ratings = "FranchiseRating vCurrentFranchiseRating FranchiseAttribute MeasureReceipt FeedReceipt"
    players = "Player RosterEntry Enrollment FranchiseAttribute PlayerRating PlayerAttribute PlayerPositionFit"
    number = {"type": "integer", "minimum": 1, "maximum": 2147483647}
    inputs = {
        "limit": {"type": "integer", "minimum": 1, "maximum": 500},
        "cursor": {"type": "string", "minLength": 1, "maxLength": 2048},
        "week": number,
        "revision": number,
        "season": {"type": "string", "maxLength": 80, "minLength": 1},
    }
    ids = {"fixture_id": "GFX", "franchise_id": "GFR", "player_id": "GPL"}
    common = {
        "authority": {"const": "GAME_ONLY"},
        "official_employment_grade": {"const": False},
        "league_mode": {"type": "string"},
        "policy_status": {"type": "string"},
        "week": {
            "type": ["object", "null"],
            "properties": {
                "number": number,
                "phase": {"type": "string"},
                "iso_week": {"type": "string"},
                "rating_revision": {"type": ["integer", "null"]},
                "state": {"type": "string"},
            },
        },
    }
    arrays = {
        "weeks",
        "franchises",
        "rows",
        "ratings",
        "seeds",
        "revisions",
        "box",
        "plays",
        "attributes",
        "history",
        "feeds",
        "measures",
        "fits",
        "roster",
        "aliases",
        "awards",
        "catalog",
        "lineup",
        "reasons",
    }
    numbers = {
        "through_week",
        "week_count",
        "franchise_count",
        "fixture_count",
        "played_count",
        "playoff_slots",
        "revision",
        "play_count",
    }
    strings = {
        "default_franchise_id",
        "franchise_id",
        "receipts_ref",
        "source_sha",
        "default_fixture_id",
        "player_id",
        "alias",
        "overall",
        "status",
        "enrollment",
        "policy_id",
    }

    def add(name, path, query, extra, fields):
        path_keys = {
            key: {"type": "string", "pattern": rf"^{prefix}-[0-9a-f]{{64}}$"}
            for key, prefix in ids.items()
            if "{" + key + "}" in path
        }

        def field(key):
            if key in arrays:
                return {"type": ["array", "null"], "items": {}}
            if key in numbers:
                return {"type": ["integer", "null"]}
            if key in strings:
                return {"type": ["string", "null"]}
            return {}

        sources = dict.fromkeys((shared + " " + extra).split())
        result.register(
            Operation(
                name="list_gridiron_plays" if name == "plays" else "get_gridiron_" + name,
                method="GET",
                path="/gridiron/" + path,
                grants=ALL_READERS,
                read_only=True,
                path_schema=object_schema(path_keys, path_keys),
                query_schema=object_schema({k: inputs[k] for k in query.split()}),
                body_schema=None,
                data_schema=object_schema(common | {key: field(key) for key in fields.split()}, common),
                read_models=tuple("gridiron." + n for n in sources),
                tags=("Gridiron",),
                mcp_tool=False,
                mcp_resource=None,
                success_status=200,
                handler="focus.web.api.read_gridiron",
            )
        )

    add(
        "context",
        "context",
        "",
        "",
        "league season gates weeks franchises default_franchise_id week_count franchise_count",
    )
    add(
        "standings",
        "standings",
        "week",
        "StandingRow vCurrentFranchiseRating FranchiseRating Fixture GameResult",
        "rows through_week source_sha ratings seeds playoff_slots tie_break franchise_count awards",
    )
    add(
        "schedule",
        "schedule",
        "season week",
        "Fixture GameResult vCurrentGameResult FranchiseRating vCurrentFranchiseRating",
        "weeks franchise_count week_count fixture_count played_count playoff_slots default_fixture_id",
    )
    add(
        "game",
        "games/{fixture_id}",
        "revision",
        "Fixture GameResult vCurrentGameResult FranchiseRating vCurrentFranchiseRating LineupSlot Player BoxStat",
        "result revisions lineups box provenance",
    )
    add(
        "plays",
        "games/{fixture_id}/plays",
        "limit cursor revision",
        "Fixture GameResult Play",
        "plays revision play_count",
    )
    add(
        "team_card",
        "franchises/{franchise_id}",
        "week revision",
        ratings + " Fixture GameResult LineupSlot Player RosterEntry Enrollment",
        "summary attributes receipts_ref history revisions roster aliases provenance franchise lineup",
    )
    add(
        "receipts",
        "franchises/{franchise_id}/receipts",
        "week revision",
        ratings,
        "feeds measures reconciliation revisions provenance",
    )
    add(
        "player_card",
        "players/{player_id}",
        "week",
        players,
        "player_id player alias status overall attributes fits history franchise_id reasons",
    )
    add(
        "me",
        "me",
        "",
        "Player RosterEntry Enrollment PlayerRating",
        "player_id alias enrollment franchise_id",
    )
    add("leaders", "leaders", "week", "Player BoxStat", "rows")
    add("attributes", "attributes", "", "Policy", "attributes catalog")
    return result


def dispatch(ctx, op, params):
    from focus.web.serializers_gridiron import serialize

    return serialize(ctx, op, params)
