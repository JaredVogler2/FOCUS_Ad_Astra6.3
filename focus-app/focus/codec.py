"""Exact JSON shared by configuration, policy provenance and domain records."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from typing import Any, NoReturn


class CodecError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class NaiveDatetimeError(CodecError):
    def __init__(self):
        super().__init__("NAIVE_DATETIME")


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise CodecError("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _reject_float(token: str) -> NoReturn:
    raise CodecError("FLOAT_NOT_ALLOWED")


def _reject_constant(token: str) -> NoReturn:
    raise CodecError("NONFINITE_NUMBER")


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


def strict_loads(data: str | bytes) -> Any:
    """Parse one UTF-8 value without lossy number or duplicate-key coercion."""
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        if not isinstance(data, str):
            raise CodecError("INVALID_JSON")
        value = json.loads(
            data, object_pairs_hook=_unique, parse_float=_reject_float, parse_constant=_reject_constant
        )
        _check_strings(value)
        return value
    except CodecError:
        raise
    except (ValueError, RecursionError):
        raise CodecError("INVALID_JSON") from None


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        raise CodecError("FLOAT_NOT_ALLOWED" if math.isfinite(value) else "NONFINITE_NUMBER")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise CodecError("NONFINITE_NUMBER")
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
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    raise CodecError("UNSUPPORTED_TYPE")


def canonical_bytes(obj: Any) -> bytes:
    try:
        return json.dumps(
            _plain(obj), ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    except UnicodeError:
        raise CodecError("INVALID_UNICODE") from None
    except RecursionError:
        raise CodecError("INVALID_JSON") from None


def content_sha256(obj: Any) -> str:
    return sha256(canonical_bytes(obj)).hexdigest()
