"""A93/A107. Read frozen fixture results with the same scopes and cursor path as the UI."""

from dataclasses import replace
from decimal import Decimal

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data import gridiron_game_reads as reads
from focus.data.gridiron_fixture import pack, unpack
from focus.web import serializers_gridiron
from focus.web.api_gridiron import read_models


@pytest.fixture
def client(gridiron_app):
    client = gridiron_app.test_client()
    assert client.post("/auth/demo-login", data={"persona": "lead-prod-a"}).status_code == 303
    return client


def _get(client, path, status=200):
    response = client.get("/api/v1/gridiron/" + path)
    assert response.status_code == status, response.get_json()
    body = response.get_json()
    if status == 200:
        assert body["data"]["official_employment_grade"] is False
        assert body["data"]["authority"] == "GAME_ONLY"
        assert body["data"]["league_mode"] == "FIXTURE"
    return body


def _reader(gridiron_app, monkeypatch):
    reader = read_models(gridiron_app.extensions["focus"])
    monkeypatch.setattr(serializers_gridiron, "read_models", lambda *_: reader)
    return reader


def test_gridiron_schedule_history_and_standings(client):
    context = _get(client, "context")["data"]
    all_weeks = _get(client, "schedule?season=" + context["season"]["id"])["data"]
    assert all_weeks["week_count"] == len(context["weeks"])
    assert all_weeks["fixture_count"] == 33
    assert all_weeks["played_count"] == 31
    schedule = _get(client, "schedule?week=6")["data"]
    assert [w["number"] for w in schedule["weeks"]] == list(range(1, 7))
    assert schedule["fixture_count"] == 18 and schedule["played_count"] == 17
    assert schedule["week"]["number"] == 6
    assert schedule["default_fixture_id"] in {
        f["fixture_id"] for f in schedule["weeks"][-1]["fixtures"] if f["outcome"] == "SIMULATED"
    }
    standings = _get(client, "standings?week=6")["data"]
    assert len(standings["source_sha"]) == 64
    assert [r["rank"] for r in standings["rows"]] == list(range(1, 7))
    assert [r["playoff_seed"] for r in standings["seeds"]] == [1, 2, 3, 4]
    assert sum(r["not_played"] for r in standings["rows"]) == 2
    assert all(r["diff"] == r["points_for"] - r["points_against"] for r in standings["rows"])
    assert all(r["played"] + r["not_played"] == 6 for r in standings["rows"])
    ratings = standings["ratings"]
    assert ratings[-1]["status"] == "UNKNOWN" and ratings[-1]["rank"] is None
    assert ratings[-1]["overall"] is None
    values = [Decimal(r["overall"]) for r in ratings if r["overall"] is not None]
    assert values == sorted(values, reverse=True)
    assert (
        _get(client, "standings?week=10")["data"]["rows"]
        == _get(client, "standings?week=12")["data"]["rows"]
    )


def test_game_not_played_and_neutral(client):
    weeks = _get(client, "schedule?week=6")["data"]["weeks"]
    neutral = next(f for f in weeks[3]["fixtures"] if any(f["neutral"].values()))
    assert neutral["outcome"] == "SIMULATED"
    game = next(f for f in weeks[5]["fixtures"] if f["outcome"] == "RATING_UNKNOWN")
    assert game["home_points"] is game["away_points"] is None
    assert game["withheld"][0]["reasons"] == ["SHIFTS_NOT_SCORED: 1 of 10"]
    assert game["withheld"][0]["next_action"]
    path = "games/" + game["fixture_id"]
    body = _get(client, path)
    assert body["status"] == "unknown" and body["reasons"][0]["code"] == game["reason"]
    assert body["data"]["result"] == game
    assert body["data"]["provenance"]["seed"] is None
    assert body["data"]["lineups"] == {"home": [], "away": []} and not body["data"]["box"]
    assert _get(client, path + "/plays")["data"]["plays"] == []


def _plays(client, fixture_id, revision):
    path = f"games/{fixture_id}/plays?revision={revision}&limit=48"
    body = _get(client, path)
    plays = []
    while True:
        assert body["data"]["revision"] == revision
        assert body["data"]["week"]["rating_revision"] == revision
        plays.extend(body["data"]["plays"])
        if not body["next_cursor"]:
            break
        body = _get(client, path + "&cursor=" + body["next_cursor"])
    assert [p["number"] for p in plays] == list(range(1, body["data"]["play_count"] + 1))
    return plays


def test_revised_results_visible(client):
    week = _get(client, "schedule?week=8")["data"]["weeks"][-1]
    assert week["previous_rating_revision"] == 1
    identical = 0
    for fixture in week["fixtures"]:
        assert fixture["previous_revision"] == 1 and fixture["revision"] == 2
        key = fixture["fixture_id"]
        head = _get(client, "games/" + key)["data"]
        prior = _get(client, "games/" + key + "?revision=1")["data"]
        assert head["result"] == fixture and prior["result"]["previous_revision"] is None
        assert [r["revision"] for r in head["revisions"]] == [2, 1]
        assert head["week"]["rating_revision"] == 2 and prior["week"]["rating_revision"] == 1
        assert head["provenance"]["rating_run_id"] != prior["provenance"]["rating_run_id"]
        assert head["provenance"]["seed"] == prior["provenance"]["seed"]
        assert isinstance(head["provenance"]["seed"], str)
        if head["provenance"]["play_log_sha"] == prior["provenance"]["play_log_sha"]:
            plays = _plays(client, key, 1)
            assert plays == _plays(client, key, 2)
            assert len(plays) == head["result"]["play_count"]
            for side in ("home", "away"):
                assert plays[-1][side + "_points_after"] == fixture[side + "_points"]
                assert len(head["lineups"][side]) == 24
            identical += 1
    assert identical >= 1


def test_replay_cursor_bound_to_game_revision_and_subject(client):
    games = _get(client, "schedule?week=8")["data"]["weeks"][-1]["fixtures"]
    a, b = [f"games/{f['fixture_id']}/plays?" for f in games[:2]]
    token = _get(client, a + "revision=1&limit=1")["next_cursor"]
    tail = "revision=1&cursor=" + token
    assert _get(client, a + tail)["data"]["plays"][0]["number"] == 2
    for path in (a + "revision=2&cursor=" + token, b + tail):
        assert _get(client, path, 400)["error"]["code"] == "CURSOR_SCOPE_MISMATCH"
    assert _get(client, a + tail + "x", 400)["error"]["code"] == "BAD_CURSOR"
    assert client.post("/auth/demo-login", data={"persona": "manager"}).status_code == 303
    assert _get(client, a + tail, 400)["error"]["code"] == "CURSOR_SCOPE_MISMATCH"


def test_server_ordering_only(client, gridiron_app, monkeypatch):
    reader = _reader(gridiron_app, monkeypatch)
    fx = reads.games(reader, 1)[0]
    game = reads.current(fx)
    path = "games/" + fx["id"]
    before = [_get(client, p) for p in (path, path + "/plays", "standings?week=1")]
    key = reader.season.id + ":1"
    reader.state = dict(reader.state)
    reader.state["StandingRow"] = {key: list(reversed(reader.state["StandingRow"][key]))}
    for table in ("LineupSlot", "BoxStat", "Play"):
        group = reader.state[table][game["id"]]
        rows = strict_loads(unpack(group["payload"]))
        reader.state[table] = {game["id"]: dict(group, payload=pack(canonical_bytes(rows[::-1])))}
    after = [_get(client, p) for p in (path, path + "/plays", "standings?week=1")]
    assert before == after
    box = after[0]["data"]["box"]
    assert [r["display_order"] for r in box] == sorted(r["display_order"] for r in box)
    for side in after[0]["data"]["lineups"].values():
        assert all(
            set(s) == {"player_id", "alias", "side", "position", "slot", "kind", "jersey", "two_way"}
            for s in side
        )
    reader.state["Play"] = {}
    replay = _get(client, path + "/plays")
    assert replay["status"] == "unknown" and replay["reasons"][0]["code"] == "REPLAY_UNAVAILABLE"
    assert _get(client, path) == before[0]


def test_unfrozen_and_invalid_games(client, gridiron_app, monkeypatch):
    reader = _reader(gridiron_app, monkeypatch)
    fx = reads.games(reader, 1)[0]
    path = "games/" + fx["id"]
    assert _get(client, path + "?revision=5", 404)["error"]["code"] == "FIXTURE_NOT_FOUND"
    assert _get(client, "games/GFX-" + "0" * 64, 404)["error"]["code"] == "FIXTURE_NOT_FOUND"
    assert _get(client, "schedule?week=567", 404)["error"]["code"] == "WEEK_NOT_FOUND"
    w = reader.weeks[0]
    reader.weeks = (replace(w, current_rating_run_id=None, revision=0, state="OPEN"),)
    for endpoint in (path, path + "/plays", "standings?week=1", "schedule?week=1"):
        body = _get(client, endpoint)
        assert body["status"] == "unknown" and body["reasons"][0]["code"] == "WEEK_NOT_FROZEN"
        assert body["reasons"][0]["facts"]["cutoff_utc"]
        assert body["data"]["week"]["rating_revision"] is None


def test_summary_avoids_log_and_personal_data(client, monkeypatch):
    """A schedule or table read has no reason to touch game logs or player evidence."""
    from focus.data.gridiron_reads import GridironReadModels

    def forbidden(*args, **kwargs):
        pytest.fail("Summary read crossed into game children or personal data")

    monkeypatch.setattr(reads, "_children", forbidden)
    for name in ("synthetic_player", "enrollment_for", "aliases", "enrollments", "roster"):
        monkeypatch.setattr(GridironReadModels, name, property(forbidden))
    for path in ("standings?week=6", "schedule"):
        assert _get(client, path)["status"] == "ready"


def test_mid_correction_no_stale_standings_or_mixed_pages(client, gridiron_app, monkeypatch):
    reader = _reader(gridiron_app, monkeypatch)
    published = reader.weeks
    before = reader.week(8)
    game = reads.games(reader, 8)[-1]
    head, prior = game["versions"]
    path = "games/" + game["id"]
    reader.weeks = tuple(
        replace(w, current_rating_run_id=prior["rating_run_id"], revision=1) if w.number == 8 else w
        for w in published
    )
    # Simulate a client starting before the new revision becomes public.
    old = _get(client, path)
    assert [r["revision"] for r in old["data"]["revisions"]] == [1]
    token = _get(client, path + "/plays?limit=1")["next_cursor"]
    reader.weeks = published
    assert _get(client, path + "/plays?cursor=" + token, 409)["error"]["code"] == "CURSOR_STALE"
    assert before.current_rating_run_id == head["rating_run_id"]
    # A new rating has now arrived but one of its games has yet to be published.
    reader.state = dict(
        reader.state,
        GameResult={k: v for k, v in reader.state["GameResult"].items() if k != head["id"]},
    )
    pending = _get(client, path)
    assert pending["status"] == "unknown" and pending["reasons"][0]["code"] == "RESULT_PENDING"
    assert _get(client, path + "?revision=1")["data"]["result"] == old["data"]["result"]
    standings = _get(client, "standings?week=8")
    assert standings["status"] == "unknown" and not standings["data"]["rows"]
    assert standings["reasons"][0]["code"] == "STANDINGS_PENDING"
    assert _get(client, "standings?week=7")["status"] == "ready"


def test_empty_week_certified(client, gridiron_app, monkeypatch):
    reader = _reader(gridiron_app, monkeypatch)
    reader.state = dict(reader.state, Fixture={})
    schedule = _get(client, "schedule?week=1")
    assert schedule["status"] == "empty" and schedule["data"]["fixture_count"] == 0
    assert schedule["data"]["default_fixture_id"] is None
