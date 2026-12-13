"""Synthetic season proofs independent of the simulation and its random sequence."""

from collections import Counter
from dataclasses import replace
from decimal import Decimal, localcontext
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from random import Random

import pytest

from focus.codec import content_sha256
from focus.gridiron.contracts import (
    Enrollment,
    Franchise,
    League,
    LeagueMode,
    Phase,
    Player,
    PlayerKind,
    RosterEntry,
    Season,
)
from focus.gridiron.game_contracts import BoxLine, GameResult
from focus.gridiron.identity import gridiron_id
from focus.gridiron.league import (
    Setup,
    awards_for_week,
    build_standings,
    create_fixtures,
    mvp_points,
    playoff_fixtures,
    round_robin,
    season_awards,
    validate_awards,
    validate_standings,
    week_windows,
)
from focus.gridiron.policy import GridironPolicy
from focus.policy import load_policy

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def policy():
    return GridironPolicy.from_policy(load_policy(ROOT, "gridiron-v1"))


def _setup(n=6, regular=10, playoffs=4, code="TEST"):
    root = gridiron_id("GLG", code)
    league = League(root, "DEMO", code, "Synthetic", LeagueMode.FIXTURE, "UTC")
    s = Season(
        gridiron_id("GSN", root, "2026"), root, "2026", "2026-W01", regular, playoffs, n, "test", 48
    )
    teams = tuple(
        Franchise(gridiron_id("GFR", root, k), root, k, "DEMO-" + k, k, k, "#000000", "#FFFFFF")
        for k in (f"S{i:02}" for i in range(n))
    )
    return Setup(league, s, teams, tuple(week_windows(s, league.timezone)), (), (), ())


def _game(fx, h=10, a=7, *, outcome="SIMULATED", revision=1):
    tiebreak = None
    if outcome == "SIMULATED":
        winner = fx.home_franchise_id if h > a else fx.away_franchise_id if h < a else None
        if h == a and fx.phase != Phase.REGULAR:
            winner, tiebreak = fx.home_franchise_id, "HIGHER_SEED"
    else:
        h = a = winner = None
        if outcome == "RATING_UNKNOWN" and fx.phase != Phase.REGULAR:
            winner, tiebreak = fx.home_franchise_id, "HIGHER_SEED_BY_VOID"
    return GameResult(
        gridiron_id("GGR", fx.id, revision),
        fx,
        revision,
        "run",
        outcome,
        "test",
        supersedes=gridiron_id("GGR", fx.id, revision - 1) if revision > 1 else None,
        home_points=h,
        away_points=a,
        winner_franchise_id=winner,
        tiebreak_rule=tiebreak,
    )


def _regular(setup):
    return [
        _game(fx) for w in setup.weeks if w.phase == Phase.REGULAR for fx in create_fixtures(setup, w)
    ]


def test_round_robin_and_byes():
    setup = _setup()
    teams = setup.franchises
    keys = [f.id for f in teams]
    rounds = round_robin(reversed(teams), 10)
    assert rounds[0] == [(keys[0], keys[5]), (keys[4], keys[1]), (keys[2], keys[3])]
    assert rounds[1] == [(keys[4], keys[0]), (keys[5], keys[3]), (keys[2], keys[1])]
    assert Counter(pair for row in rounds for pair in row) == Counter(permutations(keys, 2))
    assert round_robin(keys, 23) == 2 * rounds + rounds[:3]
    odd = _setup(5, 10, 4, "gridiron_odd_league")
    byes = []
    games = []
    for w in odd.weeks[:10]:
        fx = create_fixtures(odd, w)
        assert [g.slot for g in fx] == [1, 2]
        assert all(
            g.week_id == w.id
            and g.season_id == odd.season.id
            and g.id == gridiron_id("GFX", odd.season.id, w.number, g.slot)
            for g in fx
        )
        appearing = [k for g in fx for k in (g.home_franchise_id, g.away_franchise_id)]
        assert len(set(appearing)) == 4
        byes.extend({t.id for t in odd.franchises} - set(appearing))
        games.extend(_game(g) for g in fx)
    assert Counter(byes) == {f.id: 2 for f in odd.franchises}
    standings = build_standings(games, odd, 10)
    assert all(r.played == 8 and not r.not_played for r in standings)
    with pytest.raises(ValueError, match="INVALID_GRIDIRON_WEEK"):
        create_fixtures(odd, setup.weeks[0])
    with pytest.raises(ValueError, match="GRIDIRON_FRANCHISE_CONFLICT"):
        round_robin([keys[0], keys[0]], 2)


def test_standings_rules():
    setup = _setup(2, 18, 2)
    first = setup.franchises[0].id
    games = []
    for week in setup.weeks[:18]:
        (fx,) = create_fixtures(setup, week)
        home_wins = (fx.home_franchise_id == first) == (week.number <= 13)
        games.append(_game(fx, 10, 7) if home_wins else _game(fx, 7, 10))
    with localcontext() as ctx:
        ctx.prec = 2
        winner, other = build_standings(games, setup, 18)
    assert winner.franchise_id == first and winner.wins == 13
    assert winner.league_points == 26 and winner.win_pct == Decimal("0.722")
    assert other.win_pct == Decimal("0.278") and other.playoff_seed == 2
    assert other.source_sha == content_sha256(sorted((g.id, g.revision) for g in games))
    ties = [_game(g.spec, 3, 3) for g in games]
    rank = build_standings(ties, setup, 18)
    assert rank[0].franchise_id == first and rank[0].league_points == 18
    assert rank[0].ties == 18 and rank[0].win_pct == Decimal("0.500")
    assert awards_for_week(ties, rank, setup.weeks[17]) == []
    no_result = [
        _game(g.spec, outcome="VOIDED" if i % 2 else "RATING_UNKNOWN") for i, g in enumerate(games)
    ]
    rows = build_standings(no_result, setup, 18)
    assert all(
        r.win_pct is None and r.not_played == 18 and r.played == r.league_points == 0 for r in rows
    )
    assert not awards_for_week(no_result, rows, setup.weeks[17])
    with pytest.raises(ValueError, match="GRIDIRON_RESULTS_INCOMPLETE"):
        build_standings(no_result[:-1], setup, 18)
    with pytest.raises(ValueError, match="INVALID_GRIDIRON_STANDINGS"):
        validate_standings([replace(rows[0], win_pct=Decimal(0)), rows[1]], setup.season.id, 18)


def test_ranking_breakers_and_game_ball():
    setup = _setup()
    w = setup.weeks[0]
    a, b, c = create_fixtures(setup, w)
    games = [_game(a, 9, 7), _game(b, 6, 3), _game(c, 27, 24)]
    table = build_standings(games, setup, 1)
    assert [r.franchise_id for r in table[:3]] == [
        c.home_franchise_id,
        b.home_franchise_id,
        a.home_franchise_id,
    ]
    assert [r.playoff_seed for r in table] == [1, 2, 3, 4, None, None]
    (ball,) = awards_for_week(games, table, w)
    assert ball.franchise_id == b.home_franchise_id  # same margin, same league points, lower slot
    w2 = setup.weeks[1]
    x, y, z = create_fixtures(setup, w2)
    second = [_game(x, 7, 4), _game(y, 7, 3), _game(z, 7, 3)]
    table2 = build_standings(games + second, setup, 2)
    (ball,) = awards_for_week(second, table2, w2)
    assert ball.franchise_id == z.home_franchise_id  # won in both weeks
    assert ball.id == "GAW-" + sha256(ball.dedupe_key.encode()).hexdigest()
    assert len(ball.dedupe_key) <= 200


def test_playoff_unknown_advances_higher_seed(policy):
    setup = _setup()
    games = _regular(setup)
    rows = build_standings(games, setup, 10)
    semis = playoff_fixtures(rows, setup.weeks[10])
    assert [(s.home_seed, s.away_seed) for s in semis] == [(1, 4), (2, 3)]
    winners = [_game(semis[0], 7, 10), _game(semis[1], outcome="RATING_UNKNOWN")]
    sf = build_standings(games + winners, setup, 11)
    assert sf == [replace(r, through_week_number=11) for r in rows]
    (final,) = playoff_fixtures(reversed(sf), setup.weeks[11], semifinals=reversed(winners))
    assert final.home_seed == 2 and final.away_seed == 4
    assert final.home_franchise_id == rows[1].franchise_id
    last = _game(final, 0, 0)
    assert build_standings(games + winners + [last], setup, 12) == [
        replace(r, through_week_number=12) for r in rows
    ]
    honors = season_awards([last], setup, policy, cards_enabled=True)
    assert {a.award_code: a.franchise_id for a in honors} == {
        "CHAMPION": rows[1].franchise_id,
        "RUNNER_UP": rows[3].franchise_id,
    }
    assert not season_awards([last], setup, policy, previous=honors)
    changed = _game(final, 3, 6, revision=2)
    updates = season_awards([changed], setup, policy, previous=honors)
    assert [a.revoked for a in updates] == [True, True, False, False]
    assert validate_awards(honors + updates, setup.season.id)
    with pytest.raises(ValueError, match="GRIDIRON_RESULTS_INCOMPLETE"):
        playoff_fixtures(sf, setup.weeks[11], semifinals=winners[:1])
    with pytest.raises(ValueError, match="GRIDIRON_PLAYOFF_FIXTURE_CONFLICT"):
        playoff_fixtures(
            sf,
            setup.weeks[11],
            semifinals=[winners[0], replace(winners[1], spec=replace(semis[1], home_seed=1))],
        )


def test_two_and_zero_playoff_seasons(policy):
    for field in (0, 2):
        setup = _setup(3, 1, field)
        games = _regular(setup)
        standings = build_standings(games, setup, 1)
        assert sum(r.not_played for r in standings) == 0
        assert len([r for r in standings if not r.played]) == 1
        if field:
            (final,) = playoff_fixtures(standings, setup.weeks[-1])
            assert (final.home_seed, final.away_seed) == (1, 2)
            titles = season_awards([_game(final, outcome="RATING_UNKNOWN")], setup, policy)
            assert (
                next(a.franchise_id for a in titles if a.award_code == "CHAMPION")
                == standings[0].franchise_id
            )
        else:
            assert not season_awards(games, setup, policy)
            assert all(r.playoff_seed is None for r in standings)


def test_late_correction_rebuild_and_award_history():
    setup = _setup()
    history = _regular(setup)
    week = setup.weeks[7]
    old = next(g for g in history if g.spec.week_number == 8)
    prior = build_standings(history, setup, 8)
    (ball,) = awards_for_week(history, prior, week)
    assert validate_awards([ball], setup.season.id)
    revised = _game(old.spec, 0, 42, revision=2)
    updates = history + [revised]
    Random(624).shuffle(updates)
    assert build_standings(history, setup, 7) == build_standings(updates, setup, 7)
    for n in (8, 9, 10):
        original = build_standings(history, setup, n)
        corrected = build_standings(updates, setup, n)
        assert corrected[0].source_sha != original[0].source_sha
        assert corrected == build_standings([g for g in updates if g.id != old.id], setup, n)
        assert sum(r.played for r in corrected) == 6 * n
    table = build_standings(updates, setup, 8)
    assert not awards_for_week(history, prior, week, previous=[ball])
    changes = awards_for_week(updates, table, week, previous=[ball])
    assert len(changes) == 2 and changes[0].revoked and changes[0].supersedes_award_id == ball.id
    assert changes[1].franchise_id == revised.winner_franchise_id
    all_rows = [ball, *changes]
    assert validate_awards(all_rows, setup.season.id)
    assert not awards_for_week(updates, table, week, previous=all_rows)
    changed_again = awards_for_week(history, prior, week, previous=all_rows)
    assert changed_again[-1].revision == 3 and changed_again[-1].supersedes_award_id == changes[0].id
    assert validate_awards(all_rows + changed_again, setup.season.id)
    with pytest.raises(ValueError, match="INVALID_GRIDIRON_AWARD"):
        validate_awards(all_rows[1:], setup.season.id)
    with pytest.raises(ValueError, match="INVALID_GRIDIRON_RESULT"):
        build_standings(history + _regular(_setup(code="FOREIGN")), setup, 8)
    with pytest.raises(ValueError, match="GRIDIRON_REVISION_INVALID"):
        build_standings(history + [_game(old.spec, 12, 4)], setup, 8)
    with pytest.raises(ValueError, match="GRIDIRON_REVISION_INVALID"):
        build_standings([revised, *history, _game(old.spec, 12, 4)], setup, 8)


def test_mvp_is_exact_opted_in_only_and_off_by_default(policy):
    setup = _setup(2, 1, 2)
    (game,) = _regular(setup)
    standings = build_standings([game], setup, 1)
    (final,) = playoff_fixtures(standings, setup.weeks[1])
    team = game.spec.home_franchise_id
    who = gridiron_id("GPL", setup.league.id, 1)
    synthetic = Player(who, setup.league.id, PlayerKind.SYNTHETIC_PERSON, "Test", 19, None, b"test")
    start = setup.weeks[0].start_utc
    decision = Enrollment("decision", setup.season.id, who, "OPT_IN", start, start)
    entry = RosterEntry("entry", setup.season.id, team, who, "QB", 1, None, "fixture")
    setup = replace(setup, players=(synthetic,), enrollments=(decision,), roster=(entry,))
    stats = (
        ("pass_yds", 251),
        ("pass_td", 2),
        ("int_thrown", 1),
        ("rush_yds", -4),
        ("rec", 1),
        ("xp_made", 1),
    )
    lines = tuple(BoxLine(who, team, key, n, i) for i, (key, n) in enumerate(stats, 1))
    with localcontext() as ctx:
        ctx.prec = 2
        assert mvp_points(lines, policy) == Decimal("17.14")
    regular = replace(game, box=lines + (BoxLine("avatar", team, "pass_td", 100, 7),))
    last = replace(_game(final), box=(BoxLine(who, team, "pass_td", 20, 1),))
    results = [regular, last]
    assert len(season_awards(results, setup, policy, cards_enabled=True)) == 2
    override = replace(
        policy, individual_leaderboard_enabled=True, individual_leaderboard_confirmed=True
    )
    assert len(season_awards(results, setup, override, cards_enabled=False)) == 2
    awards = season_awards(results, setup, override, cards_enabled=True)
    (top,) = [a for a in awards if a.award_code == "MVP_POINTS_LEADER"]
    assert top.player_id == who and "17.14" in top.detail
    assert validate_awards(awards, setup.season.id)
    opted_out = replace(setup, enrollments=(replace(decision, decision="OPT_OUT"),))
    assert len(season_awards(results, opted_out, override, cards_enabled=True)) == 2
