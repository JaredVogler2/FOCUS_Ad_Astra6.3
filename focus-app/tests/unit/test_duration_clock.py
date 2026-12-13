"""A16. Raw owner-clock diagnostics and exact interval-union arithmetic."""

from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from random import Random

import pytest

from focus.data.datasets import REGISTRY, CaptureResult, FixtureDatasetReader
from focus.data.duration_clock import (
    ClockRow,
    admit_latest_revisions,
    episode_metrics,
    interval_union,
    revision_rank,
    union_length,
)
from focus.timebase import EPOCH

ROOT = Path(__file__).resolve().parents[2]
CUT = datetime(2026, 10, 26, 10, tzinfo=UTC)
MINUTE = 60_000_000


def test_union_running_max_example():
    intervals = [(0, 60), (10, 20), (60, 90), (100, 110)]
    assert interval_union(reversed(intervals)) == [(0, 90), (100, 110)]
    assert union_length(intervals) == 100
    # Neither a single microsecond nor a week-long interval may be capped or bridged.
    week = 7 * 24 * 60 * MINUTE
    assert interval_union([(-2, -1), (0, 1), (0, week), (3, 1), (2, 2)]) == [(-2, -1), (0, week)]
    assert union_length([]) == 0
    with pytest.raises(TypeError, match="EXPECTED_INTEGER_MICROSECONDS"):
        interval_union([(False, 2)])


def test_union_owner_effort_and_cycle():
    capture = FixtureDatasetReader().capture(
        REGISTRY["clock_observations"], ROOT / "fixtures/inputs/manufacturing_demo", CUT
    )
    actual = episode_metrics(capture, episode_key="UNION-DEMO", cutoff=CUT)
    start = (datetime(2026, 10, 26, 7, 40, tzinfo=UTC) - EPOCH) // timedelta.resolution
    expected = ((start, start + 90 * MINUTE), (start + 100 * MINUTE, start + 110 * MINUTE))
    assert actual.islands == expected and actual.gaps == ((expected[0][1], expected[1][0]),)
    assert (actual.active, actual.effort, actual.cycle) == (100, 110, 110)
    assert (actual.peak, actual.voided, actual.invalid) == (2, 1, 0)
    assert actual.crew_profile == {0: 10, 1: 90, 2: 10}
    rows = admit_latest_revisions(capture, episode_key="UNION-DEMO")
    assert [(r.source_event_key, r.person_key) for r in rows] == [
        ("CLK-1", "P1"),
        ("CLK-2", "P2"),
        ("CLK-3", "P1"),
        ("CLK-4", "P2"),
    ]


def test_latest_revision_wins_and_void_removes():
    first = ClockRow("k", "2", "P", 1, 3)
    latest = replace(first, source_revision="10", end_us=9)
    variants = [
        first,
        latest,
        replace(first, source_revision="B"),
        replace(first, source_revision="02"),
    ]
    for rows in (variants, variants[::-1]):
        assert admit_latest_revisions(rows) == [latest]
        assert admit_latest_revisions([r for r in rows if r.source_revision != "10"]) == [first]
        void = replace(latest, source_revision="11", is_voided=True)
        assert admit_latest_revisions([*rows, void]) == []
        metrics = episode_metrics([*rows, void])
        assert metrics.voided == 1 and metrics.invalid == 0
        assert metrics.islands == metrics.gaps == ()
        assert metrics.active == metrics.cycle == metrics.effort == metrics.peak == 0
    with pytest.raises(ValueError, match="REVISION_CONTENT_CONFLICT"):
        admit_latest_revisions([first, replace(first, end_us=5)])


def test_revision_rank_uses_signed_bigint_range_and_original_bytes():
    assert revision_rank(" +2 ") == (1, 2, b" +2 ")
    assert revision_rank("2") > revision_rank("02")
    assert revision_rank("10") > revision_rank("9") > revision_rank("-1")
    assert revision_rank(str(-(2**63))) > revision_rank("zz")
    assert revision_rank(str(2**63 - 1)) > revision_rank(str(2**63))
    for token in ("", "²", "２", "2.0", str(-(2**63) - 1), str(2**63)):
        assert revision_rank(token) == (0, 0, token.encode())


def test_visibility_precedes_revision_and_episode_selection():
    first = ClockRow("k", "1", "P", 0, 10, episode_key="A", observed_at_utc=CUT)
    moved = replace(
        first, source_revision="2", episode_key="A ", observed_at_utc=CUT + timedelta(microseconds=1)
    )
    assert admit_latest_revisions([moved, first], cutoff=CUT) == [first]
    assert not admit_latest_revisions([first, moved], episode_key="A")
    assert admit_latest_revisions([first, moved], episode_key="A ") == [moved]
    with pytest.raises(ValueError, match="MULTIPLE_CLOCK_EPISODES"):
        episode_metrics([first, replace(moved, source_event_key="K")])
    invalid = replace(first, source_revision="2", end_us=0)
    metrics = episode_metrics([first, invalid, replace(first, source_event_key="a", end_us=-1)])
    assert metrics.invalid == 2 and metrics.active == 0


def test_raw_text_false_is_never_truthy_and_invalid_capture_rows_stay_excluded():
    raw = {
        "SOURCE_EVENT_KEY": "k",
        "SOURCE_REVISION": "1",
        "PERSON_KEY": "P",
        "START_UTC": "1969-12-31T19:00:00.000005-05:00",
        "END_UTC": "1970-01-01T00:00:00.000006",
        "OBSERVED_AT_UTC": CUT,
        "IS_VOIDED": "0",
    }
    for false in ("0", "false", False):
        typed = ClockRow("k", "1", "P", 5, 6, is_voided=false)
        assert admit_latest_revisions([typed])[0].is_voided is False
        m = episode_metrics([{**raw, "IS_VOIDED": false}], cutoff=CUT)
        assert m.active == m.effort == m.cycle == Fraction(1, MINUTE)
        assert m.islands == ((5, 6),) and m.voided == m.invalid == 0
    assert episode_metrics([{**raw, "IS_VOIDED": "maybe"}]).invalid == 1
    failed = CaptureResult("clock_observations", "ROWS", (raw,), errors=({"ordinal": 0},))
    assert episode_metrics(failed).invalid == 1
    with pytest.raises(ValueError, match="CLOCK_OBSERVATIONS_UNAVAILABLE"):
        episode_metrics(CaptureResult("clock_observations", "NOT_PROBED"))


def test_sweep_agrees_with_independent_distinct_owner_counts():
    # Short integer windows admit a brute-force check at every microsecond.
    random = Random(9)
    for _ in range(400):
        clocks = [
            ClockRow(
                str(n),
                "1",
                random.choice(("P", "P ", "p", "Q")),
                random.randrange(-10, 20),
                random.randrange(-10, 20),
            )
            for n in range(random.randrange(1, 20))
        ]
        usable = [c for c in clocks if c.start_us < c.end_us]
        result = episode_metrics(clocks)
        assert result.invalid == len(clocks) - len(usable)
        first = min((c.start_us for c in usable), default=0)
        last = max((c.end_us for c in usable), default=0)
        counts = Counter(
            len({c.person_key for c in usable if c.start_us <= tick < c.end_us})
            for tick in range(first, last)
        )
        assert result.peak == max(counts, default=0)
        assert result.crew_profile == {level: Fraction(us, MINUTE) for level, us in counts.items()}
        assert result.cycle == Fraction(last - first, MINUTE)
        assert result.active == result.cycle - Fraction(counts[0], MINUTE)
        assert result.effort == Fraction(sum(level * us for level, us in counts.items()), MINUTE)
        assert sum(b - a for a, b in result.gaps) == counts[0]
