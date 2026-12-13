"""Read-only fixture and SQL projections for an already authorized Gridiron season.

A game revision selects its own immutable child groups. Calendar and standings
reads never touch a play log, player evidence or fit ratings.
"""

from collections import defaultdict

from focus.codec import strict_loads
from focus.data.gridiron_fixture import unpack
from focus.data.gridiron_games import _BOX, _HEADER, _PLAY, _SLOT, _names
from focus.data.gridiron_weeks import _natural_id
from focus.data.sql import SqlError

_FIXTURE = {
    "FixtureId": "id",
    "WeekId": "week_id",
    "Slot": "slot",
    "Phase": "phase",
    "HomeFranchiseId": "home_franchise_id",
    "AwayFranchiseId": "away_franchise_id",
}
_STANDING = {
    "FranchiseId": "franchise_id",
    "Played": "played",
    "Wins": "wins",
    "Losses": "losses",
    "Ties": "ties",
    "NotPlayed": "not_played",
    "PointsFor": "points_for",
    "PointsAgainst": "points_against",
    "LeaguePoints": "league_points",
    "WinPct": "win_pct",
    "StandingRank": "standing_rank",
    "PlayoffSeed": "playoff_seed",
    "SourceSha": "source_sha",
}
_PUBLIC_SLOTS = {k: v for k, v in _SLOT.items() if v not in ("selection_rank", "fit")}
_PUBLIC_PLAYS = {
    k: v for k, v in _PLAY.items() if v not in ("defense", "scoring_franchise", "play_sha")
}
_SLOT_ORDER = ("QB", "RB", "WR", "TE", "OL", "DL", "LB", "DB", "K", "P")


def _check(ok):
    if not ok:
        raise SqlError("GRIDIRON_READ_MODEL_INVALID")


def _sql(reader, statement, args):
    with reader.store.transaction() as cur:
        cur.execute(statement, args)
        return cur.fetchall()


def _table(reader, name):
    return reader.store.resolve("gridiron." + name)


def _headers(reader, through_week, fixture_id):
    """No later weeks, and never an unscoped game id from a request."""
    season_id = reader.season.id
    if reader.state is not None:
        state = reader.state
        by_fixture = defaultdict(list)
        for row in state.get("GameResult", {}).values():
            by_fixture[row["fixture_id"]].append(row)
        for fx in state.get("Fixture", {}).values():
            if fx["season_id"] != season_id or fx["week_number"] > through_week:
                continue
            if fixture_id and fx["id"] != fixture_id:
                continue
            games = by_fixture[fx["id"]]
            if not games:
                yield fx, None
            for row in games:
                values = row["values"]
                _check(all(values[k] == row[k] for k in ("id", "rating_run_id", "revision")))
                run = state["RatingRun"][row["rating_run_id"]]
                _check(run["week_id"] == fx["week_id"] and run["outcome"] == "FROZEN")
                yield fx, dict(values, rating_revision=run["revision"])
        return
    statement = f"""
        SELECT {_names("f", _FIXTURE)}, {_names("g", _HEADER)},r.Revision
        FROM {_table(reader, "Fixture")} f
        JOIN {_table(reader, "vLeagueWeek")} w ON w.SeasonId=f.SeasonId AND w.WeekId=f.WeekId
        LEFT JOIN {_table(reader, "GameResult")} g ON g.FixtureId=f.FixtureId
        LEFT JOIN {_table(reader, "RatingRun")} r ON r.WeekId=f.WeekId
            AND r.RatingRunId=g.RatingRunId AND r.Outcome='FROZEN'
        WHERE f.SeasonId=%s AND w.WeekNumber<=%s AND CONVERT(varbinary(256),w.ScopeKey)=%s
    """
    args = (season_id, through_week, bytearray(reader.scope.encode("utf-16-le")))
    if fixture_id:
        statement += " AND f.FixtureId=%s"
        args += (fixture_id,)
    for row in _sql(reader, statement, args):
        fx = dict(zip(_FIXTURE.values(), row[: len(_FIXTURE)], strict=True))
        header = dict(zip(_HEADER.values(), row[len(_FIXTURE) : -1], strict=True))
        if header["id"] is None:
            yield fx, None
        else:
            _check(row[-1] is not None)
            yield fx, dict(header, rating_revision=row[-1])


def games(reader, through_week, fixture_id=None):
    """Return fixtures in calendar order, with public frozen revisions newest first."""
    weeks = {w.id: w for w in reader.weeks if w.number <= through_week}
    teams = {t.id for t in reader.franchises}
    by_id = {}
    for fx, header in _headers(reader, through_week, fixture_id):
        if fixture_id and fx["id"] != fixture_id:
            continue
        week = weeks.get(fx["week_id"])
        _check(week and week.phase == fx["phase"])
        _check(fx["id"] == _natural_id("GFX", reader.season.id, week.number, fx["slot"]))
        _check(fx["home_franchise_id"] in teams and fx["away_franchise_id"] in teams)
        item = by_id.setdefault(fx["id"], dict(fx, week=week, versions=[]))
        if header is not None and header["rating_revision"] <= week.revision:
            _check(header["id"] == _natural_id("GGR", fx["id"], header["revision"]))
            if header["rating_revision"] == week.revision:
                _check(header["rating_run_id"] == week.current_rating_run_id)
            else:
                # Only a prior run on this week's published chain can supply
                # a historical result. Ignore staged future revisions above.
                prior = reader.rating_runs(week)[header["rating_revision"] - 1]
                _check(prior.id == header["rating_run_id"])
            item["versions"].append(header)
    for item in by_id.values():
        versions = item["versions"]
        versions.sort(key=lambda g: g["revision"])
        predecessor = None
        for revision, game in enumerate(versions, start=1):
            _check(game["revision"] == revision and game["supersedes"] == predecessor)
            predecessor = game["id"]
        versions.reverse()
    return sorted(by_id.values(), key=lambda f: (f["week"].number, f["slot"]))


def current(fx):
    """During a correction an old result must never be paired with a new rating."""
    versions = fx["versions"]
    if versions and versions[0]["rating_run_id"] == fx["week"].current_rating_run_id:
        return versions[0]
    return None


def standings(reader, week):
    season = reader.season.id
    if reader.state is not None:
        rows = reader.state.get("StandingRow", {}).get(f"{season}:{week.number}", ())
        _check(all(r["season_id"] == season and r["through_week_number"] == week.number for r in rows))
    else:
        raw = _sql(
            reader,
            f"""SELECT {_names("s", _STANDING)} FROM {_table(reader, "StandingRow")} s
                WHERE s.SeasonId=%s AND s.ThroughWeekNumber=%s ORDER BY s.StandingRank""",
            (season, week.number),
        )
        rows = [dict(zip(_STANDING.values(), r, strict=True)) for r in raw]
    return sorted(rows, key=lambda r: r["standing_rank"])


def _children(reader, result_id, table, fields, *, after=None, limit=None):
    if reader.state is not None:
        group = reader.state.get(table, {}).get(result_id)
        if not group:
            return []
        _check(group["game_result_id"] == result_id)
        rows = strict_loads(unpack(group["payload"]))
        _check(isinstance(rows, list) and len(rows) == group["count"])
        if after is not None:
            rows = sorted((r for r in rows if r["number"] > after), key=lambda r: r["number"])[:limit]
        return [{name: row[name] for name in fields.values()} for row in rows]
    selection = _names("c", fields)
    source = _table(reader, table)
    if after is None:
        sql = f"SELECT {selection} FROM {source} c WHERE c.GameResultId=%s"
        args = (result_id,)
    else:
        sql = f"""SELECT TOP (%s) {selection} FROM {source} c
                  WHERE c.GameResultId=%s AND c.PlayNumber>%s ORDER BY c.PlayNumber"""
        args = (limit, result_id, after)
    return [dict(zip(fields.values(), row, strict=True)) for row in _sql(reader, sql, args)]


def plays(reader, header, after, limit):
    rows = _children(reader, header["id"], "Play", _PUBLIC_PLAYS, after=after, limit=limit)
    for i, row in enumerate(rows, after + 1):
        _check(row["number"] == i and i <= header["play_count"])
        row["home_points_after"] = row.pop("home_after")
        row["away_points_after"] = row.pop("away_after")
        row["first_down"] = bool(row["first_down"])
    return rows


def _slots(reader, result, aliases):
    squads = defaultdict(list)
    for slot in _children(reader, result["id"], "LineupSlot", _PUBLIC_SLOTS):
        player = aliases.get(slot["player_id"])
        _check(player is not None)
        squads[slot["franchise_id"]].append(
            {
                "player_id": player.id,
                "alias": player.alias,
                "jersey": player.number,
                "kind": str(player.kind),
                "side": slot["side"],
                "position": slot["position"],
                "slot": slot["slot"],
                "two_way": bool(slot["two_way"]),
            }
        )
    for slots in squads.values():
        slots.sort(key=lambda s: (_SLOT_ORDER.index(s["position"]), s["slot"]))
    return squads


def lineup(reader, franchise_id, week_number, rating_run_id):
    """A team card at an earlier rating revision gets that revision's lineup."""
    for fx in games(reader, week_number):
        if fx["week"].number != week_number or franchise_id not in (
            fx["home_franchise_id"],
            fx["away_franchise_id"],
        ):
            continue
        for result in fx["versions"]:
            if result["rating_run_id"] == rating_run_id:
                aliases = {player.id: player for player in reader.aliases}
                return _slots(reader, result, aliases)[franchise_id]
    return []


def details(reader, fx, result):
    aliases = {player.id: player for player in reader.aliases}
    squads = _slots(reader, result, aliases)
    participants = {s["player_id"]: t for t, slots in squads.items() for s in slots}
    box = {}
    stats = _children(reader, result["id"], "BoxStat", _BOX)
    for stat in sorted(stats, key=lambda s: s["display_order"]):
        player_id = stat["player_id"]
        team_id = stat["franchise_id"]
        _check(participants.get(player_id) == team_id)
        item = box.setdefault(
            player_id,
            {
                "player_id": player_id,
                "alias": aliases[player_id].alias,
                "franchise_id": team_id,
                "display_order": stat["display_order"],
                "stats": {},
            },
        )
        item["stats"][stat["stat_code"]] = stat["stat_value"]
    return {"home": squads[fx["home_franchise_id"]], "away": squads[fx["away_franchise_id"]]}, list(
        box.values()
    )


def statuses(reader, games):
    """One narrow batch of public status flags for the selected frozen games."""
    runs = {game["rating_run_id"] for game in games if game}
    if not runs:
        return {}
    result = {}
    if reader.state is not None:
        for group in reader.state.get("FranchiseRating", {}).values():
            run, franchise = group["rating_run_id"], group["franchise_id"]
            if run not in runs:
                continue
            status = group["status"]
            reasons = []
            if status == "UNKNOWN":
                (row,) = strict_loads(unpack(group["payload"]))
                _check(
                    row["RatingRunId"] == run
                    and row["FranchiseId"] == franchise
                    and row["Status"] == status
                )
                reasons = row["ReasonCodes"].split(",") if row["ReasonCodes"] else []
            result[run, franchise] = status, reasons
    else:
        # Values are immutable run ids from the scoped header read above.
        placeholders = ",".join(["%s"] * len(runs))
        query = f"""SELECT RatingRunId,FranchiseId,Status,ReasonCodes
                    FROM {_table(reader, "FranchiseRating")} WHERE RatingRunId IN ({placeholders})"""
        for run, franchise, status, codes in _sql(reader, query, tuple(sorted(runs))):
            result[run, franchise] = status, codes.split(",") if codes else []
    return result
