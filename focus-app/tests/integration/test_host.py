"""Exercise real HTTP dispatch with only injected fixture workers (P03-25)."""

from dataclasses import replace

import pytest

from focus.config import load_settings
from focus.runtime import FixtureRepositories
from focus.web.app import create_app
from focus.web.operations import IDEMPOTENCY_KEY, REGISTRY, RUN_VIEW, Registry, object_schema

URL = "/api/v1/test-enqueue"
BODY = {"idempotency_key": "test-key-01", "budget_seconds": 45}
MISSING = "WRK-" + "f" * 64


def _registry():
    result = Registry(REGISTRY)
    result.register(
        replace(
            REGISTRY["cancel_run"],
            name="test_enqueue",
            path="/test-enqueue",
            grants=frozenset({"reader"}),
            path_schema=object_schema(),
            success_status=202,
            data_schema=RUN_VIEW,
            handler="focus.web.api.enqueue",
            body_schema=object_schema(
                {"idempotency_key": IDEMPOTENCY_KEY, "budget_seconds": {"type": "integer"}},
                ("idempotency_key",),
            ),
        )
    )
    result.register(
        replace(
            REGISTRY["get_context"],
            name="test_scoped",
            path="/test-scoped",
            grants=frozenset({"reader"}),
            mcp_resource=None,
            query_schema=object_schema({"team": {"type": "string"}}, ("team",)),
        )
    )
    return result


def _login(client, persona="manager"):
    result = client.post("/auth/demo-login", data={"persona": persona})
    assert result.status_code == 303
    assert {"HttpOnly", "SameSite=Lax"} <= set(result.headers["Set-Cookie"].split("; "))
    token = client.get("/api/v1/context").json["data"]["csrf_token"]
    assert token and token not in result.headers["Set-Cookie"]
    return {"X-CSRF-Token": token}


@pytest.fixture
def workspace(tmp_path):
    return create_app(
        settings=load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)}), registry=_registry()
    )


def test_no_data_launch(tmp_path):
    client = create_app(load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path / "unused")})).test_client()
    assert client.get("/").status_code == 200
    first = client.get("/dashboard")
    assert (first.status_code, first.location) == (302, "/")
    context = client.get("/api/v1/context").json
    assert context["status"] == "unknown" and "NO_SOURCE_RUN" in [r["code"] for r in context["reasons"]]
    assert not context["data"]["identity"]["authenticated"]
    assert not {"source", "plans", "scope", "choices"} & context["data"].keys()
    assert client.get("/health/live").json["status"] == "live"
    assert client.get("/health/ready").status_code == 503
    assert client.get(URL).status_code == 404
    assert client.post(URL, json=BODY).status_code == 404
    assert not list(tmp_path.iterdir())


def test_prefix_and_session_isolation(workspace):
    client = workspace.test_client()
    env = {"SCRIPT_NAME": "/project/focus"}
    result = client.get("/", environ_overrides=env)
    assert b"/project/focus/auth/demo-login" in result.data
    for target in (
        "//example.invalid",
        "https://example.invalid",
        "/dashboard/../bad",
        "/project/focus/dashboard/classic",
    ):
        response = client.post(
            "/auth/demo-login", data={"persona": "manager", "next": target}, environ_overrides=env
        )
        assert response.location == "/project/focus/dashboard" + (
            "/classic" if target.endswith("classic") else ""
        )
    assert b'data-layout="classic"' in client.get("/dashboard/classic", environ_overrides=env).data
    token = client.get("/api/v1/context").json["data"]["csrf_token"]
    assert client.post("/auth/logout", data={"csrf_token": token}).status_code == 303
    assert client.get("/dashboard").status_code == 302
    assert client.post(URL, json=BODY, headers={"X-CSRF-Token": token}).status_code == 403


def test_post_requires_same_origin_json_and_csrf(workspace):
    client = workspace.test_client()
    headers = _login(client)
    for header, code in [
        ({"Sec-Fetch-Site": "cross-site"}, "CROSS_SITE_REQUEST"),
        ({"Origin": "https://bad.invalid"}, "ORIGIN_MISMATCH"),
        ({"X-CSRF-Token": ""}, "CSRF_INVALID"),
    ]:
        response = client.post(URL, json=BODY, headers={**headers, **header})
        assert response.status_code == 403 and response.json["error"]["code"] == code
    assert client.post(URL, headers=headers, data=BODY).status_code == 415
    assert client.post(URL, json=BODY).status_code == 403
    assert client.post(URL, json=BODY, headers=headers).status_code == 202


def test_grants_are_server_owned(workspace):
    client = workspace.test_client()
    headers = _login(client)
    for field in ("subject", "role", "grants", "scope", "scope_key", "_server"):
        assert client.post(URL, json={**BODY, field: "manager"}, headers=headers).status_code == 422
        assert client.post(URL + "?" + field + "=x", json=BODY, headers=headers).status_code == 400
    assert client.get("/api/v1/context?team=a&team=b").json["error"]["code"] == "REPEATED_PARAMETER"
    result = client.post(URL, json=BODY, headers=headers)
    assert result.status_code == 202 and not result.json["data"]["replayed"]


def test_command_idempotency(workspace):
    client = workspace.test_client()
    headers = _login(client)
    run = client.post(URL, json=BODY, headers=headers)
    assert run.status_code == 202
    data = run.json["data"]
    second = client.post(URL, json=dict(reversed(BODY.items())), headers=headers)
    assert second.json["data"] == {**data, "replayed": True}
    assert client.post(URL, json={**BODY, "budget_seconds": 1}, headers=headers).status_code == 409
    limit = workspace.extensions["focus"].policies.planning.int("api.command_budget_max_seconds")
    out = client.post(URL, json={**BODY, "budget_seconds": limit + 1}, headers=headers)
    assert out.status_code == 422 and out.json["error"]["code"] == "BUDGET_TOO_LARGE"
    path = "/api/v1/runs/" + data["run_id"]
    assert client.get(path).json["data"] == data
    other = workspace.test_client()
    other_headers = _login(other, "lead-prod-a")
    denied = other.get(path)
    absent = other.get("/api/v1/runs/" + MISSING)
    assert denied.status_code == absent.status_code == 404
    assert denied.json["error"]["message"] == absent.json["error"]["message"]
    assert other.post(path + "/cancel", headers=other_headers, json={}).status_code == 404
    cancellation = client.post(path + "/cancel", headers=headers, json={"reason": "test"})
    assert cancellation.status_code == 200 and cancellation.json["data"]["cancel_requested"]
    # P03-26 keeps the queued state until a worker acknowledges the request.
    assert client.get(path).json["data"]["status"] == "queued"


def test_scope_before_fetch():
    class Spy(FixtureRepositories):
        reads = 0

        def heads(self, scope_key):
            self.reads += 1
            return super().heads(scope_key)

    spy = Spy()
    client = create_app(load_settings({}), repositories=spy, registry=_registry()).test_client()
    client.post("/auth/demo-login", data={"persona": "lead-prod-a"})
    result = client.get("/api/v1/test-scoped?team=PROD-B")
    assert result.status_code == 403 and result.json["error"]["code"] == "OUT_OF_SCOPE"
    assert spy.reads == 0
    assert client.get("/api/v1/test-scoped?team=PROD-A").status_code == 200
    assert spy.reads == 1


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("", 400),
        ('{"a":1,"a":2}', 400),
        ('{"a":NaN}', 400),
        ('{"a":1.0}', 400),
        ("[]", 422),
        ("null", 422),
        ('{"idempotency_key":"samplekey","budget_seconds":true}', 422),
    ],
)
def test_strict_body_decoding(workspace, body, expected):
    client = workspace.test_client()
    output = client.post(URL, data=body, content_type="application/json", headers=_login(client))
    assert output.status_code == expected


def test_get_never_writes(tmp_path):
    from focus.data.fixture_store import FixtureStore
    from focus.data.plan_store import Plans

    class ReadsOnly:
        def get(self, *args, **kwargs):
            return None

        def insert(self, *args, **kwargs):
            raise AssertionError("unexpected write")

        request_cancel = insert

    store = FixtureRepositories()
    store.worker_runs = ReadsOnly()
    store.plans = Plans(FixtureStore(tmp_path / "read-only"))
    app = create_app(load_settings({}), repositories=store)
    client = app.test_client()
    _login(client)
    engineering = app.test_client()
    _login(engineering, "ie")
    for op in REGISTRY:
        if op.read_only:
            from tests.integration.test_no_artifact_decode import get

            response = get(client, op)
            if op.name == "get_support_inbox":
                assert response.status_code == 403
                assert "Set-Cookie" not in response.headers
                response = get(engineering, op, "ie")
                assert response.status_code == 200
            else:
                assert response.status_code in (200, 404), op.name
            assert "Set-Cookie" not in response.headers
    assert not (tmp_path / "read-only").exists()


def test_security_headers_and_errors(workspace):
    client = workspace.test_client()
    for path in (
        "/",
        "/dashboard",
        "/health/live",
        "/health/ready",
        "/api/v1/context",
        "/api/docs",
        "/api/v1/openapi.json",
        "/missing",
        "/api/v1/missing",
    ):
        response = client.get(path, headers={"X-Request-ID": "request.demo-01"})
        assert response.status_code < 500 or path == "/health/ready"
        assert response.headers["X-Request-ID"] == "request.demo-01"
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert "unsafe-inline" not in response.headers["Content-Security-Policy"]
    assert (
        client.get("/api/v1/context", headers={"X-Request-ID": "bad"}).headers["X-Request-ID"] != "bad"
    )


def test_mcp_disabled_by_default(workspace):
    assert workspace.test_client().post("/mcp", json={}).status_code == 404
    client = create_app(load_settings({"FOCUS_MCP_ENABLED": "true"})).test_client()
    assert client.get("/mcp").status_code == 405
    query = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "get_context", "arguments": {}},
    }
    result = client.post("/mcp", json=query)
    assert (
        result.status_code == 200 and result.json["result"]["structuredContent"]["status"] == "unknown"
    )
    assert client.post("/mcp", json=[query]).status_code == 400
    assert (
        client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code
        == 202
    )
    assert client.post("/mcp", json=query, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
