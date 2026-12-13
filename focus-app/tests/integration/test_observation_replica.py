"""Read-only EVENT producer parity on the loopback synthetic SQL Server 2022 replica."""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from focus.codec import canonical_bytes
from focus.performance.actuals import (
    FixtureObservationReader,
    NormalizationContext,
    ObservationError,
    SqlObservationReader,
    normalize,
    source_identity,
)

pytestmark = [
    pytest.mark.sqlserver,
    pytest.mark.skipif(
        os.environ.get("FOCUS_CONTRACT_SQL") != "1", reason="requires the disposable replica"
    ),
]
DIR = Path(__file__).resolve().parents[2] / "fixtures/inputs/manufacturing_demo/observations"


def normalize_cut(batches, cut):
    ctx = NormalizationContext("DEMO-787", "DEMO", "787", cut)
    admitted = []
    refused = []
    for batch in batches:
        for row in batch.rows:
            try:
                fact = normalize(batch.feed, row, ctx)
            except ObservationError as exc:
                refused.append((batch.feed, *source_identity(batch.feed, row), exc.code))
            else:
                admitted.append(canonical_bytes(fact))
    return admitted, refused


@pytest.mark.parametrize("hour", [10, 13, 20])
def test_observation_producers_agree(_disposable, hour):
    cut = datetime(2026, 10, 26, hour, tzinfo=UTC)
    files = FixtureObservationReader(DIR).read_all(cut)
    sql = SqlObservationReader(_disposable).read_all(cut)
    assert len(files) == len(sql) == 8
    assert all(b.receipt.status in ("ROWS", "CERTIFIED_EMPTY") for b in files)
    assert [b.receipt for b in sql] == [b.receipt for b in files]
    assert [b.rows for b in sql] == [b.rows for b in files]
    admitted, refused = normalize_cut(sql, cut)
    assert (admitted, refused) == normalize_cut(files, cut)
    if hour == 10:
        assert not admitted and not refused
    elif hour == 13:
        assert admitted and not refused
    else:
        assert len(admitted) == 14
        assert refused == [("lifecycle_events", "INVALID-REPORT", "1", "REPORTED_NOT_VERIFIED")]
