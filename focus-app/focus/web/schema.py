"""Strict, closed JSON Schema subset for FOCUS request data.

Only path/query parameters can convert strings to declared integers or booleans.
Command bodies must already have the correct JSON types. Unrecognized schema
features fail registration instead of silently weakening request validation.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date, datetime

_SERVER_FIELDS = frozenset({"grants", "scope", "scope_key", "subject", "role", "_server"})
_SCALARS = {"string": str, "integer": int, "boolean": bool}
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_INSTANT = re.compile(
    _DATE.pattern + r"T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def object_schema(properties: dict | None = None, required: Iterable[str] = ()) -> dict:
    return {
        "type": "object",
        "properties": dict(properties or {}),
        "required": list(required),
        "additionalProperties": False,
    }


def _check_input(spec: dict, *, body: bool, root: bool, allow_scope: bool) -> None:
    if not isinstance(spec, dict):
        raise ValueError("Expected a schema")  # noqa: TRY004 — invalid operation metadata
    kind = spec.get("type")
    if root and kind != "object":
        raise ValueError("Expected an object schema")
    allowed = {"type", "description"}
    if kind == "object" and (root or body):
        allowed |= {"properties", "required", "additionalProperties"}
        if spec.get("additionalProperties", body) is not False:
            raise ValueError("Unexpected properties must be forbidden")
        props = spec.get("properties", {})
        if not isinstance(props, dict) or not set(spec.get("required", ())) <= props.keys():
            raise ValueError("Required fields must be declared")
        forbidden = _SERVER_FIELDS - {"scope"} if allow_scope and root and not body else _SERVER_FIELDS
        if props.keys() & forbidden:
            raise ValueError("Server-owned fields cannot be submitted")
        for child in props.values():
            _check_input(child, body=body, root=False, allow_scope=False)
    elif kind == "array" and body:
        allowed |= {"items", "minItems", "maxItems", "uniqueItems"}
        _check_input(spec.get("items"), body=True, root=False, allow_scope=False)
        if spec.get("uniqueItems") and spec["items"].get("type") not in _SCALARS:
            raise ValueError("Unique items must be scalar")
    elif body and set(spec) == {"oneOf"}:
        if type(spec["oneOf"]) is not list or not spec["oneOf"]:
            raise ValueError("Expected alternatives")
        for choice in spec["oneOf"]:
            _check_input(choice, body=True, root=False, allow_scope=False)
        return
    elif kind in _SCALARS:
        allowed.add("enum")
        if kind == "string":
            allowed |= {"minLength", "maxLength", "pattern", "format"}
            if "pattern" in spec:
                re.compile(spec["pattern"])
            if "format" in spec and spec["format"] not in ("date", "date-time"):
                raise ValueError("Unsupported input format")
        elif kind == "integer":
            allowed |= {"minimum", "maximum"}
    else:
        raise ValueError("Unsupported input type")
    if spec.keys() - allowed:
        raise ValueError("Unsupported input schema keyword")


def check_inputs(schema: dict, *, body: bool = False, allow_scope: bool = False) -> None:
    _check_input(schema, body=body, root=True, allow_scope=allow_scope)


def _scalar(spec, value, parameter):
    kind = spec["type"]
    if parameter and type(value) is str:
        if kind == "integer" and re.fullmatch(r"-?(?:0|[1-9][0-9]*)", value):
            value = int(value)
        elif kind == "boolean" and value in ("true", "false"):
            value = value == "true"
    if type(value) is not _SCALARS[kind] or ("enum" in spec and value not in spec["enum"]):
        raise ValueError
    if kind == "integer" and not spec.get("minimum", value) <= value <= spec.get("maximum", value):
        raise ValueError
    if kind == "string":
        if "\0" in value or not spec.get("minLength", 0) <= len(value) <= spec.get(
            "maxLength", len(value)
        ):
            raise ValueError
        if "pattern" in spec and not re.fullmatch(spec["pattern"], value):
            raise ValueError
        if spec.get("format") == "date":
            if not _DATE.fullmatch(value):
                raise ValueError
            date.fromisoformat(value)
        if spec.get("format") == "date-time":
            if not _INSTANT.fullmatch(value):
                raise ValueError
            datetime.fromisoformat(value)
    return value


def validate(spec: dict, value, *, parameter: bool = False):
    """Return validated values, or ValueError without any part of the input."""
    if "oneOf" in spec:
        matches = []
        for choice in spec["oneOf"]:
            try:
                matches.append(validate(choice, value))
            except ValueError:
                pass
        if len(matches) != 1:
            raise ValueError
        return matches[0]
    if spec["type"] == "object":
        fields = spec.get("properties", {})
        if (
            not isinstance(value, Mapping)
            or not set(spec.get("required", ())) <= value.keys() <= fields.keys()
        ):
            raise ValueError
        return {k: validate(fields[k], v, parameter=parameter) for k, v in value.items()}
    if spec["type"] == "array":
        if type(value) is not list or not spec.get("minItems", 0) <= len(value) <= spec.get(
            "maxItems", len(value)
        ):
            raise ValueError
        items = [validate(spec["items"], item) for item in value]
        if spec.get("uniqueItems") and len(set(items)) != len(items):
            raise ValueError
        return items
    return _scalar(spec, value, parameter)
