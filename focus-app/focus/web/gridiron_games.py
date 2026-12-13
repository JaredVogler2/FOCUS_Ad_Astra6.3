"""League tables, fixture history and immutable game replays for the FOCUS shell."""

from collections import defaultdict

from focus.codec import content_sha256
from focus.data import gridiron_game_reads as reads
from focus.data.gridiron_card_reads import team_ratings
from focus.web.envelope import ApiError, reason
from focus.web.operations import page_limits
from focus.web.pagination import decode_cursor, encode_cursor
from focus.web.serializers_gridiron import week_block


def _unpublished(week):
    return reason(
        "WEEK_NOT_FROZEN",
        "This week has no published ratings.",
        "Check after the evidence cutoff.",
        {"cutoff_utc": week.cutoff_utc},
    )


def _ratings(reader, week):
    table = team_ratings(reader, week.current_rating_run_id)
    return [
        {
            **{k: row[k] for k in ("franchise_id", "status", "overall", "offense", "defense")},
            "rank": i if row["overall"] is not None else None,
        }
        for i, row in enumerate(table, 1)
    ]


def _standings(reader, week):
    rows = reads.standings(reader, week)
    # Corrections may reach a game's head before the standing projection
    # catches up. Compare immutable ids, never recalculate points or ranks.
    games = reads.games(reader, min(week.number, reader.season.regular_weeks))
    heads = [reads.current(fx) for fx in games]
    source = content_sha256(sorted((g["id"], g["revision"]) for g in heads if g))
    verified = (
        all(heads)
        and len(heads) == (len(reader.franchises) // 2) * min(week.number, reader.season.regular_weeks)
        and len(rows) == len(reader.franchises)
        and {r["franchise_id"] for r in rows} == {f.id for f in reader.franchises}
        and all(r["source_sha"] == source and r["standing_rank"] == i for i, r in enumerate(rows, 1))
    )
    data = {
        "through_week": week.number,
        "franchise_count": len(reader.franchises),
        "playoff_slots": reader.season.playoff_franchises,
        "tie_break": "League points, then point differential, then points for, then franchise code.",
        "source_sha": source if verified else None,
        "ratings": _ratings(reader, week),
        "rows": [],
        "seeds": [],
    }
    if not verified:
        return {
            "data": data,
            "status": "unknown",
            "reasons": [
                reason(
                    "STANDINGS_PENDING",
                    "Standings have not been confirmed for these games.",
                    "Check after the week's results have been published.",
                )
            ],
        }
    for row in rows:
        data["rows"].append(
            {
                **{
                    k: row[k]
                    for k in (
                        "franchise_id",
                        "played",
                        "wins",
                        "losses",
                        "ties",
                        "not_played",
                        "points_for",
                        "points_against",
                        "league_points",
                        "playoff_seed",
                    )
                },
                "rank": row["standing_rank"],
                "diff": row["points_for"] - row["points_against"],
                "win_pct": str(row["win_pct"]) if row["win_pct"] is not None else None,
            }
        )
        if row["playoff_seed"] is not None:
            data["seeds"].append(
                {"franchise_id": row["franchise_id"], "playoff_seed": row["playoff_seed"]}
            )
    return {"data": data}


def _fixture(fx, game, ratings):
    record = {
        "fixture_id": fx["id"],
        "week": fx["week"].number,
        "phase": fx["phase"],
        "slot": fx["slot"],
        "home": fx["home_franchise_id"],
        "away": fx["away_franchise_id"],
        "withheld": [],
        "neutral": {},
    }
    game = game or {}
    for key in (
        "outcome",
        "revision",
        "home_points",
        "away_points",
        "went_to_overtime",
        "tiebreak_rule",
        "play_count",
    ):
        record[key] = game.get(key)
    record["previous_revision"] = game["revision"] - 1 if game.get("supersedes") else None
    record["winner"] = game.get("winner_franchise_id")
    record["reason"] = game.get("reason_code")
    if not game:
        record["reason"] = "RESULT_PENDING" if fx["week"].current_rating_run_id else "WEEK_NOT_FROZEN"
        return record
    for team in (record["home"], record["away"]):
        status, reasons = ratings[game["rating_run_id"], team]
        if status == "UNKNOWN":
            record["withheld"].append(
                {
                    "franchise_id": team,
                    "reasons": reasons,
                    "next_action": "Review the team's week evidence before the next rating run.",
                }
            )
        record["neutral"][team] = status == "NEUTRAL"
    return record


def _schedule(reader, params):
    selected = reader.week(params.get("week"))
    end = selected.number if "week" in params else reader.weeks[-1].number
    games = reads.games(reader, end)
    ratings = reads.statuses(reader, (reads.current(fx) for fx in games))
    by_week = defaultdict(list)
    for fx in games:
        by_week[fx["week"].number].append(_fixture(fx, reads.current(fx), ratings))
    default = None
    weeks = []
    for week in reader.weeks:
        if week.number > end:
            break
        fixtures = by_week[week.number]
        played = [f for f in fixtures if f["outcome"] == "SIMULATED"]
        if played:
            default = played[0]["fixture_id"]
        weeks.append(
            {
                **week_block(week),
                "previous_rating_revision": week.revision - 1 if week.revision > 1 else None,
                "fixtures": fixtures,
                "fixture_count": len(fixtures),
                "played_count": len(played),
            }
        )
    data = {
        "weeks": weeks,
        "week_count": len(weeks),
        "franchise_count": len(reader.franchises),
        "fixture_count": len(games),
        "played_count": sum(w["played_count"] for w in weeks),
        "playoff_slots": reader.season.playoff_franchises,
        "default_fixture_id": default,
    }
    if not selected.current_rating_run_id:
        return {"data": data, "status": "unknown", "reasons": [_unpublished(selected)]}
    empty = not by_week[selected.number] if "week" in params else not games
    return {"data": data, "status": "empty" if empty else "ready"}


def _page(ctx, op, params, reader, fx, game):
    default, maximum = page_limits(ctx.services.policies.planning)
    limit = params.get("limit", default)
    if not 1 <= limit <= maximum:
        raise ApiError("INVALID_PARAMETER", "Choose a valid page size.", 400)
    filters = {"fixture_id": fx["id"], "revision": params.get("revision")}
    stamp = (reader.season.id, game["id"], game["revision"], game["play_log_sha"])
    after = 0
    if token := params.get("cursor"):
        (after,) = decode_cursor(ctx, op, filters, token, revision=stamp)
    page = reads.plays(reader, game, after, limit + 1)
    data = {"revision": game["revision"], "play_count": game["play_count"], "plays": page[:limit]}
    if game["play_count"] and len(page) != min(limit + 1, game["play_count"] - after):
        data["plays"] = []
        return {
            "data": data,
            "status": "unknown",
            "reasons": [
                reason(
                    "REPLAY_UNAVAILABLE",
                    "The stored play log is unavailable.",
                    "Use the game summary and box statistics.",
                )
            ],
        }
    cursor = None
    if len(page) > limit:
        cursor = encode_cursor(ctx, op, filters, stamp, [page[limit - 1]["number"]])
    return {"data": data, "next_cursor": cursor, "status": "ready" if page else "empty"}


def _detail(reader, fx, game):
    ratings = reads.statuses(reader, [game])
    lineups, box = reads.details(reader, fx, game)
    return {
        "data": {
            "result": _fixture(fx, game, ratings),
            "revisions": [
                {key: g[key] for key in ("revision", "rating_revision", "outcome")}
                for g in fx["versions"]
            ],
            "lineups": lineups,
            "box": box,
            "provenance": {
                **{
                    k: game[k]
                    for k in (
                        "engine_version",
                        "play_log_sha",
                        "lineup_sha",
                        "box_sha",
                        "rating_run_id",
                        "rating_revision",
                    )
                },
                "seed": str(game["seed"]) if game["seed"] is not None else None,
            },
        }
    }


def serialize(ctx, op, params, reader):
    if op.name == "get_gridiron_standings":
        return _standings(reader, reader.week(params.get("week")))
    if op.name == "get_gridiron_schedule":
        return _schedule(reader, params)
    matches = reads.games(reader, reader.weeks[-1].number, params["fixture_id"])
    if not matches:
        raise ApiError("FIXTURE_NOT_FOUND", "Fixture not found.", 404)
    (fx,) = matches
    week = fx["week"]
    if not week.current_rating_run_id:
        return {
            "data": {},
            "week_number": week.number,
            "status": "unknown",
            "reasons": [_unpublished(week)],
        }
    if "revision" in params:
        game = next((r for r in fx["versions"] if r["revision"] == params["revision"]), None)
        if not game:
            raise ApiError("FIXTURE_NOT_FOUND", "Game revision not found.", 404)
    else:
        game = reads.current(fx)
    if game is None:
        return {
            "data": {},
            "week_number": week.number,
            "status": "unknown",
            "reasons": [
                reason(
                    "RESULT_PENDING",
                    "This fixture has no result for the current ratings.",
                    "Check after the next game publication.",
                )
            ],
        }
    if op.name == "list_gridiron_plays":
        result = _page(ctx, op, params, reader, fx, game)
    else:
        result = _detail(reader, fx, game)
    if game["outcome"] == "RATING_UNKNOWN":
        result.update(
            status="unknown",
            reasons=[
                reason(
                    game["reason_code"],
                    "Not played — ratings withheld.",
                    "Review the affected team's week evidence.",
                )
            ],
        )
    return dict(result, week_number=week.number, week_revision=game["rating_revision"])
