"""Check the intraday SQL demonstration's evidence rules without a database."""

from datetime import datetime
from importlib import import_module

import pytest

shift = import_module("evidence.04.shift_replay")
START = datetime(2026, 10, 26, 10, 0)


def test_incomplete_delivery_or_backwards_coverage_cannot_advance():
    replay = shift.Replay(START)
    for complete, through in [(False, START), (True, None), (True, START.replace(hour=9))]:
        with pytest.raises(ValueError):
            replay.collect(complete, through, [])
        assert replay.through == START
        assert replay.events == {}


def test_repeat_preserves_all_revisions_and_fails_on_content_change():
    replay = shift.Replay(START)
    rows = [("a", "1", "REPORTED_COMPLETION", False, START), ("a", "2", "COMPLETED", True, START)]
    assert replay.collect(True, START, rows) == 2
    assert replay.collect(True, START, rows) == 0
    with pytest.raises(ValueError):
        replay.collect(
            True,
            START.replace(hour=12),
            [("b", "1", "STARTED", False, START), ("a", "2", "REOPENED", False, START)],
        )
    assert replay.through == START and len(replay.events) == 2
    assert replay.events["a", "1"][0] == "REPORTED_COMPLETION"
    assert replay.events["a", "2"][0] == "COMPLETED"
