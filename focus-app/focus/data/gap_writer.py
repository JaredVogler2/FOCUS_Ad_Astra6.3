"""One transaction owned by a fresh SQL worker while a fixture snapshot is prepared."""

from concurrent.futures import CancelledError, Future, ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context

_enabled = ContextVar("gap_seal_trial", default=False)


@contextmanager
def trial():
    """Disposable measurements only. Replays retain the ordinary readback path."""
    token = _enabled.set(True)
    try:
        yield
    finally:
        _enabled.reset(token)


def enabled():
    return _enabled.get()


@contextmanager
def pending_seal(repo, run_id, gaps):
    """Never release a seal to SQL if preparation fails, even after delivery.

    Only immutable gap records and sealed manifest bytes cross the boundary.
    The worker owns the connection, including rollback, in all cases. Leave
    its context before the caller can reject, retry, store a snapshot or promote.
    """
    ready = Future()
    candidate = None

    def deliver(raw, skew):
        nonlocal candidate
        if candidate is not None:
            raise RuntimeError("DUPLICATE_SOURCE_SEAL")
        candidate = (raw, skew)

    # Copy before entering the native snapshot writer. In particular SQL
    # observers and binary transfer counters must include the worker batches.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="gap-seal") as pool:
        worker = pool.submit(copy_context().run, repo.write_and_seal, run_id, gaps, ready.result)
        try:
            yield deliver
            if candidate is None:
                raise RuntimeError("MISSING_SOURCE_SEAL")
            ready.set_result(candidate)
        except BaseException as failure:
            ready.cancel()
            try:
                worker.result()
            except CancelledError:
                pass
            except BaseException as other:
                raise failure from other
            raise
        worker.result()
