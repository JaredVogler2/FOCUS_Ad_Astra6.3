"""Only a complete private spool can feed the synthetic SQL journal write."""

import gzip
from contextlib import nullcontext
from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.config import load_settings
from focus.data import capture_journal, datasets, source_values, sql_capture
from focus.data.datasets import REGISTRY, SqlDatasetReader
from focus.data.sourcetime import TimezonePolicy
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.policy import load_policy_set
from tests.unit.test_order_delta import A, B, C

CUT = FIXTURE_CLOCK.now()
ORDERS = REGISTRY["master_task_list"]
TZ = TimezonePolicy.from_settings(None, "America/New_York", "America/New_York")
RUN = SimpleNamespace(id=digest_id("RUN", "capture-trial"), mode="FIXTURE", cutoff=CUT)
POLICY = load_policy_set(load_settings({})).planning


def source(patch, spec, rows, *, drift=False, producer=None):
    columns = datasets._expected(spec)
    patch.setattr(datasets, "open_source_query", lambda *args: nullcontext(object()))
    patch.setattr(datasets, "describe_result", lambda cursor: columns[:-1] if drift else columns)
    patch.setattr(datasets, "landing_snapshot_transaction", lambda conn: nullcontext(conn))
    patch.setattr(datasets, "_producer", lambda *args: producer)

    def batches(cur, *, batch_size):
        assert batch_size == 5000
        for i in range(0, len(rows), 2):
            yield rows[i : i + 2]

    patch.setattr(datasets, "fetch_batches", batches)
    return SqlDatasetReader(clock=FIXTURE_CLOCK)


def store(capture, prepared=None, run=RUN):
    repo = SimpleNamespace(store=object(), put_dataset=Mock())
    capture_journal.persist(repo, run, capture, POLICY, TZ, streamed=prepared)
    return repo.put_dataset.call_args


@pytest.mark.parametrize("bound", [1, 2**20])
def test_sql_stream_matches_gzip_metadata_errors_clock_and_one_encoding(monkeypatch, bound):
    rows = [
        A | {"SHOP_ORDER_DESCRIPTION": "🛩 é,\n漢字  "},
        B | {"IS_REWORK": {"bad": [0, False]}},
        C | {"LOAD_TIMESTAMP": "2026-10-25T13:00:00.000"},
    ]
    stage = {"source_timezone": "America/New_York", "rows": 3}
    reader = source(monkeypatch, ORDERS, rows)
    full = reader.capture(ORDERS, object(), CUT, stage)
    assert full.captured and len(full.errors) == 1
    expected = store(full)
    encode = Mock(wraps=source_values.row_bytes)
    monkeypatch.setattr(source_values, "row_bytes", encode)
    with sql_capture.trial(spool_bytes=bound) as probe:
        meta, prepared = probe.capture(reader, ORDERS, object(), CUT, stage, TZ)
        assert probe.datasets == 1 and probe.rows == 3 and probe.spills == int(bound == 1)
        assert prepared.count == 3 and prepared.latest is not None
        assert meta == replace(full, rows=())
        assert prepared.compressed == capture_journal._encode(full)
        assert sha256(gzip.decompress(prepared.compressed)).hexdigest() == meta.content_sha
        assert store(meta, prepared) == expected
        assert encode.call_count == len(rows)
        with pytest.raises(SqlError, match="READBACK_INVALID"):
            store(replace(meta), prepared)
        with pytest.raises(SqlError, match="READBACK_INVALID"):
            store(meta, prepared, SimpleNamespace(mode="LIVE"))
    assert sql_capture.current.get() is None


@pytest.mark.parametrize("fault", ["uncertified", "empty", "fatal", "bad_query", "drift", "short"])
def test_sql_error_empty_and_failure_after_spill_leave_no_prepared_prefix(monkeypatch, fault):
    rows = [A, B, C]
    if fault == "fatal":
        rows[-1] = C | {"LINE_NUMBER": None}
    if fault in ("empty", "uncertified"):
        rows = []
    stage = {"status": "PUBLISHED", "rows": 0} if fault == "empty" else {}
    reader = source(monkeypatch, ORDERS, rows, drift=fault == "drift")
    if fault in ("bad_query", "short"):

        def fail(*args, **kwargs):
            yield [A, B]
            if fault == "bad_query":
                raise OSError("no raw message")
            yield [(0,)]

        monkeypatch.setattr(datasets, "fetch_batches", fail)
    control = reader.capture(ORDERS, object(), CUT, stage)
    assert control.status == {"empty": "CERTIFIED_EMPTY", "uncertified": "EMPTY_UNCERTIFIED"}.get(
        fault, "FAILED"
    )
    factory = sql_capture.SpooledTemporaryFile
    files = []

    def open_spool(**kwargs):
        files.append(factory(**kwargs))
        return files[-1]

    monkeypatch.setattr(sql_capture, "SpooledTemporaryFile", open_spool)
    with sql_capture.trial(spool_bytes=1) as probe:
        actual, prepared = probe.capture(reader, ORDERS, object(), CUT, stage, TZ)
    assert actual == control and prepared is None and files[0].closed
    assert store(actual) == store(control)
    assert not probe.datasets and not probe.rows


@pytest.mark.parametrize("wrong_count", [False, True])
def test_landing_receipt_controls_watermark_and_count(monkeypatch, wrong_count):
    from pathlib import Path

    spec = REGISTRY["shift_roster"]
    loaded = datasets.FixtureDatasetReader().capture(
        spec, Path("fixtures/inputs/manufacturing_demo"), CUT
    )
    assert loaded.rows
    entries = [dict(loaded.rows[0])]
    producer = {"rows_published": 1 + wrong_count, "covered_through_utc": CUT, "certified_empty": False}
    reader = source(monkeypatch, spec, entries, producer=producer)
    control = reader.capture(spec, object(), CUT)
    with sql_capture.trial() as probe:
        meta, prepared = probe.capture(reader, spec, object(), CUT, None, TZ)
    assert meta == replace(control, rows=())
    if wrong_count:
        assert prepared is None and meta.error_code == "RECEIPT_ROWCOUNT_MISMATCH"
    else:
        assert prepared is not None and prepared.latest == CUT
    assert store(control) == store(meta, prepared)


@pytest.mark.parametrize("bound", [True, -1, 0, 2**24 + 1])
def test_private_spool_is_bounded(bound):
    with pytest.raises(ValueError, match="INVALID_SPOOL_BOUND"), sql_capture.trial(spool_bytes=bound):
        pytest.fail("invalid bound accepted")
