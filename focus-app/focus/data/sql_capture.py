"""Opt-in, one-pass SQL fixture capture. No loaded rows escape the private sink."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from gzip import GzipFile
from tempfile import SpooledTemporaryFile

from focus.data.datasets import CaptureResult, _check_issues
from focus.data.freshness import _RowClock
from focus.data.source_values import RowHasher
from focus.data.sql import SqlError

current = ContextVar("sql_capture_trial", default=None)


@dataclass(frozen=True, slots=True)
class _Prepared:
    capture: CaptureResult
    count: int
    latest: datetime | None
    compressed: bytes = field(repr=False)


class _Sink:
    rows = ()

    def __init__(self, spec, receipt, tz, emit):
        self.count = 0
        self.errors = []
        self.spec = spec
        self.clock = _RowClock(spec, receipt, tz)
        self.hasher = RowHasher(spec.projection, emit=emit)

    def add(self, row, issues):
        _check_issues(self.spec, self.errors, issues, self.count)
        self.hasher.add(row)
        self.clock.add(row)
        self.count += 1


@dataclass(slots=True)
class _Trial:
    spool_bytes: int
    datasets: int = 0
    rows: int = 0
    compressed_bytes: int = 0
    spills: int = 0

    def capture(self, reader, spec, conn, cutoff, stage_entry, tz):
        sink = None
        with SpooledTemporaryFile(max_size=self.spool_bytes, mode="w+b") as output:
            with GzipFile(filename="", fileobj=output, mode="wb", mtime=0, compresslevel=2) as gzip:

                def prepare(source, receipt):
                    nonlocal sink
                    sink = _Sink(source, receipt, tz, gzip.write)
                    return sink

                capture = reader._capture(spec, conn, cutoff, stage_entry, sink=prepare)
            if capture.status != "ROWS":
                # Failed and empty captures never retain a partially compressed prefix.
                return capture, None
            size = output.tell()
            if sink is None or not sink.count or size > 2**31 - 1:
                raise SqlError("DATASET_READBACK_INVALID")
            output.seek(0)
            compressed = output.read()
            if len(compressed) != size:
                raise SqlError("DATASET_READBACK_INVALID")
            self.rows += sink.count
            self.datasets += 1
            self.spills += int(size > self.spool_bytes)
            self.compressed_bytes += size
            return capture, _Prepared(capture, sink.count, sink.clock.latest, compressed)


@contextmanager
def trial(*, spool_bytes=1 << 20):
    """Only capture_all may discard the rows. Derived datasets load the verified journal."""
    if type(spool_bytes) is not int or not 1 <= spool_bytes <= 16 << 20:
        raise ValueError("INVALID_SPOOL_BOUND")
    state = _Trial(spool_bytes)
    token = current.set(state)
    try:
        yield state
    finally:
        current.reset(token)
