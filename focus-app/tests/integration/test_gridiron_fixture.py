"""Synthetic worker persistence, using the same league and negative controls as SQL."""

from dataclasses import replace
from datetime import timedelta

import pytest

from focus.config import load_settings
from focus.data.gridiron_fixture import FixtureGames, FixtureWeeks, pack, unpack
from focus.data.gridiron_games import GameInvariantError
from focus.data.gridiron_results import FixtureResults
from focus.data.gridiron_setup import (
    GridironIdempotencyConflict,
    GridironVersionConflict,
    save_setup,
    verify_setup,
)
from focus.data.gridiron_store import Gridiron
from focus.data.retention_store import purge
from focus.data.sql import SqlError
from focus.gridiron import game_contracts, league, sim
from focus.gridiron.evidence import franchise_meta
from focus.gridiron.identity import gridiron_id
from focus.gridiron.ratings import algorithm_version, rate_week
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.runtime import build_services
from tests.integration.test_gridiron_games_sql import _corruptions, _example, _tampered

_ACTOR = "a" * 64


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    cfg = load_settings(
        {"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path_factory.mktemp("league"))}
    )
    return _example(build_services(cfg))


@pytest.fixture
def persisted(sample, tmp_path):
    setup, policy, _, _, _ = sample
    cfg = load_settings({"FOCUS_ROLE": "gridiron", "FOCUS_RUNTIME_DIR": str(tmp_path)})
    services = build_services(cfg)
    assert save_setup(services, setup) == "created"
    store = services.repositories.plans.store
    weeks = FixtureWeeks(
        cfg.scope_key,
        store,
        fixture_type=game_contracts.FixtureSpec,
        phase_type=game_contracts.Phase,
        standing_type=league.StandingRow,
        award_type=league.Award,
        standing_check=league.validate_standings,
        award_check=league.validate_awards,
    )
    games = FixtureGames(
        cfg.scope_key,
        store,
        contracts=game_contracts,
        guard=lambda n: sim.at_guard(n, policy),
        validate=lambda r: sim.validate_result(r, policy),
    )
    return services, weeks, games


def test_leases_after_restart_and_receipt_integrity(sample, persisted):
    setup = sample[0]
    _, weeks, _ = persisted
    week = setup.weeks[0]
    now = week.cutoff_utc
    fresh = FixtureWeeks(weeks.scope, weeks.store)
    a = weeks.claim_week_run(week.id, "key", "PIPELINE", "w1", 10, now=now, max_attempts=2)
    assert fresh.week_run(week.id, "key") == a
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_BUSY"):
        fresh.claim_week_run(week.id, "key", "COMMAND", "w2", 10, now=now, max_attempts=2)
    b = fresh.claim_week_run(week.id, "key", "COMMAND", "w2", 10, now=a.lease_until, max_attempts=2)
    assert b.attempts == 2 and b.trigger_kind == "PIPELINE" and b.version > a.version
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_LEASE_LOST"):
        weeks.finish_week_run(a, "completed", {}, now=a.lease_until)
    done = weeks.finish_week_run(b, "completed", {"id": week.id}, now=a.lease_until)
    version = weeks.store.revision_id(weeks.slot)
    assert (
        fresh.claim_week_run(week.id, "key", "COMMAND", "w3", 10, now=b.lease_until, max_attempts=2)
        == done
    )
    assert weeks.store.revision_id(weeks.slot) == version
    done.receipt["id"] = "caller"
    assert fresh.week_run(week.id, "key").receipt["id"] == week.id
    with weeks.store.transaction(weeks.slot) as state:
        state["WeekRun"][b.id]["result_sha"] = "a" * 64
    with pytest.raises(SqlError, match="GRIDIRON_WEEK_RECEIPT_INVALID"):
        fresh.week_run(week.id, "key")


def _freeze(sample, weeks):
    setup, policy, evidence, run, results = sample
    week = setup.weeks[0]
    now = week.cutoff_utc
    scope = weeks.scope
    fixtures = tuple(g.spec for g in results)
    assert weeks.write_fixtures(week.id, fixtures, now=now)
    assert not weeks.write_fixtures(week.id, fixtures, now=now)
    assert weeks.fixtures(week.id) == fixtures
    assert weeks.advance_week(week.id, 1, "OPEN", None, _ACTOR, "open", now) == 2
    ratings = FixtureResults(scope, weeks.store, encode=rating_payload, decode=decode_rating)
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
    assert weeks.advance_week(week.id, 2, "RATING_FROZEN", run.id, _ACTOR, "freeze", now) == 3
    return week


def test_immutable_game_atomic_child_validation_and_week_close(sample, persisted):
    setup, _, _, _, results = sample
    services, weeks, games = persisted
    scope = weeks.scope
    sid = setup.season.id
    week = _freeze(sample, weeks)
    now = week.cutoff_utc
    game = results[0]
    with pytest.raises(GridironVersionConflict):
        weeks.advance_week(week.id, 2, "SIMULATED", None, _ACTOR, "play", now)
    with pytest.raises(SqlError, match="GRIDIRON_RESULTS_INCOMPLETE"):
        weeks.advance_week(week.id, 3, "SIMULATED", None, _ACTOR, "play", now)
    with pytest.raises(SqlError, match="SCOPE_MISMATCH"):
        games.game_result(scope + "x", game.spec.id)
    version = weeks.store.revision_id(weeks.slot)
    for code, bad in _corruptions(game, results[1].spec.home_franchise_id).items():
        with pytest.raises(GameInvariantError) as err:
            games.write_game_result(scope, bad, now=now)
        assert err.value.number == code
    for bad in _tampered(game):
        with pytest.raises(GameInvariantError):
            games.write_game_result(scope, bad, now=now)
    assert weeks.store.revision_id(weeks.slot) == version
    assert games.game_result(scope, game.spec.id) is None
    for result in results:
        assert games.write_game_result(scope, result, now=now)
        assert games.game_result(scope, result.spec.id, 1) == result
        assert not games.write_game_result(scope, result, now=now + timedelta(seconds=1))
    with pytest.raises(GridironIdempotencyConflict):
        games.write_game_result(scope, replace(game, seed=game.seed ^ 1), now=now)
    headers = games.current_results(scope, sid, 1)
    assert headers == tuple(replace(r, slots=(), plays=(), box=()) for r in results)
    assert games.current_results(scope, sid, 1, include_box=True) == tuple(
        replace(r, slots=(), plays=()) for r in results
    )
    assert weeks.advance_week(week.id, 3, "SIMULATED", None, _ACTOR, "played", now) == 4
    with pytest.raises(SqlError, match="GRIDIRON_STANDINGS_MISSING"):
        weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "close", now)
    rows = league.build_standings(headers, setup, 1)
    assert weeks.rebuild_standings(sid, 1, rows, now=now)
    assert not weeks.rebuild_standings(sid, 1, rows, now=now)
    assert weeks.standings(sid, 1) == tuple(rows)
    awards = league.awards_for_week(results, rows, week)
    assert awards and weeks.append_awards(awards, now=now) == len(awards)
    assert weeks.append_awards(awards, now=now) == 0
    assert set(weeks.awards(sid)) == set(awards)
    assert weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "close", now) == 5
    assert not games.write_game_result(scope, game, now=now)
    assert weeks.closed_week_numbers_after(sid, 0) == (1,)
    with pytest.raises(SqlError, match="GRIDIRON_SEASON_INCOMPLETE"):
        weeks.close_season(sid, now)
    verify_setup(services, setup)


def _close_first(sample, weeks, games):
    setup, _, _, _, results = sample
    week = _freeze(sample, weeks)
    now = week.cutoff_utc
    for game in results:
        assert games.write_game_result(weeks.scope, game, now=now)
    assert weeks.advance_week(week.id, 3, "SIMULATED", None, _ACTOR, "played", now) == 4
    rows = league.build_standings(results, setup, 1)
    assert weeks.rebuild_standings(setup.season.id, 1, rows, now=now)
    assert weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "close", now) == 5
    return week, rows


def test_revision_preserves_previous_games_and_rejects_stale_standings(sample, persisted):
    setup, policy, evidence, prior, results = sample
    _, weeks, games = persisted
    week, rows = _close_first(sample, weeks, games)
    scope = weeks.scope
    sid = setup.season.id
    now = week.cutoff_utc + timedelta(hours=2)
    revised = replace(
        evidence,
        feeds=tuple(
            replace(
                feed, id=gridiron_id("GFD", week.id, 2, feed.code, feed.source_digest_sha), revision=2
            )
            for feed in evidence.feeds
        ),
    )
    run = rate_week(revised, {}, policy, revision=2, supersedes=prior.id, reason="LATE_CORRECTION")
    ratings = FixtureResults(scope, weeks.store, encode=rating_payload, decode=decode_rating)
    assert ratings.write_rating_run(
        scope,
        run,
        policy_id=setup.season.policy_id,
        cutoff_utc=week.cutoff_utc,
        franchise_meta=franchise_meta(revised),
        now=now,
        algorithm_version=algorithm_version(policy),
        expected_version=5,
    )
    with pytest.raises(GridironVersionConflict) as conflict:
        weeks.revise_week_ratings(week.id, 4, run.id, run.reason, _ACTOR, "correction", now)
    assert conflict.value.number == 52047
    assert weeks.revise_week_ratings(week.id, 5, run.id, run.reason, _ACTOR, "correction", now) == 6
    assert games.current_results(scope, sid, 1) == ()
    with pytest.raises(SqlError, match="GRIDIRON_RESULTS_INCOMPLETE"):
        weeks.rebuild_standings(sid, 1, rows, now=now)
    for game in results:
        replacement = replace(
            game,
            id=gridiron_id("GGR", game.spec.id, 2),
            revision=2,
            supersedes=game.id,
            rating_run_id=run.id,
        )
        assert games.write_game_result(scope, replacement, now=now)
        assert games.game_result(scope, game.spec.id, 1) == game
        assert games.game_result(scope, game.spec.id) == replacement
        assert not games.write_game_result(scope, game, now=now)
    assert weeks.advance_week(week.id, 6, "SIMULATED", None, _ACTOR, "replayed", now) == 7
    with pytest.raises(SqlError, match="GRIDIRON_STANDINGS_MISSING"):
        weeks.advance_week(week.id, 7, "CLOSED", None, _ACTOR, "reclosed", now)
    with pytest.raises(SqlError, match="GRIDIRON_STANDINGS_SOURCE_MISMATCH"):
        weeks.rebuild_standings(sid, 1, rows, now=now)
    updated = league.build_standings(games.current_results(scope, sid, 1), setup, 1)
    assert weeks.rebuild_standings(sid, 1, updated, now=now)
    assert weeks.advance_week(week.id, 7, "CLOSED", None, _ACTOR, "reclosed", now) == 8


def test_closed_season_retention_counts_plays_and_replay_cannot_restore(sample, persisted):
    setup, policy, _, _, results = sample
    services, weeks, games = persisted
    week, _ = _close_first(sample, weeks, games)
    scope = weeks.scope
    days = policy.retention_replay_days
    later = week.cutoff_utc + timedelta(days=days + 1)

    def purge_plays(key):
        return purge(
            weeks.store,
            scope,
            services.policies.planning.policy_id,
            "GRIDIRON_REPLAY",
            "PurgeGameReplays",
            days,
            None,
            True,
            later,
            key,
            gridiron_policy_id=setup.season.policy_id,
        )

    assert purge_plays("before-close").deleted == 0
    # Supply an archived season marker directly to isolate the retention boundary.
    with weeks.store.transaction(weeks.slot) as state:
        state["Season"][setup.season.id]["closed_at_utc"] = setup.weeks[-1].cutoff_utc.isoformat()
    assert weeks.season_closed(setup.season.id)
    definitions = Gridiron(weeks.store)
    before = weeks.store.revision_id(weeks.slot)
    definitions.setup_demo(
        services.policies.gridiron,
        definitions.league(scope, setup.league.id),
        definitions.season(scope, setup.season.id),
    )
    assert weeks.store.revision_id(weeks.slot) == before
    assert weeks.season_closed(setup.season.id)
    receipt = purge_plays("after-close")
    assert receipt.deleted == sum(r.play_count for r in results)
    assert purge_plays("after-close") == receipt
    for result in results:
        assert games.game_result(scope, result.spec.id) == replace(result, plays=())
        assert not games.write_game_result(scope, result, now=later)
    assert not weeks.store.get(weeks.slot)["Play"]


def test_group_hash_and_declared_size_checked():
    packed = pack(b"payload")
    assert unpack(packed) == b"payload"
    for change in ({"bytes": 6}, {"bytes": 8}, {"sha": "a" * 64}, {"gzip": "%%%"}):
        with pytest.raises(SqlError, match="GRIDIRON_GROUP_INVALID"):
            unpack(packed | change)
