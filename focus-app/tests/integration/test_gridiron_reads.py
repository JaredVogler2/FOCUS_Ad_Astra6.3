"""Published season projections under the web role and the disposable SQL reader."""

import os
from dataclasses import replace

import pytest

from focus.data.gridiron_games import SqlGames
from focus.data.gridiron_results import SqlResults
from focus.data.gridiron_setup import save_setup
from focus.data.gridiron_weeks import SqlWeeks
from focus.data.runtime_store import RuntimeRepositories
from focus.data.sql import SqlError
from focus.gridiron import game_contracts, league, sim
from focus.gridiron.evidence import franchise_meta
from focus.gridiron.ratings import algorithm_version
from focus.gridiron.serializers import decode_rating, rating_payload
from focus.web.api_gridiron import read_models
from focus.web.app import create_app
from tests.integration.test_gridiron_fixture import (
    _ACTOR,
    _close_first,
    _freeze,
    persisted,  # noqa: F401
    sample,  # noqa: F401
)
from tests.sql.test_pipeline_grants import principals  # noqa: F401


def _web(services):
    return replace(services, settings=replace(services.settings, role="web"))


def test_scope_and_immutable_fixture_revisions(sample, persisted):  # noqa: F811
    services, weeks, _ = persisted
    setup, _, _, run, _ = sample
    web = _web(services)
    with pytest.raises(SqlError, match="ROLE_MISMATCH"):
        read_models(services)
    assert not read_models(
        replace(web, settings=replace(web.settings, gridiron_enabled=False))
    ).available
    assert not read_models(
        replace(web, settings=replace(web.settings, scope_key=weeks.scope + " "))
    ).available
    assert not read_models(web, "GSN-" + "0" * 64).available
    before = read_models(web)
    assert before.available and before.week().number == 1
    assert before.week().state == "UPCOMING" and before.rating_runs(1) == ()
    assert before.week(0) is before.week(13) is None
    assert before.league == setup.league and before.season == setup.season
    assert set(before.franchises) == set(setup.franchises)
    assert all(p.token is None for p in before.aliases)
    person = next(p for p in setup.players if p.token)
    assert before.synthetic_player(person.id) == before.synthetic_player(token=person.token) == person
    assert before.synthetic_player("GPL-" + "0" * 64) is None
    assert set(before.enrollment_for(person.id)) == {
        e for e in setup.enrollments if e.player_id == person.id
    }
    with pytest.raises(TypeError):
        before.state["League"][setup.league.id]["mode"] = "LIVE_PERSONAL"
    assert read_models(web).state is before.state
    week = _freeze(sample, weeks)
    frozen = read_models(web)
    assert frozen.state is not before.state and before.week().state == "UPCOMING"
    assert frozen.week().current_rating_run_id == run.id
    assert [r.id for r in frozen.rating_runs(week.id)] == [run.id]
    assert frozen.rating_runs(2) == ()
    # The newer row alone is not publication. A missing predecessor on
    # the published chain must fail closed, never select a convenient run.
    with weeks.store.transaction(weeks.slot) as state:
        staged = {**state["RatingRun"][run.id], "id": "GRR-" + "a" * 64, "revision": 2}
        state["RatingRun"][staged["id"]] = staged
    assert [r.id for r in read_models(web).rating_runs(1)] == [run.id]
    with weeks.store.transaction(weeks.slot) as state:
        state["RatingRun"][run.id]["supersedes"] = "GRR-" + "b" * 64
    with pytest.raises(SqlError, match="GRIDIRON_READBACK_FAILED"):
        read_models(web).rating_runs(1)


def _one_week_reads(services, setup, game):
    client = create_app(services=services).test_client()
    team = next(f for f in setup.franchises if f.code == "RIV")
    views = {}

    def login(persona):
        assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303

    def get(name, path, status="ready"):
        reply = client.get("/api/v1/gridiron/" + path)
        assert reply.status_code == 200, (name, reply.json.get("error"))
        row = reply.json
        assert row["status"] == status, (name, row["reasons"])
        assert row["data"]["authority"] == "GAME_ONLY"
        assert row["data"]["official_employment_grade"] is False
        # Cursor signatures are local to this app's own process/session.
        views[name] = {k: v for k, v in row.items() if k != "next_cursor"}
        return row["data"]

    login("gr-lead")
    context = get("context", "context")
    assert context["season"]["id"] == setup.season.id
    assert context["default_franchise_id"] == team.id
    assert context["week"]["number"] == 1
    assert len(get("standings", "standings?week=1")["rows"]) == 6
    assert get("schedule", f"schedule?season={setup.season.id}&week=1")["fixture_count"] == 3
    result = get("game", "games/" + game.spec.id)
    assert result["provenance"]["play_log_sha"] == game.play_log_sha
    plays = get("plays", f"games/{game.spec.id}/plays?limit=3")
    assert [p["number"] for p in plays["plays"]] == [1, 2, 3]
    path = "franchises/" + team.id
    assert len(get("team", path + "?week=1")["attributes"]) == 8
    assert get("receipts", path + "/receipts?week=1")["measures"]
    assert get("leaders", "leaders?week=1", "blocked")["week"]["number"] == 1
    get("attributes", "attributes")
    get("upcoming", path + "?week=2", "unknown")
    login("gr-player")
    own = get("me", "me")
    assert own["enrollment"] == "OPT_IN"
    card = get("player", f"players/{own['player_id']}?week=1")
    assert own["player_id"] == card["player_id"]
    login("lead-prod-a")
    assert get("summary", path + "?week=1")["attributes"] is None
    get("restricted", path + "/receipts?week=1", "blocked")
    denied = client.get("/api/v1/gridiron/players/" + own["player_id"] + "?week=1")
    assert denied.status_code == 404
    return views


def test_one_published_week_file_api(sample, persisted):  # noqa: F811
    services, weeks, games = persisted
    _close_first(sample, weeks, games)
    _one_week_reads(_web(services), sample[0], sample[4][0])


def _publish_sql(services, sample):  # noqa: F811
    setup, policy, evidence, run, results = sample
    scope, store = services.settings.scope_key, services.repositories.plans.store
    assert save_setup(services, setup) == "created"
    weeks = SqlWeeks(
        scope,
        store,
        fixture_type=game_contracts.FixtureSpec,
        phase_type=game_contracts.Phase,
        standing_type=league.StandingRow,
        standing_check=league.validate_standings,
    )
    games = SqlGames(
        scope,
        store,
        contracts=game_contracts,
        guard=lambda n: sim.at_guard(n, policy),
        validate=lambda result: sim.validate_result(result, policy),
    )
    week = setup.weeks[0]
    now = week.cutoff_utc
    assert weeks.write_fixtures(week.id, tuple(g.spec for g in results), now=now)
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
    assert weeks.advance_week(week.id, 2, "RATING_FROZEN", run.id, _ACTOR, "freeze", now) == 3
    for game in results:
        assert games.write_game_result(scope, game, now=now)
    assert weeks.advance_week(week.id, 3, "SIMULATED", None, _ACTOR, "played", now) == 4
    rows = league.build_standings(results, setup, 1)
    assert weeks.rebuild_standings(setup.season.id, 1, rows, now=now)
    assert weeks.advance_week(week.id, 4, "CLOSED", None, _ACTOR, "close", now) == 5


def _same(actual, expected, path):
    """Report the exact field on a parity failure without dumping a full roster or game."""
    if isinstance(expected, dict):
        assert actual.keys() == expected.keys(), path
        for key, value in expected.items():
            _same(actual[key], value, f"{path}.{key}")
    elif isinstance(expected, (list, tuple)):
        assert len(actual) == len(expected), path
        for index, value in enumerate(expected):
            _same(actual[index], value, f"{path}[{index}]")
    else:
        assert type(actual) is type(expected) and actual == expected, path


@pytest.mark.sqlserver
@pytest.mark.skipif(
    os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="disposable SQL replica required"
)
def test_read_grants_sql(sample, persisted, principals, monkeypatch):  # noqa: F811
    """The installed focus_app_reader must serve the same season without worker grants."""
    services, weeks, games = persisted
    setup = sample[0]
    _close_first(sample, weeks, games)
    _publish_sql(replace(services, repositories=RuntimeRepositories(principals["gridiron"])), sample)
    web = _web(services)
    sql = replace(web, repositories=RuntimeRepositories(principals["reader"]))
    sid = setup.season.id
    stored_file = read_models(web, sid)
    stored_sql = read_models(sql, sid)
    for field in ("season", "league", "franchises", "weeks", "aliases", "roster", "enrollments"):
        _same(getattr(stored_sql, field), getattr(stored_file, field), field)
    assert stored_file.rating_runs(1) == stored_sql.rating_runs(1)
    assert not read_models(
        replace(sql, settings=replace(sql.settings, scope_key=weeks.scope + " ")), sid
    ).available

    # Other disposable tests can have their own randomly named leagues under
    # this same demo scope. Select this test's season explicitly on both stores.
    def selected(svc, season_id=None):
        assert season_id in (None, sid)
        return read_models(svc, sid)

    monkeypatch.setattr("focus.web.serializers_gridiron.read_models", selected)
    file_views = _one_week_reads(web, setup, sample[4][0])
    sql_views = _one_week_reads(sql, setup, sample[4][0])
    for key, expected in file_views.items():
        _same(sql_views[key], expected, key)
