"""Explicit pytest switch for the isolated worker experiment. Does not affect the CLI."""

from collections import Counter
from unittest.mock import patch

import pytest

from focus.engine import schedule_cli
from focus.engine.final_capture import FinalCapture


@pytest.fixture(autouse=True, scope="session")
def capture_fixture_workers():
    counts = Counter()
    worker = schedule_cli.execute_worker
    take = FinalCapture.take

    def enabled(services, run):
        counts["entered"] += 1
        return worker(services, run, _capture_limit=32 << 20)

    def measure(self, *args, **kwargs):
        result = take(self, *args, **kwargs)
        if result is None:
            counts["fallback"] += 1
        else:
            counts["captured"] += 1
            counts["bytes"] += len(result[2])
        return result

    with (
        patch.object(schedule_cli, "execute_worker", enabled),
        patch.object(FinalCapture, "take", measure),
    ):
        yield counts
    print("Fixture-only validation trial", dict(counts))
    assert counts["entered"] >= counts["captured"] > 0
