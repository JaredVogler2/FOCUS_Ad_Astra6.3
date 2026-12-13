"""Export team standings and the revision chain from the closed demo, without player rows."""

import json
from datetime import datetime

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.config import load_settings
from focus.orchestration import weekly_services
from focus.runtime import build_services


def summary(weekly):
    setup = weekly.setup
    sid = setup.season.id
    assert weekly.weeks.season_closed(sid)
    teams = {x.id: x.display_name for x in setup.franchises}
    games = weekly.current(len(setup.weeks))
    rows = weekly.weeks.standings(sid, len(setup.weeks))
    codes = {f.id: f.code for f in setup.franchises}
    champion = games[-1].winner_franchise_id
    assert any(
        a.award_code == "CHAMPION" and a.franchise_id == champion and not a.revoked
        for a in weekly.weeks.awards(sid)
    )
    revisions = []
    for head in weekly.weeks.weeks(sid):
        if head.revision <= 1:
            continue
        chain = [
            weekly.ratings.franchise_result(weekly.scope, head.id, n)
            for n in range(1, head.revision + 1)
        ]
        affected = []
        for current in games:
            if current.spec.week_id != head.id:
                continue
            prior = weekly.games.game_result(weekly.scope, current.spec.id, 1)
            assert current.supersedes == prior.id and prior.seed == current.seed
            affected.append(
                {
                    "fixture": current.spec.id,
                    "teams": [
                        codes[current.spec.home_franchise_id],
                        codes[current.spec.away_franchise_id],
                    ],
                    "original_result": prior.id,
                    "current_result": current.id,
                    "original_score": [prior.home_points, prior.away_points],
                    "current_score": [current.home_points, current.away_points],
                    "log_match": current.play_log_sha == prior.play_log_sha,
                }
            )
        revisions.append({"week": head.number, "ratings": [r.id for r in chain], "games": affected})
    return {
        "synthetic": True,
        "game_headers_sha": content_sha256(games),
        "champion": teams[champion],
        "final": {
            teams[games[-1].spec.home_franchise_id]: games[-1].home_points,
            teams[games[-1].spec.away_franchise_id]: games[-1].away_points,
        },
        "standings": [
            {
                "rank": r.standing_rank,
                "team": teams[r.franchise_id],
                "wins": r.wins,
                "losses": r.losses,
                "ties": r.ties,
                "not_played": r.not_played,
                "points": r.league_points,
            }
            for r in rows
        ],
        "revisions": revisions,
    }


if __name__ == "__main__":
    services = build_services(load_settings())
    worker = weekly_services(services, datetime.fromisoformat("2026-11-15T12:00:00Z"))
    print(json.dumps(strict_loads(canonical_bytes(summary(worker))), indent=2))
