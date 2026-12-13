"""Check the shared HTTP, OpenAPI, documentation and MCP surface (stages 03 and 26)."""

from dataclasses import replace

import pytest
from werkzeug.datastructures import MultiDict

from focus.config import load_settings
from focus.mcp.catalog import catalog
from focus.web.app import create_app
from focus.web.envelope import ApiError
from focus.web.openapi import build_openapi
from focus.web.operations import (
    IDEMPOTENCY_KEY,
    REGISTRY,
    RUN_VIEW,
    WORKER_KINDS,
    Registry,
    object_schema,
    validate_body,
    validate_parameters,
)

RUN_ID = "WRK-" + "a" * 64


def test_registry_generates_routes_openapi_mcp():
    app = create_app(load_settings({"FOCUS_GRIDIRON_ENABLED": "false"}))
    client = app.test_client()
    expected = {(op.method, op.path, op.name) for op in REGISTRY}
    # Stage 03 essentials. The exact stage 26 set is pinned against the reference.
    assert expected >= {
        ("GET", "/context", "get_context"),
        ("GET", "/runs/{run_id}", "get_run"),
        ("GET", "/pipeline-runs/{pipeline_id}", "get_pipeline_run"),
        ("GET", "/source-runs/{source_run_id}", "get_source_run"),
        ("POST", "/runs/{run_id}/cancel", "cancel_run"),
    }
    routes = {
        (method, rule.rule.removeprefix("/api/v1").replace("<", "{").replace(">", "}"), rule.endpoint)
        for rule in app.url_map.iter_rules()
        if rule.rule.startswith("/api/v1/") and rule.rule != "/api/v1/openapi.json"
        for method in rule.methods - {"HEAD", "OPTIONS"}
    }
    assert routes == expected

    response = client.get("/api/v1/openapi.json", environ_overrides={"SCRIPT_NAME": "/focus"})
    assert response.status_code == 200
    spec = response.get_json()
    assert spec == build_openapi(REGISTRY, "/focus/")
    assert spec["servers"] == [{"url": "/focus/api/v1"}]
    assert spec["openapi"] == "3.1.0"
    assert spec["info"]["title"] == "FOCUS Manufacturing Scheduling API"
    assert {
        (method.upper(), path, item["operationId"])
        for path, entry in spec["paths"].items()
        for method, item in entry.items()
    } == expected
    assert set(spec["components"]["securitySchemes"]) == {"positConnectKey", "trustedSso", "csrf"}

    docs = client.get("/api/docs")
    assert docs.status_code == 200
    page = docs.get_data(as_text=True)
    assert page.count("Public") == 1
    for op in REGISTRY:
        assert op.name in page and "/api/v1" + op.path in page
        assert op.read_models
        entry = spec["paths"][op.path][op.method.lower()]
        assert entry["x-focus-grants"] == (None if op.grants is None else sorted(op.grants))
        assert entry["x-focus-read-only"] is op.read_only
        assert entry["x-focus-read-models"] == list(op.read_models)
        assert entry["x-mcp-tool"] is op.mcp_tool
        assert entry["x-mcp-resource"] == op.mcp_resource
        assert bool(entry["security"]) is (op.grants is not None)
        if op.read_only:
            assert "requestBody" not in entry
        else:
            assert all("csrf" in requirement for requirement in entry["security"])
            assert entry["requestBody"]["content"]["application/json"]["schema"] == op.body_schema
        success = entry["responses"][str(op.success_status)]["content"]["application/json"]["schema"]
        assert success["properties"]["data"] == op.data_schema

    mcp = catalog(REGISTRY)
    assert {tool["name"] for tool in mcp["tools"]} == {op.name for op in REGISTRY if op.mcp_tool}
    assert {item["uri"] for item in mcp["resources"]} == {
        op.mcp_resource for op in REGISTRY if op.mcp_resource and "{" not in op.mcp_resource
    }
    assert {item["uriTemplate"] for item in mcp["resourceTemplates"]} == {
        op.mcp_resource for op in REGISTRY if op.mcp_resource and "{" in op.mcp_resource
    }
    assert not {op.name for op in REGISTRY if op.mcp_tool and not op.read_only}


def test_test_commands_can_only_be_injected_into_a_separate_registry():
    schema = object_schema(
        {"idempotency_key": IDEMPOTENCY_KEY, "budget_seconds": {"type": "integer", "minimum": 1}},
        ("idempotency_key", "budget_seconds"),
    )
    command = replace(
        REGISTRY["cancel_run"],
        name="test_enqueue",
        path="/test-enqueue",
        path_schema=object_schema(),
        success_status=202,
        body_schema=schema,
        data_schema=RUN_VIEW,
        handler="focus.web.api.enqueue",
    )
    other = Registry(REGISTRY)
    other.register(command)
    assert len(other) == len(REGISTRY) + 1
    assert WORKER_KINDS[command.name] == ("test", "app")
    assert WORKER_KINDS["create_ie_review"] == ("ie_review", "app")
    assert "cancel_run" not in WORKER_KINDS
    with pytest.raises(KeyError):
        REGISTRY[command.name]
    assert catalog(other) == catalog(REGISTRY)
    assert "202" in build_openapi(other, "")["paths"][command.path]["post"]["responses"]
    assert command.path not in build_openapi(REGISTRY, "")["paths"]
    body = {"idempotency_key": "demo-id:1", "budget_seconds": 1}
    assert validate_body(command, body) == body
    for edit in (
        {"idempotency_key": "short"},
        {"idempotency_key": "space here"},
        {"budget_seconds": True},
        {"budget_seconds": "1"},
        {"budget_seconds": 0},
    ):
        with pytest.raises(ApiError, match="INVALID_BODY"):
            validate_body(command, body | edit)


@pytest.mark.parametrize(
    ("name", "changes"),
    [
        ("get_run", {"read_only": False}),
        ("get_run", {"grants": None}),
        ("get_run", {"grants": frozenset({"typo"})}),
        ("get_run", {"mcp_resource": "focus://runs/{job_id}"}),
        ("get_run", {"mcp_resource": "focus://runs/{run_id}/{run_id}"}),
        ("get_run", {"mcp_resource": "focus://runs?run_id={run_id}"}),
        ("get_run", {"read_models": ()}),
        ("get_run", {"path_schema": object_schema()}),
        ("get_run", {"query_schema": object_schema({"role": {"type": "string"}})}),
        ("get_run", {"query_schema": object_schema({"query": {"type": "array"}})}),
        ("get_run", {"body_schema": object_schema()}),
        ("cancel_run", {"read_only": True}),
        ("cancel_run", {"mcp_tool": True}),
        ("cancel_run", {"mcp_resource": "focus://cancel"}),
        ("cancel_run", {"body_schema": {"type": "object", "additionalProperties": True}}),
        ("cancel_run", {"success_status": 202}),
    ],
)
def test_invalid_operations_fail_on_registration(name, changes):
    with pytest.raises(ValueError):
        Registry([replace(REGISTRY[name], **changes)])


def test_duplicate_operations_cannot_shadow_a_route_or_name():
    registry = Registry(REGISTRY)
    for edit in (
        {"name": "get_another_run"},
        {"path": "/other/{run_id}"},
        {"name": "get_another_run", "path": "/other/{run_id}"},  # same resource URI
    ):
        with pytest.raises(ValueError):
            registry.register(replace(REGISTRY["get_run"], **edit))


def test_typed_parameters_and_repeats():
    op = replace(
        REGISTRY["get_run"],
        query_schema=object_schema(
            {
                "page": {"type": "integer", "minimum": 1, "maximum": 3},
                "details": {"type": "boolean"},
            }
        ),
    )
    path = {"run_id": RUN_ID}
    assert validate_parameters(op, path, {"details": "false", "page": "1"}) == {
        **path,
        "details": False,
        "page": 1,
    }
    for params in ({"page": "1.0"}, {"page": "4"}, {"details": "yes"}, {"extra": "x"}):
        with pytest.raises(ApiError, match="INVALID_PARAMETER"):
            validate_parameters(op, path, params)
    with pytest.raises(ApiError, match="REPEATED_PARAMETER"):
        validate_parameters(op, path, MultiDict([("page", "1"), ("page", "2")]))
    with pytest.raises(ApiError, match="INVALID_PARAMETER"):
        validate_parameters(op, {"run_id": "RUN-" + "a" * 64}, {})


@pytest.mark.parametrize("name", ["grants", "scope", "role", "subject", "_server", "run_id"])
def test_server_and_path_fields_cannot_be_resubmitted(name):
    op = REGISTRY["cancel_run"]
    with pytest.raises(ApiError, match="INVALID_PARAMETER") as query:
        validate_parameters(op, {"run_id": RUN_ID}, {name: "bad"})
    assert query.value.http_status == 400
    with pytest.raises(ApiError, match="INVALID_BODY") as body:
        validate_body(op, {name: "bad"})
    assert body.value.http_status == 422


def test_cancel_reason_is_optional_and_bounded():
    op = REGISTRY["cancel_run"]
    assert validate_body(op, {}) == {}
    assert validate_body(op, {"reason": "x" * 200}) == {"reason": "x" * 200}
    for invalid in ({"reason": "x" * 201}, {"reason": 0}, {"idempotency_key": "example-id"}, [], None):
        with pytest.raises(ApiError, match="INVALID_BODY"):
            validate_body(op, invalid)
