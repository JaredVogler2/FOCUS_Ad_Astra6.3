"""Exact JSON shared by configuration, policy provenance and domain records."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, fields, is_dataclass
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum
from fractions import Fraction
from functools import cache
from hashlib import sha256
from threading import local
from types import MappingProxyType, UnionType
from typing import (
    Any,
    Literal,
    NewType,
    NoReturn,
    TypeAliasType,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)


class CodecError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class NaiveDatetimeError(CodecError):
    def __init__(self):
        super().__init__("NAIVE_DATETIME")


class DuplicateKeyError(CodecError):
    def __init__(self):
        super().__init__("DUPLICATE_JSON_KEY")


class FloatNotAllowed(CodecError):
    def __init__(self):
        super().__init__("FLOAT_NOT_ALLOWED")


class NonfiniteNumber(CodecError):
    def __init__(self):
        super().__init__("NONFINITE_NUMBER")


class UnknownField(CodecError):
    def __init__(self):
        super().__init__("UNKNOWN_FIELD")


class UnsupportedSchema(CodecError):
    def __init__(self):
        super().__init__("SCHEMA_VERSION_UNSUPPORTED")


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateKeyError()
        result[key] = value
    return result


def _reject_float(token: str) -> NoReturn:
    raise FloatNotAllowed()


def _reject_constant(token: str) -> NoReturn:
    raise NonfiniteNumber()


def _check_strings(value: Any) -> None:
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _check_strings(item)


_decoders = local()


def strict_loads(data: str | bytes) -> Any:
    """Parse one UTF-8 value without lossy number or duplicate-key coercion."""
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        elif isinstance(data, str):
            data.encode("utf-8")
        else:
            raise CodecError("INVALID_JSON")
        decoder = getattr(_decoders, "decoder", None)
        if decoder is None:
            decoder = _decoders.decoder = json.JSONDecoder(
                object_pairs_hook=_unique, parse_float=_reject_float, parse_constant=_reject_constant
            )
        value = decoder.decode(data)
        # A valid UTF-8 input can introduce lone surrogates only via JSON escapes.
        # Nested documents also need the original recursive depth check.
        # CPython's C decoder can accept deeper inputs than the typed readers.
        if "\\u" in data or data.find("[", 1) >= 0 or data.find("{", 1) >= 0:
            _check_strings(value)
        return value
    except CodecError:
        raise
    except (ValueError, RecursionError):
        raise CodecError("INVALID_JSON") from None


def _utc_text(value: datetime) -> str:
    # Exact UTC datetimes already have the required offset and precision.
    return value.isoformat().replace("+00:00", "Z")


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        raise FloatNotAllowed() if math.isfinite(value) else NonfiniteNumber()
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise NonfiniteNumber()
        return str(value)
    if isinstance(value, Fraction):
        return {"num": value.numerator, "den": value.denominator}
    if isinstance(value, datetime):
        if value.utcoffset() is None:
            raise NaiveDatetimeError()
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise CodecError("NON_STRING_KEY")
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, frozenset):
        return [_plain(item) for item in sorted(value, key=canonical_bytes)]
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value) if f.init}
    raise CodecError("UNSUPPORTED_TYPE")


_ENCODER = json.JSONEncoder(ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _primitive_tuple(parts: tuple, nested: bool = False) -> bool:
    """Only plain identity tuples, including a phase's nested job identity."""
    for part in parts:
        if part is None or type(part) is str or type(part) is int or type(part) is bool:
            continue
        if nested or type(part) is not tuple or not _primitive_tuple(part, nested=True):
            return False
    return True


def encode_plain(value: Any) -> bytes:
    """Encode an already validated plain JSON tree. For internal use after normalization only."""
    try:
        return _ENCODER.encode(value).encode("utf-8")
    except UnicodeError:
        raise CodecError("INVALID_UNICODE") from None
    except RecursionError:
        raise CodecError("INVALID_JSON") from None


def canonical_bytes(obj: Any) -> bytes:
    try:
        plain = obj if type(obj) is tuple and _primitive_tuple(obj) else _plain(obj)
        return _ENCODER.encode(plain).encode("utf-8")
    except UnicodeError:
        raise CodecError("INVALID_UNICODE") from None
    except RecursionError:
        raise CodecError("INVALID_JSON") from None


class _SplitBatch(Exception):
    """A nested container needs its own streaming pass."""


_TIME_LIMIT = 4096


class _Rows:
    """Internal, one-shot array projection. Arbitrary iterators remain invalid JSON."""

    __slots__ = ("items",)

    def __init__(self, items: Iterable[Any]):
        self.items = items


def canonical_chunks(obj: Any, batch: int = 256, *, _encode_group=encode_plain) -> Iterator[bytes]:
    """Yield the same UTF-8 bytes as canonical_bytes in bounded groups of records.

    A group has at most ``batch`` rows and a second limit on nested fields.
    Temporary storage scales with the group, the largest scalar and the keys
    needed to order unsorted mappings or frozen sets. Consume to exhaustion
    before accepting the result. An invalid later row can still raise CodecError.
    """
    if type(batch) is not int or batch < 1:
        raise ValueError("INVALID_CANONICAL_BATCH")

    # Weight strings as well as field counts so a repeated long description
    # cannot silently turn one group into a document-sized allocation.
    limit = 128 * batch
    remaining = limit
    schemas = {}
    times = {}

    def names(v):
        return tuple(f.name for f in fields(v) if f.init)

    def prepare(v):
        """Normalize only small subtrees. Charge children before copying their values."""
        nonlocal remaining
        if v is None:
            return None
        cls = type(v)
        # Evidence lists, role demands and minute windows occur on nearly
        # every row. An exact built-in tuple needs no mapping, date or
        # schema lookup. Subclasses still take the full dispatch below.
        if cls is tuple:
            size = len(v)
            if size > batch or size > remaining:
                raise _SplitBatch
            remaining -= size
            if not size or (size == 2 and type(v[0]) is int and type(v[1]) is int):
                return v
            # Reuse immutable pairs only if every individual pair would
            # fit this group. Otherwise recurse with the usual split rules.
            if type(v[0]) is tuple and batch >= 2 and remaining >= size * 2:
                for pair in v:
                    if (
                        type(pair) is not tuple
                        or len(pair) != 2
                        or type(pair[0]) is not int
                        or type(pair[1]) is not int
                    ):
                        break
                else:
                    remaining -= size * 2
                    return v
            if size == 1:
                return (prepare(v[0]),)
            return [prepare(item) for item in v]
        if isinstance(v, str):
            if len(v) > 64:
                remaining -= len(v) // 64
                if remaining < 0:
                    raise _SplitBatch
            return v
        if isinstance(v, int):
            return v

        # Only cache layouts after the full dispatch. A dataclass may also be
        # a scalar, a sequence or a mapping. Never cache a row's values.
        schema = schemas.get(cls) if type(cls) is type else None
        if schema is None:
            # Crews and duties often share the same UTC minute. Only exact
            # immutable values qualify. Two local times in a DST fold can
            # compare equal and still encode as different UTC instants.
            if cls is date or (cls is datetime and v.tzinfo is UTC):
                stamp = times.get(v)
                if stamp is None:
                    stamp = v.isoformat() if cls is date else _utc_text(v)
                    if len(times) >= _TIME_LIMIT:
                        times.clear()
                    times[v] = stamp
                return stamp
            if isinstance(v, (float, Decimal, Fraction, date)):
                return _plain(v)
            if isinstance(v, (tuple, list)):
                size = len(v)
                if size > batch or size > remaining:
                    raise _SplitBatch
                remaining -= size
                return [prepare(item) for item in v]
            if cls is dict or cls is MappingProxyType or isinstance(v, Mapping):
                size = len(v)
                if size > batch or size > remaining:
                    raise _SplitBatch
                remaining -= size
                for key in v:
                    if not isinstance(key, str):
                        raise CodecError("NON_STRING_KEY")
                return {
                    k if type(k) is str and len(k) <= 64 else prepare(k): prepare(item)
                    for k, item in v.items()
                }
            if not is_dataclass(v) or isinstance(v, type):
                if isinstance(v, frozenset):
                    if len(v) > batch or len(v) > remaining:
                        raise _SplitBatch
                    return prepare(sorted(v, key=canonical_bytes))
                if isinstance(v, _Rows):
                    raise _SplitBatch
                return _plain(v)
            schema = names(v)
            if type(cls) is type:
                if len(schemas) >= 128:
                    schemas.clear()
                schemas[cls] = schema

        if len(schema) > remaining:
            raise _SplitBatch
        remaining -= len(schema)
        # Inline the common scalars to avoid a recursive call for every field.
        row = {}
        for k in schema:
            item = getattr(v, k)
            if item is not None:
                kind = type(item)
                if kind is str:
                    if len(item) > 64:
                        remaining -= len(item) // 64
                        if remaining < 0:
                            raise _SplitBatch
                elif kind is not int and kind is not bool:
                    item = prepare(item)
            row[k] = item
        return row

    def stream(v):
        nonlocal remaining
        if isinstance(v, frozenset):
            v = sorted(v, key=canonical_bytes)
        elif is_dataclass(v) and not isinstance(v, type) and not isinstance(v, Mapping):
            v = {k: getattr(v, k) for k in names(v)}
        mapping = isinstance(v, Mapping)
        if mapping:
            if not all(isinstance(k, str) for k in v):
                raise CodecError("NON_STRING_KEY")
            items = ((key, v[key]) for key in sorted(v))
        elif isinstance(v, (tuple, list)):
            items = enumerate(v)
        elif isinstance(v, _Rows):
            items = enumerate(v.items)
        else:
            yield canonical_bytes(v)
            return
        yield b"{" if mapping else b"["
        first = True
        group = {} if mapping else []
        remaining = limit
        for key, item in items:
            try:
                if mapping and len(key) > 64:
                    prepare(key)
                value = prepare(item)
            except _SplitBatch:
                split = True
            else:
                split = False
                if mapping:
                    group[key] = value
                else:
                    group.append(value)
                del value
            if len(group) == batch or split and group:
                if not first:
                    yield b","
                yield _encode_group(group)[1:-1]
                first = False
                group.clear()
                remaining = limit
            if split:
                if not first:
                    yield b","
                if mapping:
                    yield canonical_bytes(key) + b":"
                yield from stream(item)
                first = False
                remaining = limit
        if group:
            if not first:
                yield b","
            yield _encode_group(group)[1:-1]
        yield b"}" if mapping else b"]"

    try:
        yield from stream(obj)
    except UnicodeError:
        raise CodecError("INVALID_UNICODE") from None
    except RecursionError:
        raise CodecError("INVALID_JSON") from None
    finally:
        times.clear()  # Recursive local functions can outlive a completed stream.


_SHA256_HEX = re.compile("[0-9a-f]{64}")


def require_hashes(*values: str) -> None:
    for value in values:
        if type(value) is not str or not _SHA256_HEX.fullmatch(value):
            raise CodecError("INVALID_SHA256")


def content_sha256(obj: Any, *, stream: bool = False) -> str:
    """Hash the same payload with either encoding path, excluding only root integrity fields."""
    if isinstance(obj, Envelope):
        obj = obj.payload
    if isinstance(obj, Record):
        chunks = getattr(type(obj), "__hash_chunks__", None)
        exclude = getattr(obj, "__hash_exclude__", ("sha", "signature"))
        obj = {f.name: getattr(obj, f.name) for f in fields(obj) if f.init and f.name not in exclude}
        if chunks is not None:
            digest = sha256()
            for chunk in chunks(obj):
                digest.update(chunk)
            return digest.hexdigest()
    if not stream:
        return sha256(canonical_bytes(obj)).hexdigest()
    digest = sha256()
    for chunk in canonical_chunks(obj):
        digest.update(chunk)
    return digest.hexdigest()


def rows_sha256(*sections: Iterable[Any]) -> str:
    """Hash an ordered array of arrays without collecting their projected rows."""
    return content_sha256(tuple(_Rows(rows) for rows in sections), stream=True)


@cache
def _hints(schema: type) -> dict[str, Any]:
    hints = get_type_hints(schema)
    return {field.name: hints[field.name] for field in fields(schema) if field.init}


def _require(valid: bool, code: str = "TYPE_MISMATCH") -> None:
    if not valid:
        raise CodecError(code)


def _instant(value: Any, wire: bool) -> datetime:
    if wire:
        _require(type(value) is str)
        try:
            stamp = datetime.fromisoformat(value)
        except ValueError:
            raise CodecError("INVALID_DATETIME") from None
    else:
        stamp = value
    _require(type(stamp) is datetime)
    if stamp.utcoffset() is None:
        raise NaiveDatetimeError()
    utc = stamp.astimezone(UTC)
    if wire:
        _require(_plain(utc) == value, "INVALID_DATETIME")
    return utc


def _untyped(value: Any, wire: bool) -> Any:
    """Opaque JSON fields stay exact and immutable without inventing types."""
    if isinstance(value, Mapping):
        return _mapping(value, str, object, wire)
    if isinstance(value, tuple) or (wire and isinstance(value, list)):
        return tuple(_untyped(item, wire) for item in value)
    if isinstance(value, frozenset):
        return frozenset(_untyped(item, wire) for item in value)
    if isinstance(value, datetime):
        return _instant(value, False)
    if is_dataclass(value) and not isinstance(value, type):
        _require(value.__dataclass_params__.frozen, "MUTABLE_RECORD")
        return value
    _require(value is None or isinstance(value, (str, int, bool, date, Decimal, Fraction, float)))
    _plain(value)
    return value


def _mapping(value: Any, key: type, item: type, wire: bool):
    _require(isinstance(value, Mapping))
    _require(all(isinstance(k, str) for k in value), "NON_STRING_KEY")
    return MappingProxyType({_convert(k, key, wire): _convert(v, item, wire) for k, v in value.items()})


def _record(value: Any, schema: type, wire: bool):
    if not wire:
        _require(type(value) is schema and schema.__dataclass_params__.frozen)
        return value
    _require(type(value) is dict)
    hints = _hints(schema)
    if value.keys() - hints.keys():
        raise UnknownField()
    _require(value.keys() == hints.keys(), "MISSING_FIELD")
    return schema(**{k: _convert(v, hints[k], True) for k, v in value.items()})


def _convert(value: Any, schema: Any, wire: bool) -> Any:
    if isinstance(value, float):
        raise FloatNotAllowed() if math.isfinite(value) else NonfiniteNumber()
    if schema is Any or schema is object:
        return _untyped(value, wire)
    if isinstance(schema, NewType):
        return _convert(value, schema.__supertype__, wire)
    if isinstance(schema, TypeAliasType):
        return _convert(value, schema.__value__, wire)
    if schema in (int, bool, str, type(None)):
        _require(type(value) is schema)
        return value
    if schema is datetime:
        return _instant(value, wire)
    if schema is date:
        if wire:
            _require(type(value) is str)
            try:
                result = date.fromisoformat(value)
            except ValueError:
                raise CodecError("INVALID_DATE") from None
            _require(result.isoformat() == value, "INVALID_DATE")
            return result
        _require(type(value) is date)
        return value
    if schema is Decimal:
        if wire:
            _require(type(value) is str)
            try:
                parsed = Decimal(value)
            except InvalidOperation:
                raise CodecError("INVALID_DECIMAL") from None
            _require(_plain(parsed) == value, "INVALID_DECIMAL")
            return parsed
        _require(type(value) is Decimal)
        _plain(value)
        return value
    if schema is Fraction:
        if wire:
            _require(type(value) is dict)
            if value.keys() - {"num", "den"}:
                raise UnknownField()
            _require(value.keys() == {"num", "den"} and all(type(v) is int for v in value.values()))
            _require(value["den"] > 0, "INVALID_FRACTION")
            reduced = Fraction(value["num"], value["den"])
            _require(reduced.denominator == value["den"], "INVALID_FRACTION")
            return reduced
        _require(type(value) is Fraction)
        return value
    origin, args = get_origin(schema), get_args(schema)
    if origin is Literal:
        _require(any(type(value) is type(v) and value == v for v in args))
        return value
    if origin in (Union, UnionType):
        if type(None) in args:
            if value is None:
                return None
            args = tuple(t for t in args if t is not type(None))
        if len(args) == 1:
            return _convert(value, args[0], wire)
        problem = None
        for choice in args:
            try:
                return _convert(value, choice, wire)
            except (ValueError, TypeError) as exc:
                if getattr(exc, "code", None) != "TYPE_MISMATCH":
                    problem = exc
        if problem is not None:
            raise problem
        raise CodecError("TYPE_MISMATCH")
    if origin is Mapping or schema is Mapping:
        return _mapping(value, *(args or (str, object)), wire)
    if origin is tuple or schema is tuple:
        _require(type(value) is (list if wire else tuple))
        if schema is tuple or (len(args) == 2 and args[1] is Ellipsis):
            return tuple(_convert(v, args[0] if args else object, wire) for v in value)
        _require(len(value) == len(args))
        return tuple(_convert(v, t, wire) for v, t in zip(value, args, strict=True))
    if origin is frozenset or schema is frozenset:
        _require(type(value) is (list if wire else frozenset))
        frozen = frozenset(_convert(v, args[0] if args else object, wire) for v in value)
        _require(len(frozen) == len(value), "DUPLICATE_ITEM")
        return frozen
    if isinstance(schema, type) and issubclass(schema, Enum):
        if wire:
            _require(any(type(item.value) is type(value) and item.value == value for item in schema))
            return schema(value)
        _require(type(value) is schema)
        return value
    if is_dataclass(schema):
        return _record(value, schema, wire)
    raise UnsupportedSchema()


def _unchanged_type(hint):
    """Exact native types for which _convert(value, hint, False) is the identity."""
    if hint is str or hint is int or hint is bool or hint is date or hint is Fraction:
        return hint
    if (
        isinstance(hint, type)
        and is_dataclass(hint)
        and hint.__dataclass_params__.frozen
        and not issubclass(hint, float)
    ):
        return hint
    return None


def _tuple_item(hint):
    """Return the item annotation for variable-length tuples only."""
    if get_origin(hint) is tuple:
        args = get_args(hint)
        if len(args) == 2 and args[1] is Ellipsis:
            return args[0]
    return None


def _all_exact(items, exact):
    for item in items:
        if type(item) is not exact:
            return False
    return True


@cache
def _record_fields(schema: type) -> tuple:
    """Precompute exact, already-normalized field types on fixed record annotations."""
    checks = []
    for name, hint in _hints(schema).items():
        origin, args = get_origin(hint), get_args(hint)
        nullable = origin in (Union, UnionType) and type(None) in args
        base = hint
        if nullable and len(args) == 2:
            base = args[0] if args[1] is type(None) else args[1]
        if isinstance(base, NewType):
            base = base.__supertype__
        literals = ()
        if get_origin(base) is Literal and all(type(v) is str for v in get_args(base)):
            literals = get_args(base)
        item = _tuple_item(base)
        checks.append(
            (
                name,
                hint,
                nullable,
                _unchanged_type(base),
                literals,
                _unchanged_type(item),
                _unchanged_type(_tuple_item(item)),
            )
        )
    return tuple(checks)


class Record:
    """Check annotated fields once at construction. Nested records have already validated."""

    __slots__ = ()

    def __post_init__(self) -> None:
        for name, hint, nullable, exact, literals, item, inner in _record_fields(type(self)):
            raw = getattr(self, name)
            # Exact immutable values need no normalization or tuple reconstruction.
            # Mismatches still go through _convert for the same error codes.
            if type(raw) is exact or (nullable and raw is None):
                continue
            if literals and type(raw) is str and raw in literals:
                continue
            if type(raw) is tuple:
                if item is not None and _all_exact(raw, item):
                    continue
                if inner is not None and all(type(t) is tuple and _all_exact(t, inner) for t in raw):
                    continue
            checked = _convert(raw, hint, False)
            if checked is not raw:
                object.__setattr__(self, name, checked)


@dataclass(frozen=True, slots=True)
class Envelope(Record):
    schema: str
    schema_version: int
    payload: object

    def __post_init__(self):
        Record.__post_init__(self)
        if not self.schema or self.schema_version < 1:
            raise UnsupportedSchema()


class SchemaRegistry:
    """Explicit per-boundary allowlist. Wire text never chooses a module to import."""

    def __init__(self):
        self._schemas: dict[tuple[str, int], type] = {}

    def register(self, name: str, schema_version: int, schema: type) -> None:
        if type(name) is not str or not name or type(schema_version) is not int or schema_version < 1:
            raise UnsupportedSchema()
        key = (name, schema_version)
        if key in self._schemas:
            raise CodecError("DUPLICATE_SCHEMA")
        self._schemas[key] = schema

    def decode(self, value: Any) -> Envelope:
        _require(type(value) is dict)
        expected = {"schema", "schema_version", "payload"}
        if value.keys() - expected:
            raise UnknownField()
        _require(expected == value.keys(), "MISSING_FIELD")
        name, version = value["schema"], value["schema_version"]
        if type(name) is not str or type(version) is not int or (name, version) not in self._schemas:
            raise UnsupportedSchema()
        return Envelope(name, version, _convert(value["payload"], self._schemas[name, version], True))


def decode_canonical(data: bytes | str, schema: Any) -> Any:
    value = strict_loads(data)
    try:
        if isinstance(schema, SchemaRegistry):
            return schema.decode(value)
        return _convert(value, schema, True)
    except (TypeError, OverflowError, RecursionError):
        raise CodecError("TYPE_MISMATCH") from None
