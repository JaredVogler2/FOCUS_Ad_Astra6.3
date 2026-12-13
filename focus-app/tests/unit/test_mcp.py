import io
import json
import sys
from dataclasses import replace

import pytest

from focus.config import load_settings
from focus.mcp.catalog import catalog
from focus.mcp.server import dispatch
from focus.mcp.stdio import run
from focus.runtime import build_services
from focus.web.app import create_app
from focus.web.operations import REGISTRY


def _request(method, **params):
    return {"jsonrpc": "2.0", "id": 0, "method": method, "params": params}


def _call(method, **params):
    return dispatch(_request(method, **params), None, REGISTRY)


@pytest.fixture
def client():
    return create_app(load_settings({"FOCUS_MCP_ENABLED": "true"})).test_client()


def test_mcp_disabled_by_default(client):
    context = _request("tools/call", name="get_context")
    disabled = create_app(load_settings({})).test_client()
    assert disabled.post("/mcp", json=context).status_code == 404
    assert client.get("/mcp").status_code == 405
    result = client.post("/mcp", json=context).get_json()["result"]
    body = result["structuredContent"]
    assert body["status"] == "unknown"
    assert body["data"]["csrf_token"] is None
    assert json.loads(result["content"][0]["text"]) == body


def test_read_only_catalog():
    assert _call("ping") == {"id": 0, "jsonrpc": "2.0", "result": {}}
    init = _call("initialize")["result"]
    assert init["protocolVersion"] == "2025-06-18"
    assert init["serverInfo"]["name"] == "focus-scheduling"
    assert init["instructions"].startswith("Read-only")
    tools = _call("tools/list")["result"]["tools"]
    assert {tool["name"] for tool in tools} == {op.name for op in REGISTRY if op.mcp_tool}
    for tool in tools:
        assert tool["annotations"] == {
            "readOnlyHint": True,
            "idempotentHint": True,
            "destructiveHint": False,
            "openWorldHint": False,
        }
        assert not tool["inputSchema"]["additionalProperties"]
    resources = _call("resources/list")["result"]["resources"]
    templates = _call("resources/templates/list")["result"]["resourceTemplates"]
    assert {r["uri"] for r in resources} == {
        "focus://context",
        "focus://fleet",
        "focus://performance",
        "focus://twin",
        "focus://objective",
    }
    assert {r["uriTemplate"] for r in templates} == {
        "focus://aircraft/{line}",
        "focus://jobs/{job_id}",
        "focus://plans/{plan_id}",
        "focus://runs/{run_id}",
        "focus://scenarios/{scenario_id}",
        "focus://explanations/{explanation_id}",
    }
    op = REGISTRY["get_context"]
    assert catalog([replace(op, path="/gridiron/cards"), replace(op, mcp_tool=False)]) == {
        "tools": [],
        "resources": [],
        "resourceTemplates": [],
    }


@pytest.mark.parametrize(
    "payload, code",
    [
        ([], -32600),
        (None, -32600),
        ({"method": "ping"}, -32600),
        (dict(_request("ping"), id=True), -32600),
        (_request("unsupported"), -32601),
        (_request("tools/call", name="cancel_run"), -32602),
        (_request("tools/call", name="create_schedule_run"), -32602),
        (_request("tools/call", name="get_context", arguments={"scope": "*"}), -32602),
        (_request("tools/call", name="get_context", arguments=[]), -32602),
        (_request("tools/call", name="get_run", arguments={}), -32602),
        (_request("resources/read", uri="focus://runs/WRK-foo/cancel"), -32602),
        (_request("resources/read", uri="focus://context?grants=manager"), -32602),
    ],
)
def test_invalid_protocol_and_mutations_rejected(payload, code):
    assert dispatch(payload, None, REGISTRY)["error"]["code"] == code


def test_http_mcp_strict_framing_and_same_origin(client):
    payload = _request("ping")
    assert (
        client.post("/mcp", json=payload, headers={"Origin": "https://foreign.invalid"}).status_code
        == 403
    )
    assert client.post("/mcp", data="{}", content_type="text/plain").status_code == 415
    assert client.post("/mcp", json=[payload]).status_code == 400
    malformed = client.post("/mcp", data=b'{"id":1,"id":2}', content_type="application/json")
    assert malformed.status_code == 400
    assert malformed.get_json()["error"]["code"] == -32700
    notice = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notice.status_code == 202 and not notice.data


def test_http_mcp_uses_rest_permissions(client):
    run_id = "WRK-" + "e" * 64
    for payload in (
        _request("resources/read", uri=f"focus://runs/{run_id}"),
        _request("tools/call", name="get_run", arguments={"run_id": run_id}),
    ):
        error = client.post("/mcp", json=payload).get_json()["error"]
        assert error["data"]["error"]["code"] == "UNAUTHENTICATED"
    client.post("/auth/demo-login", json={"persona": "manager"})
    payload = _request("resources/read", uri="focus://context")
    assert client.post("/mcp", json=payload).status_code == 403
    rest = client.get("/api/v1/context").get_json()
    token = rest["data"]["csrf_token"]
    assert token
    response = client.post("/mcp", json=payload, headers={"X-CSRF-Token": token})
    assert token.encode() not in response.data
    rest["data"]["csrf_token"] = None
    assert json.loads(response.get_json()["result"]["contents"][0]["text"]) == rest


def test_internal_failure_omits_details(monkeypatch, client):
    def fail(*args):
        raise RuntimeError("private")

    monkeypatch.setattr("focus.web.routes.invoke_read", fail)
    response = client.post("/mcp", json=_request("tools/call", name="get_context"))
    assert response.get_json()["error"]["code"] == -32603
    assert b"private" not in response.data


def test_stdio_one_response_per_request(monkeypatch):
    payloads = [
        '{"jsonrpc":"2.0","method":"notifications/initialized"}',
        "{",
        "a" * 2048,
        json.dumps(_request("tools/call", name="get_context")),
        json.dumps(_request("ping")),
    ]
    stream = io.TextIOWrapper(io.BytesIO(("\n".join(payloads) + "\n").encode()))
    out = io.TextIOWrapper(io.BytesIO())
    services = build_services(load_settings({"FOCUS_MAX_CONTENT_LENGTH": "1024"}))
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdin", stream)
        patch.setattr(sys, "stdout", out)
        assert run(services, "manager") == 0
    bad, oversized, context, ping = [json.loads(line) for line in out.buffer.getvalue().splitlines()]
    assert bad["error"]["code"] == -32700
    assert oversized["error"]["code"] == -32600
    assert context["result"]["structuredContent"]["data"]["identity"]["persona"] == "manager"
    assert ping == _call("ping")
