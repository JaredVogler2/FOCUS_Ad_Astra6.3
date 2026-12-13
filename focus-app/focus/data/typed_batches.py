"""Build strict readers for the stager's fixed batch schemas, once per snapshot.

Only the application supplies the schemas. Reuse the regular wire decoder
for unsupported types and mismatches, including its error codes. Record
constructors still check identities, invariants and nested record types.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import is_dataclass
from datetime import datetime
from types import MappingProxyType, UnionType
from typing import Literal, NewType, TypeAliasType, Union, get_args, get_origin

from focus.codec import _convert, _hints


def batch_readers(schemas):
    """Return one reader per path with a private bounded cache of verified UTC instants."""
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

    return {path: _reader(schema, instant) for path, schema in schemas.items()}


def _reader(schema, instant):
    def reference(value):
        return _convert(value, schema, True)

    if schema is str or schema is int or schema is bool:
        return lambda value: value if type(value) is schema else reference(value)
    if schema is datetime:
        return instant
    if isinstance(schema, NewType):
        return _reader(schema.__supertype__, instant)
    if isinstance(schema, TypeAliasType):
        return _reader(schema.__value__, instant)
    origin, args = get_origin(schema), get_args(schema)
    if origin is Literal and all(type(x) is str for x in args):
        return lambda value: value if type(value) is str and value in args else reference(value)
    if origin in (UnionType, Union):
        if len(args) == 2 and type(None) in args:
            child = _reader(next(arg for arg in args if arg is not type(None)), instant)
            return lambda value: None if value is None else child(value)
        if len(args) == 2 and all(is_dataclass(arg) for arg in args):
            # A duration estimate is usually known. Let the standard union
            # reader handle unavailable estimates and diagnostic precedence.
            first = _reader(args[0], instant)

            def union(value):
                try:
                    return first(value)
                except (TypeError, ValueError):
                    return reference(value)

            return union
    if origin is Mapping and len(args) == 2 and args[0] is str:
        child = _reader(args[1], instant)

        def mapping(value):
            if type(value) is not dict or any(type(k) is not str for k in value):
                return reference(value)
            return MappingProxyType({k: child(v) for k, v in value.items()})

        return mapping
    if origin is tuple and len(args) == 2:
        child = _reader(args[0], instant)
        if args[1] is Ellipsis:
            return lambda value: tuple(map(child, value)) if type(value) is list else reference(value)
        other = _reader(args[1], instant)

        def pair(value):
            if type(value) is not list or len(value) != 2:
                return reference(value)
            return child(value[0]), other(value[1])

        return pair
    if is_dataclass(schema):
        readers = {k: _reader(t, instant) for k, t in _hints(schema).items()}
        keys = readers.keys()

        def record(value):
            if type(value) is not dict or value.keys() != keys:
                return reference(value)
            return schema(**{k: readers[k](item) for k, item in value.items()})

        return record
    return reference
