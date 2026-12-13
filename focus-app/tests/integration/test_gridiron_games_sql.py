"""Stage 25 independent game checks. Every simulated game comes from the real synthetic demo."""

import os
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from pathlib import Path
from uuid import uuid4

import pytest

from focus.codec import content_sha256, strict_loads
from focus.config import load_settings
from focus.data.gridiron_games import GameInvariantError, SqlGames, _identity, _rows, _verify
from focus.data.gridiron_inputs import FixtureInputs
from focus.data.gridiron_results import SqlResults
from focus.data.gridiron_setup import GridironIdempotencyConflict, save_setup
from focus.data.gridiron_weeks import SqlWeeks
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlConnectionFactory, SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.gridiron import game_contracts, sim
from focus.gridiron.evidence import EvidenceReader, collect_week_evidence, franchise_meta
from focus.gridiron.identity import gridiron_id
from focus.gridiron.league import StandingRow, build_setup, build_standings, create_fixtures
from focus.gridiron.policy import GridironPolicy
from focus.gridiron.ratings import algorithm_version, rate_week
from focus.gridiron.roster import select_lineup
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.runtime import build_services
from tests.sql.test_pipeline_grants import principals  # noqa: F401
from tools.gridiron_seed import disposable_settings

ROOT = Path(__file__).resolve().parents[2] / "fixtures/gridiron"
_KEY = b"TEST-GRIDIRON-IDENTITY"
_ACTOR = "a" * 64


def _example(services):
    cfg = services.settings
    policy = GridironPolicy.from_policy(services.policies.gridiron)
    source = FixtureInputs.from_directory(cfg.scope_key, ROOT / "demo_history")
    spec = strict_loads((ROOT / "demo_league.json").read_bytes())
    spec["league_code"] = "SQL-" + uuid4().hex
    setup = build_setup(spec, cfg, policy, identity_key=_KEY, authorities=source)
    reader = EvidenceReader(
        source,
        cfg,
        services.policies.grading,
        setup.franchises,
        setup.players,
        setup.enrollments,
        setup.roster,
    )
    week = setup.weeks[0]
    evidence = collect_week_evidence(
        reader, setup.league, setup.season, week, policy, identity_key=_KEY
    )
    run = rate_week(evidence, {}, policy)
    lineups = {
        f.id: select_lineup(f, (p for p in run.players if p.franchise_id == f.id), run.fits, policy)
        for f in setup.franchises
    }
    results = tuple(
        sim.build_result(
            fx,
            setup.league.id,
            run,
            lineups[fx.home_franchise_id],
            lineups[fx.away_franchise_id],
            policy,
        )
        for fx in create_fixtures(setup, week)
    )
    assert len(results) == 3 and all(r.outcome == "SIMULATED" for r in results)
    return setup, policy, evidence, run, results


def _corruptions(game, third):
    first = game.slots[0]
    last = game.plays[-1]
    opp = "AVATAR_SQUAD" if first.squad_kind == "PERSON_SQUAD" else "PERSON_SQUAD"
    incorrect = (
        game.spec.away_franchise_id
        if game.winner_franchise_id == game.spec.home_franchise_id
        else game.spec.home_franchise_id
    )
    return {
        52033: replace(game, slots=game.slots[1:]),
        52034: replace(game, slots=(*game.slots, replace(first, franchise_id=third))),
        52035: replace(
            game, slots=(replace(first, player_id=game.slots[-1].player_id), *game.slots[1:])
        ),
        52036: replace(game, slots=(replace(first, squad_kind=opp, fit=None), *game.slots[1:])),
        52037: replace(game, plays=(*game.plays[:4], *game.plays[5:])),
        52038: replace(game, home_points=game.home_points + 1),
        52039: replace(game, plays=(*game.plays[:-1], replace(last, home_after=last.home_after + 1))),
        52040: replace(game, winner_franchise_id=incorrect),
        52041: replace(game, box=()),
    }


def _tampered(game):
    play = replace(game.plays[0], description="Changed")
    stat = game.box[0]
    slot = game.slots[0]
    return (
        replace(game, plays=(play, *game.plays[1:])),
        replace(game, box=(replace(stat, stat_value=stat.stat_value + 1), *game.box[1:])),
        replace(game, slots=(replace(slot, selection_rank=slot.selection_rank + 1), *game.slots[1:])),
    )


def _replay(retained, franchises, policy):
    # Replay does not need the prior log, personal evidence, or today's roster.
    assert not retained.plays and not getattr(franchises, "players", ())
    ratings = sim.strengths(franchises)
    spec = retained.spec
    log = sim.simulate_game(
        spec,
        ratings[spec.home_franchise_id],
        ratings[spec.away_franchise_id],
        *sim.replay_lineups(retained),
        policy,
        retained.seed,
    )
    assert log.play_log_sha == retained.play_log_sha
    assert log.lineup_sha == retained.lineup_sha
    assert log.box_sha == retained.box_sha and log.box == retained.box
    return replace(retained, plays=log.plays)


def test_real_demo_digest_and_replay_checks(tmp_path):
    cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    setup, policy, _, run, results = _example(build_services(cfg))
    repo = SqlGames(cfg.scope_key, None, contracts=game_contracts)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        repo.game_result(cfg.scope_key + " ", results[0].spec.id)
    for game in results:
        _identity(game, setup.league.id)
        _verify(game)
        retained = replace(game, plays=())
        _verify(retained, purged=True)
        assert _replay(retained, replace(run, players=(), fits=(), measures=()), policy) == game
        with pytest.raises(GameInvariantError):
            _verify(replace(game, plays=game.plays[:-1]), purged=True)
        with pytest.raises(GameInvariantError):
            _identity(replace(game, seed=game.seed ^ 1), setup.league.id)
        for bad in _tampered(game):
            with pytest.raises(GameInvariantError):
                _verify(bad)


def _assert_empty(store, game_id):
    with store.transaction() as cur:
        for table in ("GameResult", "LineupSlot", "Play", "BoxStat"):
            cur.execute(
                f"SELECT COUNT(*) FROM {store.resolve('gridiron.' + table)} WHERE GameResultId=%s",
                (game_id,),
            )
            assert cur.fetchone() == (0,)


@pytest.fixture
def game_store(request):
    """Both disposable harnesses run this test as the restricted worker principal."""
    if os.getenv("FOCUS_GRIDIRON_SEED_STAGE") in ("empty", "corrected"):
        admin = SqlStore(SqlConnectionFactory(disposable_settings()))
        with import_module("evidence.24.store")._roles(admin) as (worker, _):
            yield worker
    else:
        yield request.getfixturevalue("principals")["gridiron"]


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_check_game_result_rejects_corruptions(game_store, tmp_path):
    store = game_store
    cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    scope = cfg.scope_key
    services = build_services(cfg, repositories=RuntimeRepositories(store))
    setup, policy, evidence, run, results = _example(services)
    assert save_setup(services, setup) == "created"
    week = setup.weeks[0]
    now = week.cutoff_utc + timedelta(microseconds=123456)
    weeks = SqlWeeks(
        scope,
        store,
        fixture_type=game_contracts.FixtureSpec,
        phase_type=game_contracts.Phase,
        standing_type=StandingRow,
    )
    games = SqlGames(
        scope,
        store,
        contracts=game_contracts,
        guard=lambda n: sim.at_guard(n, policy),
        validate=lambda result: sim.validate_result(result, policy),
    )
    assert weeks.write_fixtures(week.id, tuple(r.spec for r in results), now=now)
    assert weeks.advance_week(week.id, 1, "OPEN", None, _ACTOR, "open", now) == 2
    ratings = SqlResults(scope, store, encode=rating_payload, decode=decode_rating)
    assert ratings.write_rating_run(
        scope,
        run,
        policy_id=setup.season.policy_id,
        cutoff_utc=week.cutoff_utc,
        franchise_meta=franchise_meta(evidence),
        now=now,
        algorithm_version=algorithm_version(policy),
        expected_version=2,
    )
    game = results[0]
    with pytest.raises(SqlError) as stale:
        games.write_game_result(scope, game, now=now)
    assert stale.value.number == 52020
    assert weeks.advance_week(week.id, 2, "RATING_FROZEN", run.id, _ACTOR, "freeze", now) == 3
    proc = store.resolve("gridiron.usp_CheckGameResult")
    with pytest.raises(SqlError) as missing, store.transaction() as cur:
        cur.execute(f"EXEC {proc} %s", (game.id,))
    assert missing.value.number == 52031
    # A valid rating run and a valid fixture can satisfy their separate FKs while still crossing weeks.
    second = create_fixtures(setup, setup.weeks[1])
    assert weeks.write_fixtures(setup.weeks[1].id, second, now=now)
    wrong = replace(game, id=gridiron_id("GGR", second[0].id, 1), spec=second[0])
    with pytest.raises(SqlError) as crossed, store.transaction() as cur:
        name, header = next(_rows(wrong, now))
        bulk_insert(cur, store.catalog, "gridiron." + name, header)
        cur.execute(f"EXEC {proc} %s", (wrong.id,))
    assert crossed.value.number == 52032
    _assert_empty(store, wrong.id)
    for code, bad in _corruptions(game, results[1].spec.home_franchise_id).items():
        with pytest.raises(GameInvariantError) as error:
            games.write_game_result(scope, bad, now=now)
        assert error.value.number == code
        _assert_empty(store, game.id)
        assert weeks.week(week.id).state == "RATING_FROZEN"
    for bad in _tampered(game):
        with pytest.raises(GameInvariantError) as error:
            games.write_game_result(scope, bad, now=now)
        assert error.value.number is None
        _assert_empty(store, game.id)
    # A coherent lineup digest cannot authorize an invented personal fit.
    person = next(s for s in game.slots if s.fit is not None)
    spoofed = replace(person, fit=Decimal("0.1") if person.fit == 0 else Decimal("0.0"))
    slots = tuple(spoofed if s == person else s for s in game.slots)
    bad = replace(game, slots=slots, lineup_sha=content_sha256(slots))
    sim.validate_result(bad, policy)
    with pytest.raises(GameInvariantError):
        games.write_game_result(scope, bad, now=now)
    _assert_empty(store, game.id)
    assert games.game_result(scope, game.spec.id) is None
    assert not games.current_results(scope, setup.season.id, 1)
    franchises = ratings.franchise_result(scope, week.id, 1)
    for result in results:
        assert games.write_game_result(scope, result, now=now)
        assert games.game_result(scope, result.spec.id, 1) == result
        readback = games.game_result(scope, result.spec.id)
        assert readback == result
        assert _replay(replace(readback, plays=()), franchises, policy) == readback
        assert not games.write_game_result(scope, result, now=now + timedelta(seconds=1))
    with pytest.raises(GridironIdempotencyConflict):
        games.write_game_result(scope, replace(game, seed=game.seed ^ 1), now=now)
    foreign = SqlGames(scope.lower() + "x", store, contracts=game_contracts)
    with pytest.raises(SqlError, match="GRIDIRON_SEASON_UNKNOWN"):
        foreign.current_results(foreign.scope, setup.season.id, 1, include_box=True)
    with pytest.raises(SqlError, match="GRIDIRON_FIXTURE_UNKNOWN"):
        foreign.game_result(foreign.scope, game.spec.id)

    # Header and award reads stay set-based. Neither may touch play logs, lineups or player evidence.
    class MeasuredReads(SqlGames):
        def _table(self, name):
            resolved.append(name)
            return super()._table(name)

    resolved = []
    reads = MeasuredReads(scope, store, contracts=game_contracts, guard=games.guard)
    headers = reads.current_results(scope, setup.season.id, 1)
    assert set(resolved) == {"Season", "League", "Week", "vCurrentGameResult", "GameResult"}
    resolved.clear()
    assert headers == tuple(replace(r, slots=(), plays=(), box=()) for r in results)
    assert reads.current_results(scope, setup.season.id, 1, include_box=True) == tuple(
        replace(r, slots=(), plays=()) for r in results
    )
    assert set(resolved) == {"Season", "League", "Week", "vCurrentGameResult", "GameResult", "BoxStat"}
    assert resolved.count("BoxStat") == 1
    assert weeks.advance_week(week.id, 3, "SIMULATED", None, _ACTOR, "played", now) == 4
    with pytest.raises(SqlError) as need_standings:
        weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "close", now)
    assert need_standings.value.number == 52026
    projected = build_standings(headers, setup, 1)
    assert weeks.rebuild_standings(setup.season.id, 1, projected, now=now)
    # The SQL procedure detects an absent table. A complete table with an obsolete
    # result digest also has to fail, rolling back the transition and its audit.
    before = weeks.week(week.id)
    with store.transaction() as cur:
        cur.execute(
            f"UPDATE {store.resolve('gridiron.StandingRow')} SET SourceSha=%s WHERE SeasonId=%s AND ThroughWeekNumber=1",
            ("f" * 64, setup.season.id),
        )
    with pytest.raises(SqlError) as stale_standings:
        weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "stale", now)
    assert stale_standings.value.number == 52026
    assert weeks.week(week.id) == before
    assert weeks.rebuild_standings(setup.season.id, 1, projected, now=now)
    assert weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "close", now) == 5
    assert not games.write_game_result(scope, game, now=now)
    assert weeks.week(week.id).state == "CLOSED"
