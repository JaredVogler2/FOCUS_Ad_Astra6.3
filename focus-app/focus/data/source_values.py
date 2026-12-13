"""Lossless SQL / fixture capture values and canonical JSON Lines (stage 05)."""

from __future__ import annotations

import re
from base64 import b64decode, b64encode
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from types import MappingProxyType
from typing import TYPE_CHECKING
from uuid import UUID

from focus.codec import canonical_bytes, encode_plain
from focus.data.sourcetime import SourceTimeError, parse_datetime, utc_column

if TYPE_CHECKING:
    from focus.data.registry import DatasetSpec


class SourceValueError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class TextPool:
    """Reuse exact short strings during one dataset read, including repeated keys.

    Limit dictionary growth on high-cardinality data. Once full, existing
    matches still share storage and all other values pass through unchanged.
    """

    __slots__ = ("_strings",)
    MAX_ENTRIES = 8192
    MAX_CHARS = 64

    def __init__(self) -> None:
        self._strings: dict[str, str] = {}

    def __len__(self) -> int:
        return len(self._strings)

    def share[T](self, value: T) -> T:
        if type(value) is not str or len(value) > self.MAX_CHARS:
            return value
        if len(self._strings) >= self.MAX_ENTRIES:
            return self._strings.get(value, value)
        return self._strings.setdefault(value, value)


@dataclass(frozen=True, slots=True)
class RowIssue:
    """A source fact is unusable. A required identity failure also prevents admission."""

    dataset: str
    ordinal: int
    column: str
    code: str
    fatal: bool

    @property
    def reason(self) -> str:
        return "SOURCE_VALUE_INVALID" if self.fatal else "SOURCE_ROW_INVALID"


_LIMITS = {
    "tinyint": (0, 255),
    "smallint": (-(2**15), 2**15 - 1),
    "int": (-(2**31), 2**31 - 1),
    "bigint": (-(2**63), 2**63 - 1),
}
_NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _decimal(value: object, precision: int, scale: int) -> str:
    if isinstance(value, Decimal):
        amount = value
    elif type(value) is int or (type(value) is str and _NUMBER.fullmatch(value)):
        amount = Decimal(value)
    else:
        raise SourceValueError("BAD_DECIMAL")
    if not amount.is_finite() or (not amount.is_zero() and amount.adjusted() >= precision - scale):
        raise SourceValueError("BAD_DECIMAL")
    # Never round or pass through the caller's active decimal context.
    if amount.as_tuple().exponent < -scale:
        raise SourceValueError("BAD_DECIMAL")
    return format(amount, "f")


def _timestamp(value: object, precision: int, *, offset: bool, utc: bool) -> str:
    try:
        stamp = parse_datetime(value)
        delta = stamp.utcoffset()
        if offset:
            if delta is None or abs(delta) > timedelta(hours=14) or delta % timedelta(minutes=1):
                raise SourceValueError("BAD_SOURCE_DATETIME")
        elif utc and delta is not None:
            stamp = stamp.astimezone(UTC).replace(tzinfo=None)
        if stamp.microsecond % 10 ** (6 - precision):
            raise SourceValueError("BAD_SOURCE_DATETIME")
        text = stamp.replace(tzinfo=None).isoformat(timespec="seconds")
        if precision:
            text += "." + f"{stamp.microsecond:06d}"[:precision]
        if stamp.tzinfo is not None:
            text += stamp.isoformat(timespec="seconds")[19:]
        return text
    except (SourceTimeError, OverflowError):
        raise SourceValueError("BAD_SOURCE_DATETIME") from None


@lru_cache(maxsize=256)
def _declaration(sql_type: str) -> tuple[str, str]:
    base, _, params = sql_type.lower().partition("(")
    return base, params.removesuffix(")")


def canonical_value(
    sql_type: str, value: object, nullable: bool = True, *, column: str = ""
) -> str | int | bool | None:
    if value is None:
        if nullable:
            return None
        raise SourceValueError("NULL_NOT_ALLOWED")
    base, params = _declaration(sql_type)
    if base == "bit":
        if type(value) is not bool:
            raise SourceValueError("BAD_BOOLEAN")
        return value
    if base in _LIMITS:
        low, high = _LIMITS[base]
        if type(value) is not int or not low <= value <= high:
            raise SourceValueError("BAD_INTEGER")
        return value
    if base == "decimal":
        p, s = map(int, params.split(","))
        return _decimal(value, p, s)
    if base in ("varchar", "char", "nvarchar", "nchar"):
        if type(value) is not str:
            raise SourceValueError("BAD_TEXT")
        try:
            width = (
                len(value.encode("utf-16le")) // 2
                if base.startswith("n") and not value.isascii()
                else len(value)
            )
        except UnicodeError:
            raise SourceValueError("BAD_TEXT") from None
        if params != "max" and width > int(params):
            raise SourceValueError("BAD_TEXT")
        return value
    if base == "date":
        if type(value) is date:
            return value.isoformat()
        if type(value) is str and _DATE.fullmatch(value):
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                pass
        raise SourceValueError("BAD_SOURCE_DATE")
    if base in ("datetime", "datetime2", "datetimeoffset"):
        precision = 3 if base == "datetime" else int(params)
        return _timestamp(value, precision, offset=base == "datetimeoffset", utc=utc_column(column))
    if base == "uniqueidentifier":
        if isinstance(value, UUID):
            return str(value)
        if type(value) is str:
            try:
                return str(UUID(value))
            except ValueError:
                pass
        raise SourceValueError("BAD_UUID")
    if base == "varbinary":
        if type(value) is str:
            try:
                raw = b64decode(value, validate=True)
                if b64encode(raw).decode() != value:
                    raise SourceValueError("BAD_BINARY")
            except ValueError:
                raise SourceValueError("BAD_BINARY") from None
        elif isinstance(value, (bytes, bytearray)):
            raw = value
        else:
            raise SourceValueError("BAD_BINARY")
        if params != "max" and len(raw) > int(params):
            raise SourceValueError("BAD_BINARY")
        return b64encode(raw).decode("ascii")
    raise SourceValueError("UNSUPPORTED_SOURCE_TYPE")


def _evidence(value: object) -> object:
    """Keep the rejected source value separate from its usability decision."""
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return b64encode(value).decode("ascii")
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if type(value) is float:
        raise SourceValueError("FLOAT_NOT_ALLOWED")
    return value


def capture_converter():
    """Share exact conversions of repeated short text only within one capture."""
    cached = lru_cache(maxsize=TextPool.MAX_ENTRIES)(canonical_value)

    def convert(sql_type, value, nullable, *, column):
        if type(value) is str and len(value) <= TextPool.MAX_CHARS:
            return cached(sql_type, value, nullable, column=column)
        return canonical_value(sql_type, value, nullable, column=column)

    return convert


def canonical_row(
    spec: DatasetSpec, raw: Mapping | Sequence, ordinal: int = 0, *, convert=canonical_value
) -> tuple[dict, tuple[RowIssue, ...]]:
    """Preserve projection order, nulls, source text and rejected facts for audit."""
    columns = spec.projection
    if len(raw) != len(columns) or isinstance(raw, (str, bytes, bytearray)):
        raise SourceValueError("SCHEMA_DRIFT")
    if isinstance(raw, Mapping):
        if any(k not in raw for k in columns):
            raise SourceValueError("SCHEMA_DRIFT")
        values = (raw[k] for k in columns)
    else:
        values = raw
    row = {}
    issues = []
    for column, value in zip(columns, values, strict=True):
        try:
            row[column] = convert(spec.types[column], value, spec.nullable[column], column=column)
        except SourceValueError as exc:
            if exc.code == "UNSUPPORTED_SOURCE_TYPE":
                raise
            fatal = spec.required and column in spec.key_columns
            issues.append(RowIssue(spec.name, ordinal, column, exc.code, fatal))
            row[column] = _evidence(value)
    return row, tuple(issues)


def row_bytes(row: Mapping) -> bytes:
    """Keep rejected and non-primitive facts on the complete normalization path."""
    if type(row) is MappingProxyType:
        row = dict(row)
    if type(row) is dict:
        for key, value in row.items():
            if type(key) is not str or (value is not None and type(value) not in (str, int, bool)):
                break
        else:
            return encode_plain(row)
    return canonical_bytes(row)


class RowHasher:
    """Hash one canonical row at a time. The query/reader owns total row order."""

    def __init__(self, projection: Sequence[str]):
        self._columns = frozenset(projection)
        if len(self._columns) != len(projection):
            raise SourceValueError("SCHEMA_DRIFT")
        self._hash = sha256()

    def add(self, row: Mapping) -> Mapping:
        if self._columns != row.keys():
            raise SourceValueError("SCHEMA_DRIFT")
        self._hash.update(row_bytes(row))
        self._hash.update(b"\n")
        return row

    def hexdigest(self) -> str:
        return self._hash.hexdigest()
