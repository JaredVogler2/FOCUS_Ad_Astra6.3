"""D-25 point-in-time team attribution for performance rollups."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from focus.timebase import as_utc

if TYPE_CHECKING:
    from focus.data.workforce import EffectiveAssignment


@dataclass(frozen=True, slots=True)
class OrgChartEntry:
    team: str
    seq: int
    start: datetime
    end: datetime | None
    superintendent: str | None = field(repr=False)
    members_naming_top: int
    members_total: int
    status: str
    detail: str | None = field(repr=False)


def _split_detail(ranked: list[tuple[str, int]]) -> str:
    """Keep whole names, including supplementary characters, within nvarchar(400)."""
    text = "members name "
    for index, (name, count) in enumerate(ranked):
        remainder = len(ranked) - index - 1
        suffix = f", +{remainder} others" if remainder else ""
        updated = text + (", " if index else "") + f"{name} ({count})"
        if len((updated + suffix).encode("utf-16-le")) > 800:
            return f"{text}, +{remainder + 1} others"
        text = updated
    return text


def build_org_chart(assignments: Sequence[EffectiveAssignment]) -> tuple[OrgChartEntry, ...]:
    """Sweep each team's in-scope boundaries. Each member counts once per name.

    A worker can have overlapping assignments for the same team. Keep a reference
    count for each nomination so the earlier end cannot remove all their votes.
    """
    changes = defaultdict(lambda: defaultdict(list))
    for row in assignments:
        start = as_utc(row.start)
        end = as_utc(row.end) if row.end is not None else None
        if end is not None and end <= start:
            raise ValueError("INVALID_ASSIGNMENT_INTERVAL")
        name = row.superintendent if row.superintendent and not row.superintendent.isspace() else None
        changes[row.team][start].append((row.person, name, 1))
        if end is not None:
            changes[row.team][end].append((row.person, name, -1))

    result = []
    for team, events in sorted(changes.items()):
        active = defaultdict(Counter)
        votes = Counter()
        boundaries = sorted(events)
        seq = 0
        for index, start in enumerate(boundaries):
            for person, name, delta in events[start]:
                nominations = active[person]
                nominations[name] += delta
                if name is not None and nominations[name] == 1 and delta == 1:
                    votes[name] += 1
                elif nominations[name] == 0:
                    del nominations[name]
                    if name is not None:
                        votes[name] -= 1
                        if votes[name] == 0:
                            del votes[name]
                if not nominations:
                    del active[person]
            if not active:
                continue
            end = boundaries[index + 1] if index + 1 < len(boundaries) else None
            ranked = sorted(votes.items(), key=lambda pair: (-pair[1], pair[0]))
            winner, count = ranked[0] if ranked else (None, 0)
            status = "NO_SUPERINTENDENT" if not ranked else "OK"
            detail = None
            if len(ranked) > 1:
                status = "MIXED_SUPERINTENDENT"
                detail = _split_detail(ranked)
            seq += 1
            result.append(
                OrgChartEntry(team, seq, start, end, winner, count, len(active), status, detail)
            )
    return tuple(result)


def superintendent_at(
    chart: Sequence[OrgChartEntry], team: str, instant: datetime
) -> tuple[str | None, str]:
    """Read a chart from build_org_chart at the team's exact shift start."""
    instant = as_utc(instant)
    index = bisect_right(chart, (team, instant), key=lambda row: (row.team, row.start)) - 1
    if index >= 0:
        row = chart[index]
        if row.team == team and (row.end is None or instant < row.end):
            return row.superintendent, row.status
    return None, "NO_SUPERINTENDENT"
