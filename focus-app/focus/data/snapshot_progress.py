"""Optional timings for an isolated SQL acquisition, independent of its sealed data."""

from contextlib import contextmanager
from contextvars import ContextVar

_observer = ContextVar("snapshot_storage_observer", default=None)


@contextmanager
def observe(callback):
    token = _observer.set(callback)
    try:
        yield
    finally:
        _observer.reset(token)


def phase(name):
    if observer := _observer.get():
        observer.phase(name)


def uploaded(size):
    if observer := _observer.get():
        observer.uploaded(size)


def table_observer(target):
    if observer := _observer.get():
        return observer.table(target)
    return None
