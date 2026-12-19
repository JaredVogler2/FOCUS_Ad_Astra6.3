"""A68. Explicit coordinates are checked before even the first repository call."""

from dataclasses import replace

import pytest

from focus.web.app import create_app
from focus.web.envelope import ApiError
from focus.web.operations import REGISTRY
from focus.web.routes import invoke_read
from focus.web.security import DEMO_PERSONAS, RequestContext
from tests.integration.test_no_artifact_decode import published_web, read_params  # noqa: F401


def _login(client, persona):
    assert client.post("/auth/demo-login", data={"persona": persona}).status_code == 303


def _error(response, status):
    assert response.status_code == status
    return {k: v for k, v in response.json["error"].items() if k != "request_id"}


def test_scope_before_fetch_everywhere(published_web):  # noqa: F811
    web, _ = published_web

    class NoReads:
        def __getattr__(self, key):
            pytest.fail(f"unauthorized read of {key}")

    scoped = replace(web, repositories=NoReads())
    client = create_app(services=scoped).test_client()
    persona = "lead-prod-b"
    context = RequestContext(DEMO_PERSONAS[persona], web.settings, scoped, "scope-test")
    _login(client, persona)
    tested = []
    for op in REGISTRY:
        props = op.query_schema["properties"]
        if not op.read_only or not {"team", "level"}.intersection(props):
            continue
        path, query = read_params(op, "lead-prod-a")
        response = client.get("/api/v1" + op.path.format(**path), query_string=query)
        code = (
            "FORBIDDEN"
            if op.grants and op.grants.isdisjoint(DEMO_PERSONAS[persona].grants)
            else "OUT_OF_SCOPE"
        )
        assert _error(response, 403)["code"] == code, op.name
        if op.mcp_tool:
            with pytest.raises(ApiError, match=code):
                invoke_read(context, op, path | query)
        tested.append(op.name)
    assert {
        "list_jobs",
        "get_performance_rollup",
        "get_performance_jobs",
        "get_team_lead",
        "get_shiftbook",
    } <= set(tested)
    _login(client, "mechanic-a05")
    assert _error(client.get("/api/v1/myday?person=DEMO-A1-04"), 403)["code"] == "OUT_OF_SCOPE"
    print("SCOPE_BEFORE_READ", len(tested), "team filters + person, repository calls 0")


def assert_restricted_reads(web):
    client = create_app(services=web).test_client()
    _login(client, "manager")
    job = client.get("/api/v1/jobs?team=PROD-A&limit=1").json["data"]["jobs"][0]
    manager = client.get("/api/v1/aircraft/1301").json["data"]
    assert manager["cost"]["daily_rate_cents"] is not None
    assert b"DEMO-A1-" in client.get("/api/v1/shiftbook?team=PROD-A").data
    _login(client, "lead-prod-b")
    real = _error(client.get("/api/v1/jobs/" + job["job_id"]), 404)
    missing = _error(client.get("/api/v1/jobs/JOB-" + "0" * 64), 404)
    assert real == missing and real["code"] == "NOT_FOUND"
    assert _error(client.get("/api/v1/jobs?team=PROD-A"), 403)["code"] == "OUT_OF_SCOPE"
    _login(client, "lead-prod-a")
    assert client.get("/api/v1/economics").status_code == 403
    for route in ("shiftbook", "team-lead", "gantt", "workforce"):
        reply = client.get("/api/v1/" + route)
        assert reply.status_code == 200 and b"DEMO-B1-" not in reply.data
    for route in ("fleet", "aircraft/1301", "criticality"):
        reply = client.get("/api/v1/" + route).json
        assert "ECONOMICS_RESTRICTED" in {r["code"] for r in reply["reasons"]}
        data = reply["data"]
        if route == "fleet":
            assert all(a["controllable_cost_cents"] is None for a in data["aircraft"])
        elif route == "criticality":
            assert all(a["cost_per_day_usd"] is None for a in data["lines"])
        else:
            assert data["cost"] is None


def test_people_redacted_outside_scope_and_economics_withheld(published_web):  # noqa: F811
    assert_restricted_reads(published_web[0])
