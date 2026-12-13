"""Verify the optional HTTP surface and privacy gates at the registry boundary."""

from dataclasses import replace

from focus.mcp.catalog import catalog
from focus.web import api_gridiron, serializers_gridiron
from focus.web.app import create_app
from focus.web.openapi import build_openapi
from focus.web.operations import REGISTRY
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.gridiron_demo import demo_app

ROOT = "/api/v1/gridiron/"


def _login(app, who="gr-player"):
    http = app.test_client()
    assert http.post("/auth/demo-login", data={"persona": who}).status_code == 303
    return http


def _marked(document):
    data = document["data"]
    assert data["authority"] == "GAME_ONLY"
    assert data["official_employment_grade"] is False
    assert data["policy_status"] and data["league_mode"] and "week" in data
    return data


def _read(http, path, status="ready"):
    reply = http.get(ROOT + path)
    assert reply.status_code == 200, (path, reply.get_json())
    document = reply.get_json()
    assert document["status"] == status
    return _marked(document)


def test_gridiron_operations_registered(gridiron_app):
    services = gridiron_app.extensions["focus"]
    off = create_app(
        services=replace(services, settings=replace(services.settings, gridiron_enabled=False))
    )
    assert off.extensions["focus_registry"] is REGISTRY
    assert b"/css/gridiron" not in _login(off, "manager").get("/dashboard").data
    assert off.test_client().get(ROOT + "context").status_code == 404
    assert off.test_client().get("/api/v1/openapi.json").json == build_openapi(REGISTRY, "/")
    registry = gridiron_app.extensions["focus_registry"]
    http = gridiron_app.test_client()
    assert http.get(ROOT + "context").status_code == 401
    ops = [op for op in registry if op.path.startswith("/gridiron/")]
    assert len(ops) == 11 and len(registry) == len(REGISTRY) + 11
    assert catalog(registry) == catalog(REGISTRY)
    assert all(
        op.read_only and op.method == "GET" and not op.mcp_tool and not op.mcp_resource for op in ops
    )
    spec = http.get("/api/v1/openapi.json").json
    assert spec == build_openapi(registry, "/")
    rules = {
        (rule.endpoint, rule.rule.replace("<", "{").replace(">", "}"))
        for rule in gridiron_app.url_map.iter_rules()
        if rule.rule.startswith(ROOT)
    }
    assert rules == {(op.name, "/api/v1" + op.path) for op in ops}
    for op in ops:
        assert spec["paths"][op.path]["get"]["operationId"] == op.name
        assert op.data_schema["additionalProperties"] is False
    for op in REGISTRY:
        assert registry[op.name] is op
    # An explicit base registry and the disabled switch expose the same application.
    original = create_app(services=off.extensions["focus"], registry=type(REGISTRY)(REGISTRY))
    for path in ("/api/v1/openapi.json", "/api/docs"):
        assert off.test_client().get(path).data == original.test_client().get(path).data


def test_game_only_fields_everywhere(gridiron_app, tmp_path):
    http = _login(gridiron_app)
    info = _read(http, "context")
    assert info["week_count"] == 12 and info["franchise_count"] == 6
    schedule = _read(http, "schedule?week=8")
    game = "games/" + schedule["default_fixture_id"]
    own = _read(http, "me")
    team = "franchises/" + own["franchise_id"]
    for path in (
        "standings",
        game,
        game + "/plays",
        team,
        team + "/receipts",
        "players/" + own["player_id"],
        "attributes",
    ):
        data = _read(http, path)
        assert data["week"] and data["league_mode"] == "FIXTURE"
        assert data["policy_status"] == "DEMONSTRATION"
    assert "rows" not in _read(http, "leaders", "blocked")
    assert (
        _read(
            http,
            "franchises/" + next(f["id"] for f in info["franchises"] if f["code"] == "VLT") + "?week=6",
            "unknown",
        )["summary"]["overall"]
        is None
    )
    empty = _login(demo_app(tmp_path))
    assert _read(empty, "context", "unknown")["week"] is None
    assert empty.get(ROOT + "schedule?season=not-published").status_code == 404
    assert http.get(ROOT + "standings?week=999").status_code == 404
    assert http.get(ROOT + "standings?week=8&week=9").status_code == 400
    assert http.get(ROOT + "me?person=override").status_code == 400


def test_player_card_visibility_fixture(gridiron_app):
    http = _login(gridiron_app)
    own = _read(http, "me")
    path = "players/" + own["player_id"] + "?week=5"
    assert _read(http, path)["alias"] == own["alias"]
    assert _read(_login(gridiron_app, "gr-lead"), path)["alias"] == own["alias"]
    for persona in ("manager", "lead-prod-a"):
        other = _login(gridiron_app, persona)
        for target in (path, "players/GPL-" + "0" * 64):
            response = other.get(ROOT + target)
            assert response.status_code == 404
            assert "PLAYER_NOT_FOUND" in response.get_data(as_text=True)
            assert own["alias"] not in response.get_data(as_text=True)
    svc = gridiron_app.extensions["focus"]
    reader = api_gridiron.read_models(svc)
    player = DEMO_PERSONAS["gr-player"]
    steel = replace(
        player, scope=replace(player.scope, person="DEMO-GR-STL-24", teams=frozenset({"DEMO-STL"}))
    )
    pid = next(e.player_id for e in reader.enrollments if e.decision == "OPT_OUT")
    assert http.get(ROOT + "players/" + pid + "?week=6").status_code == 404
    ctx = RequestContext(steel, svc.settings, svc, "test-opt-out")
    op = gridiron_app.extensions["focus_registry"]["get_gridiron_player_card"]
    result = api_gridiron.dispatch(ctx, op, {"player_id": pid, "week": 6})
    assert result["status"] == "blocked" and result["reasons"][0]["code"] == "NOT_ENROLLED"
    assert "alias" not in _marked(result)


def test_player_cards_blocked_live(gridiron_app, monkeypatch):
    # A synthetic configuration exercises both gates without opening a live connection.
    svc = gridiron_app.extensions["focus"]
    registry = gridiron_app.extensions["focus_registry"]
    reader = api_gridiron.read_models(svc)
    settings = replace(svc.settings, mode="live")
    ctx = RequestContext(DEMO_PERSONAS["gr-lead"], settings, svc, "test-gates")
    team = next(f.id for f in reader.franchises if f.code == "RIV")
    # Riveters have no game at the final. No synthetic-person lineup is
    # relabeled as a live avatar lineup in this policy test.
    params = {"franchise_id": team, "week": 12}
    op = registry["get_gridiron_team_card"]

    def unexpected_read(*_):
        raise AssertionError("Unconfirmed league must not read a season")

    with monkeypatch.context() as patch:
        patch.setattr(serializers_gridiron, "read_models", unexpected_read)
        result = api_gridiron.dispatch(ctx, op, params)
        assert result["status"] == "blocked"
        assert result["reasons"][0]["code"] == "GRIDIRON_LIVE_NOT_CONFIRMED"
        _marked(result)
    reader.league = replace(reader.league, mode="LIVE_TEAM")
    reader.policy = replace(reader.policy, live_confirmed=True)
    reader.gate_context = replace(
        reader.gate_context, settings=settings, league=reader.league, policy=reader.policy
    )
    monkeypatch.setattr(
        api_gridiron, "capabilities", lambda *_: {"enabled": True, "player_cards": False}
    )
    monkeypatch.setattr(serializers_gridiron, "read_models", lambda *_: reader)
    result = api_gridiron.dispatch(ctx, op, params)
    assert result["status"] == "ready" and _marked(result)["league_mode"] == "LIVE_TEAM"
    assert len(result["data"]["roster"]) == 24
    assert all(row["kind"] == "AVATAR" and row["player_id"] is None for row in result["data"]["roster"])
    for name in ("me", "player_card"):
        result = api_gridiron.dispatch(ctx, registry["get_gridiron_" + name], {})
        assert result["status"] == "blocked" and result["reasons"][0]["code"] == "PLAYER_CARDS_DISABLED"
        assert "player_id" not in _marked(result)
