"""Generate read-only MCP descriptors from the web operation registry."""

from copy import deepcopy


def eligible(op) -> bool:
    return (
        op.method == "GET"
        and op.read_only
        and op.mcp_tool
        and not op.path.startswith(("/gridiron/", "/api/v1/gridiron/"))
    )


def input_schema(op) -> dict:
    properties = {}
    required = []
    for schema in (op.path_schema, op.query_schema):
        properties.update(schema.get("properties", {}))
        required.extend(schema.get("required", ()))
    return {
        "type": "object",
        "properties": deepcopy(properties),
        "required": required,
        "additionalProperties": False,
    }


def catalog(registry) -> dict:
    result = {"tools": [], "resources": [], "resourceTemplates": []}
    for op in registry:
        if not eligible(op):
            continue
        result["tools"].append(
            {
                "name": op.name,
                "description": f"Read {op.path} within your FOCUS access scope.",
                "inputSchema": input_schema(op),
                "annotations": {
                    "readOnlyHint": True,
                    "idempotentHint": True,
                    "destructiveHint": False,
                    "openWorldHint": False,
                },
            }
        )
        if op.mcp_resource:
            item = {"name": op.name, "mimeType": "application/json"}
            if "{" in op.mcp_resource:
                result["resourceTemplates"].append({**item, "uriTemplate": op.mcp_resource})
            else:
                result["resources"].append({**item, "uri": op.mcp_resource})
    return result
