"""One operation registry for Flask, OpenAPI and the read-only MCP catalog."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from .envelope import ApiError


@dataclass(frozen=True, slots=True)
class Operation:
    name: str
    method: Literal["GET", "POST"]
    path: str
    grants: frozenset[str] | None
    read_only: bool
    path_schema: dict
    query_schema: dict
    body_schema: dict | None
    data_schema: dict
    read_models: tuple[str, ...]
    tags: tuple[str, ...]
    mcp_tool: bool
    mcp_resource: str | None
    success_status: int
    handler: str


# The worker mapping is deliberately separate from HTTP metadata (P26-13).
# Registration of the remaining commands belongs to stage 26. Cancellation
# updates the existing request and never creates a worker run.
WORKER_KINDS = MappingProxyType(
    {
        "create_schedule_run": ("schedule", "app"),
        "create_scenario": ("scenario", "app"),
        "create_amendment": ("amendment", "evaluator"),
        "create_disruption_claim": ("disruption_claim", "evaluator"),
        "create_excusal_decision": ("excusal_decision", "evaluator"),
        "create_ie_review": ("ie_review", "app"),  # R11a-01
        "create_reported_observation": ("reported_observation", "evaluator"),
        "create_explanation": ("explanation", "app"),
        "create_dispatch_check": ("dispatch_check", "app"),
        "test_enqueue": ("test", "app"),  # P03-25, only in an injected test registry
    }
)

_SERVER_FIELDS = {"grants", "scope", "scope_key", "subject", "role", "_server"}
_VARIABLE = re.compile(r"\{([a-z][a-z0-9_]*)\}")


def object_schema(properties: dict | None = None, required: Iterable[str] = ()) -> dict:
    """Build a closed JSON Schema object, rejecting any undeclared properties."""
    return {
        "type": "object",
        "properties": dict(properties or {}),
        "required": list(required),
        "additionalProperties": False,
    }


def _check_inputs(schema: dict, *, body: bool = False) -> None:
    """Fail at registration if an input uses an unsupported validation keyword."""
    if not isinstance(schema, dict) or schema.get("type") != "object":
        raise ValueError("Expected an object schema")
    if schema.keys() - {"type", "properties", "additionalProperties", "required", "description"}:
        raise ValueError("Unsupported object schema keyword")
    if schema.get("additionalProperties", body) is not False:
        raise ValueError("Unexpected properties must be forbidden")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict) or not set(schema.get("required", ())) <= properties.keys():
        raise ValueError("Required fields must be declared")
    if properties.keys() & _SERVER_FIELDS:
        raise ValueError("Server-owned fields cannot be submitted")
    for spec in properties.values():
        kind = spec.get("type")
        allowed = {"type", "enum", "description"}
        if kind == "string":
            allowed |= {"minLength", "maxLength", "pattern"}
            if "pattern" in spec:
                re.compile(spec["pattern"])
        elif kind == "integer":
            allowed |= {"minimum", "maximum"}
        elif kind != "boolean":
            raise ValueError("Expected a scalar parameter schema")
        if spec.keys() - allowed:
            raise ValueError("Unsupported scalar schema keyword")


class Registry:
    """Reject ambiguous routes and inconsistent permissions before serving."""

    def __init__(self, iterable: Iterable[Operation] = ()):
        self._operations: dict[str, Operation] = {}
        self._routes: set[tuple[str, str]] = set()
        for operation in iterable:
            self.register(operation)

    def __iter__(self) -> Iterator[Operation]:
        return iter(self._operations.values())

    def __len__(self) -> int:
        return len(self._operations)

    def __getitem__(self, name: str) -> Operation:
        return self._operations[name]

    def register(self, op: Operation) -> None:
        route = (op.method, _VARIABLE.sub("{}", op.path))
        if not op.name or op.name in self._operations or route in self._routes:
            raise ValueError("Operation names and method/path pairs must be unique")
        if op.method not in ("GET", "POST") or op.read_only is not (op.method == "GET"):
            raise ValueError("GET must be read-only and POST must be a command")
        if op.grants is None and op.name != "get_context":
            raise ValueError("Only context may be public")
        if not op.read_models or not all(op.read_models):
            raise ValueError("Read models are required")
        if not op.path.startswith("/") or re.search(r"[{}<>?#]", _VARIABLE.sub("", op.path)):
            raise ValueError("Invalid operation path")
        variables = _VARIABLE.findall(op.path)
        _check_inputs(op.path_schema)
        _check_inputs(op.query_schema)
        if (
            len(variables) != len(set(variables))
            or set(variables) != op.path_schema.get("properties", {}).keys()
            or set(variables) != set(op.path_schema.get("required", ()))
            or set(variables).intersection(op.query_schema.get("properties", {}))
        ):
            raise ValueError("Path and parameter declarations disagree")

        if op.read_only:
            if op.body_schema is not None or op.success_status != 200:
                raise ValueError("Reads return 200 and accept no request body")
            if op.mcp_tool is not (not op.path.startswith("/gridiron/")):
                raise ValueError("Only FOCUS reads are MCP tools")
        else:
            if op.mcp_tool or op.mcp_resource is not None:
                raise ValueError("Commands cannot be exposed over MCP")
            _check_inputs(op.body_schema, body=True)
            if op.name == "cancel_run":
                if op.success_status != 200 or "idempotency_key" in op.body_schema.get(
                    "properties", {}
                ):
                    raise ValueError("Cancellation updates an existing run")
            elif op.success_status != 202 or "idempotency_key" not in op.body_schema.get(
                "required", ()
            ):
                raise ValueError("Enqueue commands require idempotency and return 202")

        self._operations[op.name] = op
        self._routes.add(route)


def _scalar(value: object, schema: dict, *, parameter: bool) -> object:
    """Only path/query strings are eligible for typed conversion."""
    kind = schema["type"]
    if parameter and isinstance(value, str):
        if kind == "integer" and re.fullmatch(r"-?(?:0|[1-9][0-9]*)", value):
            value = int(value)
        elif kind == "boolean" and value in ("true", "false"):
            value = value == "true"

    if type(value) is not {"string": str, "integer": int, "boolean": bool}[kind]:
        raise ValueError
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError
    if kind == "string":
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", len(value)):
            raise ValueError
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise ValueError
    if kind == "integer" and not schema.get("minimum", value) <= value <= schema.get("maximum", value):
        raise ValueError
    return value


def _validate(schema: dict, values: Mapping, *, parameter: bool) -> dict:
    fields = schema.get("properties", {})
    if (
        not isinstance(values, Mapping)
        or not set(schema.get("required", ())) <= values.keys() <= fields.keys()
    ):
        raise ValueError
    return {key: _scalar(value, fields[key], parameter=parameter) for key, value in values.items()}


def validate_parameters(op: Operation, path: Mapping, query: Mapping) -> dict:
    if hasattr(query, "getlist") and any(len(query.getlist(name)) > 1 for name in query):
        raise ApiError("REPEATED_PARAMETER", "Query parameters cannot repeat.", 400)
    try:
        return _validate(op.path_schema, path, parameter=True) | _validate(
            op.query_schema, query, parameter=True
        )
    except ValueError:
        raise ApiError("INVALID_PARAMETER", "Invalid path or query parameter.", 400) from None


def validate_body(op: Operation, body: object) -> dict:
    try:
        if op.body_schema is None or type(body) is not dict:
            raise ValueError
        if body.keys() & (
            op.path_schema.get("properties", {}).keys() | op.query_schema.get("properties", {}).keys()
        ):
            raise ValueError
        result = _validate(op.body_schema, body, parameter=False)
        if "idempotency_key" in result:
            _scalar(result["idempotency_key"], IDEMPOTENCY_KEY, parameter=False)
        return result
    except ValueError:
        raise ApiError(
            "INVALID_BODY", "Request body does not match the operation schema.", 422
        ) from None


IDEMPOTENCY_KEY = {"type": "string", "pattern": "^[A-Za-z0-9._:-]{8,128}$"}
_RUN_ID = {"type": "string", "pattern": "^WRK-[a-f0-9]{64}$"}
_RUN_FIELDS = {
    "run_id": _RUN_ID,
    "kind": {"type": "string"},
    "status": {"type": "string"},
    "created_at": {"type": "string", "format": "date-time"},
    "updated_at": {"type": "string", "format": "date-time"},
    "attempts": {"type": "integer", "minimum": 0},
    "budget_seconds": {"type": ["integer", "null"]},
    "result_receipt": {"type": ["object", "null"]},
    "error": {"type": ["string", "null"]},
    "replayed": {"type": "boolean"},
}
RUN_VIEW = object_schema(_RUN_FIELDS, _RUN_FIELDS)
_CANCEL_FIELDS = {**_RUN_FIELDS, "cancel_requested": {"type": "boolean"}}
_CONTEXT = object_schema(
    {
        "choices": {"type": "object"},
        "identity": {"type": "object"},
        "scope": {"type": "object"},
        "csrf_token": {"type": ["string", "null"]},
        "mode": {"type": "string", "enum": ["fixture", "live"]},
        "platform": {"type": "string"},
        "scope_key": {"type": "string"},
        "source": {"type": ["object", "null"]},
        "plans": {"type": "object"},
        "policy": {"type": ["object", "null"]},
        "shift": {"type": ["object", "null"]},
        "evidence": {"type": ["object", "null"]},
        "capabilities": {"type": "object"},
        "views": {"type": "array"},
        "demo_personas": {"type": "array"},
    },
    ("identity", "mode", "platform", "csrf_token"),
)


def _record(shape):
    return object_schema(shape, shape)


def _list_of(shape):
    return {"type": "array", "items": _record(shape)}


_TEXT = {"type": "string"}
_INTEGER = {"type": "integer"}
_MAYBE_TEXT = {"type": ["string", "null"]}
_MAYBE_BOOL = {"type": ["boolean", "null"]}
_COUNTS = {"type": "object", "additionalProperties": _INTEGER}
_PIPELINE_DATA = _record(
    {
        "steps": _list_of(
            {
                "step": _TEXT,
                "role": _TEXT,
                "status": _TEXT,
                "attempts": _INTEGER,
                "duration_ms": {"type": ["integer", "null"]},
                "error_code": _MAYBE_TEXT,
            }
        ),
        "window": _record(
            {
                "budget_minutes": _INTEGER,
                "data_cut_utc": _TEXT,
                "plan_and_dashboard_ready_utc": _MAYBE_TEXT,
                "minutes": _MAYBE_TEXT,
                "within_budget": _MAYBE_BOOL,
                "late": _MAYBE_BOOL,
                "step_seconds": {
                    "type": "object",
                    "additionalProperties": {"type": ["string", "integer", "null"]},
                },
            }
        ),
        "status_report_summary": _record(
            {
                "state": _TEXT,
                "version": _INTEGER,
                "readiness_gaps": _COUNTS,
                "projection_status": _record({"EXECUTABLE": _MAYBE_TEXT, "FORECAST": _MAYBE_TEXT}),
                "engineering": _record(
                    {
                        "target_seconds": _INTEGER,
                        "elapsed_seconds": {"type": ["string", "integer", "null"]},
                        "within_target": _MAYBE_BOOL,
                        "display_by_shift_start": _MAYBE_BOOL,
                        "reason": _MAYBE_TEXT,
                    }
                ),
                "cost_steering": _record({"EXECUTABLE": _MAYBE_TEXT, "FORECAST": _MAYBE_TEXT}),
            }
        ),
    }
)
_SOURCE_DATA = _record(
    {
        "datasets": _list_of(
            {
                "name": _TEXT,
                "source_object": _TEXT,
                "mandatory": {"type": "boolean"},
                "receipt_status": _TEXT,
                "rows": _INTEGER,
                "freshness_hours": _MAYBE_TEXT,
                "source_timezone": _MAYBE_TEXT,
            }
        ),
        "gap_counts": _COUNTS,
    }
)


REGISTRY = Registry(
    (
        Operation(
            name="get_context",
            method="GET",
            path="/context",
            grants=None,
            read_only=True,
            path_schema=object_schema(),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=_CONTEXT,
            read_models=(
                "SourceHead",
                "SourceRun",
                "SourceDataset",
                "PlanHead",
                "PublishedPlan",
                "PlanProjectionManifest",
                "Policy",
                "ObservationHead",
                "ObservationFeedReceipt",
            ),
            tags=("Context",),
            mcp_tool=True,
            mcp_resource="focus://context",
            success_status=200,
            handler="focus.web.api.get_context",
        ),
        Operation(
            name="get_run",
            method="GET",
            path="/runs/{run_id}",
            grants=frozenset(),
            read_only=True,
            path_schema=object_schema({"run_id": _RUN_ID}, ("run_id",)),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=RUN_VIEW,
            read_models=("WorkerRun",),
            tags=("Runs",),
            mcp_tool=True,
            mcp_resource="focus://runs/{run_id}",
            success_status=200,
            handler="focus.web.api.get_run",
        ),
        Operation(
            name="get_pipeline_run",
            method="GET",
            path="/pipeline-runs/{pipeline_id}",
            grants=frozenset({"manager", "source_worker", "signer", "IE"}),
            read_only=True,
            path_schema=_record({"pipeline_id": {"type": "string", "pattern": "^PIP-[0-9a-f]{64}$"}}),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=_PIPELINE_DATA,
            read_models=("PipelineRun", "PipelineStep"),
            tags=("Runs",),
            mcp_tool=True,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.get_pipeline_run",
        ),
        Operation(
            name="get_source_run",
            method="GET",
            path="/source-runs/{source_run_id}",
            grants=frozenset({"manager", "source_worker", "IE", "supply_chain", "QA"}),
            read_only=True,
            path_schema=_record({"source_run_id": {"type": "string", "pattern": "^RUN-[0-9a-f]{64}$"}}),
            query_schema=object_schema(),
            body_schema=None,
            data_schema=_SOURCE_DATA,
            read_models=("SourceRun", "SourceDataset", "ReadinessGap"),
            tags=("Runs",),
            mcp_tool=True,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.get_source_run",
        ),
        Operation(
            name="cancel_run",
            method="POST",
            path="/runs/{run_id}/cancel",
            grants=frozenset(),
            read_only=False,
            path_schema=object_schema({"run_id": _RUN_ID}, ("run_id",)),
            query_schema=object_schema(),
            body_schema=object_schema({"reason": {"type": "string", "maxLength": 200}}),
            data_schema=object_schema(_CANCEL_FIELDS, _CANCEL_FIELDS),
            read_models=("WorkerRun",),
            tags=("Runs",),
            mcp_tool=False,
            mcp_resource=None,
            success_status=200,
            handler="focus.web.api.cancel_run",
        ),
    )
)
