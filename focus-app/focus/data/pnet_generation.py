"""Optional, strict linkage from a cut's approved stage entry to the PNET rows.

This is an integrity check. Authority comes from the external stage loader and
its protected receipt, never from a producer's local export or these hashes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timedelta

from focus.data.sourcetime import parse_datetime
from focus.timebase import as_utc

FIELDS = frozenset(
    {
        "version",
        "scope",
        "upstream_revision",
        "manifest_sha",
        "content_sha",
        "source_timezone",
        "captured_at_utc",
        "latest_load_utc",
        "confirmed_at_utc",
    }
)


def identity(value: object) -> bool:
    return (
        type(value) is str and 0 < len(value) <= 256 and value.isprintable() and value.strip() == value
    )


def digest(value: object) -> bool:
    return type(value) is str and bool(re.fullmatch("[0-9a-f]{64}", value))


def instant(value: object) -> datetime:
    if type(value) is not str or not value.endswith("Z"):
        raise ValueError("PNET_UTC_REQUIRED")
    return as_utc(parse_datetime(value))


def matches(
    marker: object,
    *,
    scope: str | None,
    source_timezone: str | None,
    content_sha: str,
    latest: datetime | None,
    cutoff: datetime,
    max_hours: int,
) -> bool:
    if not isinstance(marker, Mapping) or marker.keys() != FIELDS:
        return False
    try:
        return (
            type(marker["version"]) is int
            and marker["version"] == 1
            and identity(scope)
            and marker["scope"] == scope
            and identity(marker["upstream_revision"])
            and digest(marker["manifest_sha"])
            and digest(content_sha)
            and marker["content_sha"] == content_sha
            and identity(source_timezone)
            and marker["source_timezone"] == source_timezone
            and latest is not None
            and latest == instant(marker["latest_load_utc"])
            and latest <= instant(marker["captured_at_utc"]) <= cutoff
            and instant(marker["confirmed_at_utc"]) == cutoff
            and cutoff - latest <= timedelta(hours=max_hours)
        )
    except (ValueError, OverflowError, TypeError):
        return False
