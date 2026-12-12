"""Generate the OpenAPI 3.1 description of the mounted FOCUS registry."""

from copy import deepcopy

from focus import __version__

from .envelope import STATUSES
from .operations import Operation, Registry, object_schema


def _error_schema() -> dict:
    fields = {name: {"type": "string"} for name in ("code", "message", "request_id")}
    return object_schema({"error": object_schema(fields, fields)}, ("error",))


def _success_schema(op: Operation) -> dict:
    fields = {
        "schema_version": {"type": "integer", "const": 1},
        "status": {"type": "string", "enum": sorted(STATUSES)},
        "source_run_id": {"type": ["string", "null"]},
        "plan_id": {"type": ["string", "null"]},
        "policy_id": {"type": ["string", "null"]},
        "evaluation_id": {"type": ["string", "null"]},
        "as_of_utc": {"type": ["string", "null"], "format": "date-time"},
        "purpose": {"enum": ["EXECUTABLE", "FORECAST", "SCENARIO", None]},
        "coverage": {"type": ["object", "null"]},
        "manifest": {"type": ["object", "null"]},
        "data": op.data_schema,
        "reasons": {"type": "array", "items": {"$ref": "#/components/schemas/Reason"}},
        "next_cursor": {"type": ["string", "null"]},
    }
    return object_schema(fields, fields)


def _describe(op: Operation) -> dict:
    security = []
    if op.grants is not None:
        for provider in ("positConnectKey", "trustedSso"):
            credentials = {provider: []}
            if not op.read_only:
                credentials["csrf"] = []
            security.append(credentials)
    result = {
        "operationId": op.name,
        "tags": list(op.tags),
        "security": security,
        "parameters": [
            {
                "name": name,
                "in": location,
                "required": name in schema.get("required", ()),
                "schema": spec,
            }
            for location, schema in (("path", op.path_schema), ("query", op.query_schema))
            for name, spec in schema.get("properties", {}).items()
        ],
        "responses": {
            str(op.success_status): {
                "description": "Request queued" if op.success_status == 202 else "Operation completed",
                "content": {"application/json": {"schema": _success_schema(op)}},
            },
            "default": {
                "description": "Request failed. The request ID identifies the failure in server logs.",
                "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
            },
        },
        "x-focus-grants": None if op.grants is None else sorted(op.grants),
        "x-focus-read-only": op.read_only,
        "x-focus-read-models": list(op.read_models),
        "x-mcp-tool": op.mcp_tool,
        "x-mcp-resource": op.mcp_resource,
    }
    if op.body_schema is not None:
        result["requestBody"] = {
            "required": True,
            "content": {"application/json": {"schema": op.body_schema}},
        }
    return result


def build_openapi(registry: Registry, script_root: str) -> dict:
    """Return a standalone document with paths relative to the deployment mount."""
    paths = {}
    for op in registry:
        paths.setdefault(op.path, {})[op.method.lower()] = _describe(op)
    reason = {
        "code": {"type": "string"},
        "message": {"type": "string"},
        "next_action": {"type": "string"},
        "facts": {"type": "object"},
    }
    return {
        "openapi": "3.1.0",
        "info": {"title": "FOCUS Manufacturing Scheduling API", "version": __version__},
        "servers": [{"url": script_root.rstrip("/") + "/api/v1"}],
        "paths": deepcopy(paths),
        "components": {
            "schemas": {"Error": _error_schema(), "Reason": object_schema(reason, reason)},
            "securitySchemes": {
                "positConnectKey": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "Authorization",
                    "description": "Connect resolves Key <api-key> to the caller's identity.",
                },
                "trustedSso": {
                    "type": "apiKey",
                    "in": "header",
                    "name": "X-Forwarded-User",
                    "description": "The trusted SSO proxy supplies this header.",
                },
                "csrf": {"type": "apiKey", "in": "header", "name": "X-CSRF-Token"},
            },
        },
    }
