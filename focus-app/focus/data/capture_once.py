"""Single-use gzip preparation for explicit file-backed fixture experiments."""

from contextlib import contextmanager
from contextvars import ContextVar
from gzip import GzipFile
from io import BytesIO

from focus.data.source_values import RowHasher

current = ContextVar("fixture_capture_once", default=None)


class _Trial:
    """Keep at most the current immutable capture until its immediately following write."""

    def __init__(self):
        self.pending = None
        self.datasets = self.rows = 0

    def prepare(self, result, records):
        self.pending = None
        if not records:
            return None
        buffer = BytesIO()
        with GzipFile(fileobj=buffer, mode="wb", mtime=0, compresslevel=2) as stream:
            result.hasher = RowHasher(result.spec.projection, emit=stream.write)
            for row, issues in records:
                result.add(row, issues)
        return buffer.getvalue()

    def take(self, capture):
        pending, self.pending = self.pending, None
        # An adapter replacing even one record or receipt must encode its own rows.
        if pending is None or pending[0] is not capture:
            return None
        self.datasets += 1
        self.rows += len(capture.rows)
        return pending[1]

    def receipt(self):
        return {"datasets": self.datasets, "rows": self.rows}


@contextmanager
def trial():
    state = _Trial()
    token = current.set(state)
    try:
        yield state
    finally:
        state.pending = None
        current.reset(token)
