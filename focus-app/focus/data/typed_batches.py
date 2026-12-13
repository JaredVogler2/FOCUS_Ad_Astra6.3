"""Build strict readers for the stager's fixed batch schemas, once per snapshot.

Only the application supplies the schemas. Reuse the regular wire decoder
for unsupported types and mismatches, including its error codes. Record
constructors still check identities, invariants and nested record types.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import is_dataclass
from datetime import datetime
from enum import Enum
from functools import partial
from types import MappingProxyType, UnionType
from typing import Literal, NewType, TypeAliasType, Union, get_args, get_origin

from focus.codec import _convert, _hints


def batch_readers(schemas, *, share_text=None, share_fields=None):
    """Build strict per-snapshot readers. Share only immutable, typed fields.

    No preliminary recursive walk is needed. Text pooling receives exact str
    values. Each structured field is checked in full before sharing the result.
    """
    timestamps = {}

    def instant(value):
        if type(value) is not str or len(value) > 32:
            return _convert(value, datetime, True)
        if value in timestamps:
            return timestamps[value]
        result = _convert(value, datetime, True)
        if len(timestamps) < 1024:
            timestamps[value] = result
        return result

    return {
        path: _reader(schema, instant, text=share_text, fields=share_fields)
        for path, schema in schemas.items()
    }


def _shared(convert, share):
    return lambda value: share(convert(value))


def _reader(schema, instant, *, text, fields):
    build = partial(_reader, instant=instant, text=text, fields=fields)

    def reference(value):
        return _convert(value, schema, True)

    if schema is str and text is not None:
        return lambda value: text(value) if type(value) is str else reference(value)
    if schema is str or schema is int or schema is bool:
        return lambda value: value if type(value) is schema else reference(value)
    if schema is datetime:
        return instant
    if isinstance(schema, NewType):
        return build(schema.__supertype__)
    if isinstance(schema, TypeAliasType):
        return build(schema.__value__)
    origin, args = get_origin(schema), get_args(schema)
    if origin is Literal and all(type(x) is str for x in args):
        # Reuse a finite set of checked labels independently of the text pool.
        choices = {v: v for v in args}
        return lambda value: (
            choices[value] if type(value) is str and value in choices else reference(value)
        )
    if (
        isinstance(schema, type)
        and issubclass(schema, Enum)
        and all(type(v.value) is str for v in schema)
    ):
        choices = {v.value: v for v in schema}
        return lambda value: (
            choices[value] if type(value) is str and value in choices else reference(value)
        )
    if origin in (UnionType, Union):
        if len(args) == 3 and set(args) == {str, int, type(None)}:
            # Source revisions are nullable text or integers. Never accept
            # a bool for an integer, even when its numeric value compares equal.
            return lambda value: (
                value if value is None or type(value) is str or type(value) is int else reference(value)
            )
        if len(args) == 2 and type(None) in args:
            child = build(next(arg for arg in args if arg is not type(None)))
            return lambda value: None if value is None else child(value)
        if len(args) == 2 and all(is_dataclass(arg) for arg in args):
            # A duration estimate is usually known. Let the standard union
            # reader handle unavailable estimates and diagnostic precedence.
            first = build(args[0])

            def union(value):
                try:
                    return first(value)
                except (TypeError, ValueError):
                    return reference(value)

            return union
    if origin is Mapping and len(args) == 2 and args[0] is str:
        child = build(args[1])

        def mapping(value):
            if type(value) is not dict or any(type(k) is not str for k in value):
                return reference(value)
            return MappingProxyType({k: child(v) for k, v in value.items()})

        return mapping
    if origin is tuple and len(args) == 2:
        child = build(args[0])
        if args[1] is Ellipsis:
            return lambda value: tuple(map(child, value)) if type(value) is list else reference(value)
        other = build(args[1])

        def pair(value):
            if type(value) is not list or len(value) != 2:
                return reference(value)
            return child(value[0]), other(value[1])

        return pair
    if is_dataclass(schema):
        readers = {}
        for key, hint in _hints(schema).items():
            # Do not retain high-cardinality labels or per-job source hashes.
            skip = key in {"source_hash", "availability_id", "soi", "native_id", "label"}
            convert = build(hint, text=None if skip else text)
            share = fields.get((schema, key)) if fields else None
            readers[key] = convert if share is None else _shared(convert, share)
        keys = readers.keys()

        def record(value):
            if type(value) is not dict or value.keys() != keys:
                return reference(value)
            return schema(**{k: readers[k](item) for k, item in value.items()})

        return record
    return reference
