"""Compare exact and unusual admission evidence with full record validation."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import IntEnum
from typing import get_type_hints
from zoneinfo import ZoneInfo

import pytest

from focus.codec import CodecError, Record, canonical_bytes, decode_canonical, require_hashes
from focus.contracts.runs import EvidenceRef
from focus.ids import require_id

STAMP = datetime(2026, 11, 1, 1, 30, 0, 123456, tzinfo=UTC)
INPUT = {
    "dataset_id": "DS-" + "0" * 64,
    "ordinal": 0,
    "revision": None,
    "query_sha": "1" * 64,
    "schema_sha": "2" * 64,
    "content_sha": "3" * 64,
    "source_clock": STAMP,
    "source_timezone": "UTC",
    "source_run_id": "RUN-" + "4" * 64,
}


@dataclass(frozen=True, slots=True)
class _Reference(EvidenceRef):
    def __post_init__(self):
        Record.__post_init__(self)
        require_id(self.dataset_id, "DS")
        require_id(self.source_run_id, "RUN")
        require_hashes(self.query_sha, self.schema_sha, self.content_sha)
        if self.ordinal < 0:
            raise ValueError("INVALID_SOURCE_ORDINAL")


@dataclass(frozen=True, slots=True)
class _Extended(EvidenceRef):
    extra: int


class _Ordinal(IntEnum):
    FIRST = 0


class _Text(str):
    pass


class _DriverStamp(datetime):
    pass


def test_guard_tracks_complete_evidence_schema():
    assert get_type_hints(EvidenceRef) == {
        "dataset_id": str,
        "ordinal": int,
        "revision": str | int | None,
        "query_sha": str,
        "schema_sha": str,
        "content_sha": str,
        "source_clock": datetime | None,
        "source_timezone": str | None,
        "source_run_id": str,
    }
    with pytest.raises(CodecError, match="TYPE_MISMATCH"):
        _Extended(**INPUT, extra=True)


@pytest.mark.parametrize("revision", [None, 0, -3, "航空-1"])
@pytest.mark.parametrize(
    "clock",
    [
        None,
        STAMP,
        STAMP.replace(fold=1),
        STAMP.replace(tzinfo=timezone(timedelta(hours=4, minutes=30))),
        STAMP.replace(tzinfo=ZoneInfo("America/Los_Angeles"), fold=0),
        STAMP.replace(tzinfo=ZoneInfo("America/Los_Angeles"), fold=1),
    ],
)
def test_same_bytes_and_round_trip_after_clock_normalization(revision, clock):
    values = dict(INPUT, source_clock=clock, revision=revision, source_timezone=None)
    original = _Reference(**values)
    revised = EvidenceRef(**values)
    assert canonical_bytes(revised) == canonical_bytes(original)
    assert decode_canonical(canonical_bytes(original), EvidenceRef) == revised
    if clock is not None:
        assert revised.source_clock.tzinfo is UTC
        assert revised.source_clock.fold == original.source_clock.fold


@pytest.mark.parametrize(
    "bad",
    [
        {"dataset_id": "RUN-" + "0" * 64},
        {"dataset_id": _Text(INPUT["dataset_id"])},
        {"source_run_id": "RUN-" + "4" * 63},
        {"source_run_id": None},
        {"source_timezone": _Text("UTC")},
        {"ordinal": _Ordinal.FIRST},
        {"ordinal": False},
        {"ordinal": -1},
        {"revision": True},
        {"revision": _Ordinal.FIRST},
        {"revision": _Text("0")},
        {"revision": float("nan")},
        {"query_sha": "g" * 64},
        {"query_sha": _Text(INPUT["query_sha"])},
        {"schema_sha": "2" * 63},
        {"schema_sha": 1.0},
        {"content_sha": "3" * 65},
        {"content_sha": None},
        {"source_clock": STAMP.replace(tzinfo=None)},
        {"source_clock": _DriverStamp(2026, 10, 26, tzinfo=UTC)},
        {"source_clock": "2026-10-26T08:00:00Z"},
        {"dataset_id": "bad", "revision": False, "ordinal": -1},
        {"query_sha": "bad", "source_run_id": 1},
        {"source_run_id": "bad", "ordinal": -1, "source_clock": STAMP.replace(tzinfo=None)},
    ],
)
def test_identical_rejection_including_error_precedence_after_valid_row(bad):
    EvidenceRef(**INPUT)
    values = INPUT | bad
    with pytest.raises(ValueError) as expected:
        _Reference(**values)
    with pytest.raises(type(expected.value)) as actual:
        EvidenceRef(**values)
    assert type(actual.value) is type(expected.value)
    assert actual.value.args == expected.value.args
