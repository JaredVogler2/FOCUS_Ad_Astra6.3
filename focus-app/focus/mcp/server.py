"""Single-message JSON-RPC 2.0 dispatcher. Reads use the REST authorization path."""

import re

from focus import __version__
from focus.codec import canonical_bytes
from focus.mcp.catalog import catalog, eligible, input_schema
from focus.web.envelope import ApiError, error_body
from focus.web.schema import validate

PROTOCOL_VERSION = "2025-06-18"
_LISTS = {
    "tools/list": "tools",
    "resources/list": "resources",
    "resources/templates/list": "resourceTemplates",
}
_ERRORS = {
    -32700: "Parse error",
    -32600: "Invalid Request",
    -32601: "Method not found",
    -32602: "Invalid params",
    -32603: "Internal error",
}


def rpc_error(code: int, request_id=None) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": _ERRORS[code]}}


class _InvalidParams(Exception):
    pass


def _resource(registry, uri):
    if not isinstance(uri, str):
        raise _InvalidParams
    for op in registry:
        if not eligible(op) or not op.mcp_resource:
            continue
        chunks = re.split(r"\{(\w+)\}", op.mcp_resource)
        pattern = r"([A-Za-z0-9._~-]+)".join(re.escape(part) for part in chunks[::2])
        if match := re.fullmatch(pattern, uri):
            return op, dict(zip(chunks[1::2], match.groups(), strict=True))
    raise _InvalidParams


def _read(ctx, op, arguments):
    from focus.web.routes import invoke_read

    # A tool call carries actual JSON scalars. Do not silently accept a string
    # in place of the integer or boolean promised by the published tool schema.
    try:
        arguments = validate(input_schema(op), arguments)
    except ValueError:
        raise _InvalidParams from None
    envelope = invoke_read(ctx, op, arguments)
    if op.name == "get_context":
        # The browser's write token never enters model context or tool text.
        envelope = {**envelope, "data": {**envelope["data"], "csrf_token": None}}
    return envelope


def _result(method, params, ctx, registry):
    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {
                "name": "focus-scheduling",
                "title": "FOCUS Manufacturing Scheduling",
                "version": __version__,
            },
            "instructions": (
                "Read-only access to canonical FOCUS projections. Null means unknown, never zero. "
                "Scheduling, signing, promotion and grading are not available through MCP."
            ),
        }
    if method == "ping":
        return {}
    if method in _LISTS:
        key = _LISTS[method]
        return {key: catalog(registry)[key]}
    if method == "tools/call":
        if params.keys() - {"name", "arguments", "_meta"} or not isinstance(params.get("name"), str):
            raise _InvalidParams
        try:
            op = registry[params["name"]]
        except KeyError:
            raise _InvalidParams from None
        if not eligible(op):
            raise _InvalidParams
        body = _read(ctx, op, params.get("arguments", {}))
        return {
            "structuredContent": body,
            "content": [{"type": "text", "text": canonical_bytes(body).decode("utf-8")}],
        }
    if method == "resources/read":
        if params.keys() - {"uri", "_meta"}:
            raise _InvalidParams
        uri = params.get("uri")
        op, arguments = _resource(registry, uri)
        body = _read(ctx, op, arguments)
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "application/json",
                    "text": canonical_bytes(body).decode("utf-8"),
                }
            ]
        }
    return None


def dispatch(payload, ctx, registry) -> dict | None:
    """Process one decoded message, ignoring valid notifications."""
    if (
        not isinstance(payload, dict)
        or payload.get("jsonrpc") != "2.0"
        or not isinstance(payload.get("method"), str)
        or payload.keys() - {"jsonrpc", "id", "method", "params"}
    ):
        return rpc_error(-32600)
    if "id" not in payload:
        return None
    request_id = payload["id"]
    if type(request_id) not in (int, str):
        return rpc_error(-32600)
    params = payload.get("params", {})
    if not isinstance(params, dict):
        return rpc_error(-32602, request_id)
    try:
        result = _result(payload["method"], params, ctx, registry)
    except _InvalidParams:
        return rpc_error(-32602, request_id)
    except ApiError as err:
        response = rpc_error(-32603 if err.http_status >= 500 else -32602, request_id)
        response["error"]["data"] = error_body(err, ctx.request_id)
        return response
    except Exception:  # noqa: BLE001 — protocol boundary requires a sanitized -32603.
        # Never return exception detail, raw payloads or connection data.
        return rpc_error(-32603, request_id)
    if result is None:
        return rpc_error(-32601, request_id)
    return {"jsonrpc": "2.0", "id": request_id, "result": result}
