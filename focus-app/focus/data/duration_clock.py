"""Diagnostic clock unions. The planner uses the separate completed-episode feed."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from itertools import pairwise
from types import MappingProxyType

from focus.data.datasets import CaptureResult
from focus.data.sourcetime import parse_datetime
from focus.timebase import EPOCH, as_utc

_MINUTE = 60_000_000
_WHOLE = re.compile(r" *[+-]?[0-9]+ *")
type _Span = tuple[int, int]
type _Rows = CaptureResult | Iterable[ClockRow | Mapping[str, object]]


@dataclass(frozen=True, slots=True)
class ClockRow:
    source_event_key: str
    source_revision: str
    person_key: str
    start_us: int
    end_us: int
    is_voided: bool = False
    episode_key: str | None = None
    observed_at_utc: datetime | None = None


@dataclass(frozen=True, slots=True)
class EpisodeMetrics:
    """Durations and crew histogram in exact minutes. Boundaries are epoch microseconds."""

    active: Fraction
    effort: Fraction
    cycle: Fraction
    islands: tuple[_Span, ...]
    gaps: tuple[_Span, ...]
    crew_profile: Mapping[int, Fraction]
    peak: int
    voided: int
    invalid: int


def revision_rank(revision: str) -> tuple[int, int, bytes]:
    """Signed 64-bit whole numbers outrank text. Original bytes break numeric ties (P09-11)."""
    if type(revision) is not str:
        raise ValueError("BAD_SOURCE_REVISION")
    raw = revision.encode()
    if _WHOLE.fullmatch(revision):
        number = int(revision)
        if -(2**63) <= number < 2**63:
            return 1, number, raw
    return 0, 0, raw


def _instant(value: object) -> datetime:
    # SQL datetime2(6) values in the clock feed have explicit UTC column semantics.
    parsed = parse_datetime(value)
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else as_utc(parsed)


def _micros(value: object) -> int:
    return (_instant(value) - EPOCH) // timedelta.resolution


def _void(value: object) -> bool:
    # Direct text imports can spell a bit as text. Captures retain the stricter
    # stage-05 BAD_BOOLEAN issue and never admit such an invalid source row.
    if type(value) is bool:
        return value
    if type(value) is str and value in ("0", "1", "false", "true"):
        return value in ("1", "true")
    raise ValueError("BAD_BOOLEAN")


def _select(rows: _Rows, cutoff: datetime | None, episode_key: str | None):
    bad = set()
    if isinstance(rows, CaptureResult):
        if rows.dataset != "clock_observations" or not rows.captured:
            raise ValueError("CLOCK_OBSERVATIONS_UNAVAILABLE")
        bad = {error["ordinal"] for error in rows.errors}
        rows = rows.rows

    latest = {}
    for ordinal, row in enumerate(rows):
        if isinstance(row, ClockRow):
            key, rev, observed = row.source_event_key, row.source_revision, row.observed_at_utc
        else:
            key, rev = row["SOURCE_EVENT_KEY"], row["SOURCE_REVISION"]
            observed = row.get("OBSERVED_AT_UTC")
        if cutoff is not None and _instant(observed) > cutoff:
            continue
        rank = revision_rank(rev)
        if key not in latest or latest[key][0] < rank:
            latest[key] = rank, row, ordinal
        elif rank == latest[key][0] and row != latest[key][1]:
            raise ValueError("REVISION_CONTENT_CONFLICT")

    # A correction may move an event to another episode, void it or invalidate
    # its clock. Never fall back to the older interval in any of those cases.
    admitted = []
    voided = invalid = 0
    for key in sorted(latest):
        _, row, ordinal = latest[key]
        typed = isinstance(row, ClockRow)
        episode = row.episode_key if typed else row.get("EPISODE_KEY")
        if episode_key is not None and episode != episode_key:
            continue
        if ordinal in bad:
            invalid += 1
            continue
        try:
            if _void(row.is_voided if typed else row["IS_VOIDED"]):
                voided += 1
                continue
            if typed:
                if row.is_voided is not False:
                    row = replace(row, is_voided=False)
            else:
                observed = row.get("OBSERVED_AT_UTC")
                row = ClockRow(
                    key,
                    row["SOURCE_REVISION"],
                    row["PERSON_KEY"],
                    _micros(row["START_UTC"]),
                    _micros(row["END_UTC"]),
                    False,
                    episode,
                    _instant(observed) if observed is not None else None,
                )
            if (
                type(row.person_key) is not str
                or not row.person_key.strip()
                or type(row.start_us) is not int
                or type(row.end_us) is not int
                or row.end_us <= row.start_us
            ):
                invalid += 1
                continue
        except (KeyError, ValueError, OverflowError):
            invalid += 1
            continue
        admitted.append(row)
    return admitted, voided, invalid


def admit_latest_revisions(
    rows: _Rows, *, cutoff: datetime | None = None, episode_key: str | None = None
) -> list[ClockRow]:
    """Reduce the visible rows by event key before excluding voids and invalid intervals."""
    return _select(rows, cutoff, episode_key)[0]


def interval_union(intervals: Iterable[_Span]) -> list[_Span]:
    """Merge overlapping or touching half-open intervals against the island's running end."""
    islands = []
    for start, end in sorted(intervals):
        if type(start) is not int or type(end) is not int:
            raise TypeError("EXPECTED_INTEGER_MICROSECONDS")
        if end <= start:
            continue
        if not islands or start > islands[-1][1]:
            islands.append((start, end))
        elif end > islands[-1][1]:
            islands[-1] = islands[-1][0], end
    return islands


def union_length(intervals: Iterable[_Span]) -> int:
    return sum(end - start for start, end in interval_union(intervals))


def episode_metrics(
    clocks: _Rows, *, episode_key: str | None = None, cutoff: datetime | None = None
) -> EpisodeMetrics:
    """Count distinct owners at each instant. Gaps contribute only to the cycle."""
    rows, voided, invalid = _select(clocks, cutoff, episode_key)
    if episode_key is None and len({row.episode_key for row in rows}) > 1:
        raise ValueError("MULTIPLE_CLOCK_EPISODES")
    by_owner = defaultdict(list)
    for row in rows:
        by_owner[row.person_key].append((row.start_us, row.end_us))

    # Merge each person's overlaps before counting concurrency. Simultaneous
    # starts and stops share one delta, so a handoff cannot raise peak crew.
    deltas = Counter()
    owner_spans = []
    for intervals in by_owner.values():
        for start, end in interval_union(intervals):
            owner_spans.append((start, end))
            deltas[start] += 1
            deltas[end] -= 1
    islands = tuple(interval_union(owner_spans))
    gaps = tuple((left[1], right[0]) for left, right in pairwise(islands))
    durations = Counter()
    crew = 0
    previous = None
    for instant in sorted(deltas):
        if previous is not None:
            durations[crew] += instant - previous
        crew += deltas[instant]
        previous = instant
    profile = {level: Fraction(us, _MINUTE) for level, us in sorted(durations.items())}
    active = sum(end - start for start, end in islands)
    effort = sum(end - start for start, end in owner_spans)
    cycle = islands[-1][1] - islands[0][0] if islands else 0
    return EpisodeMetrics(
        Fraction(active, _MINUTE),
        Fraction(effort, _MINUTE),
        Fraction(cycle, _MINUTE),
        islands,
        gaps,
        MappingProxyType(profile),
        max(profile, default=0),
        voided,
        invalid,
    )
