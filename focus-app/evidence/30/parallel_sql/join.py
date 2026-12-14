"""Measure two independent calls, including thread setup and teardown in wall time."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextvars import Context, copy_context
from time import perf_counter_ns


def _timed[T](call: Callable[[], T]) -> tuple[T, int, int]:
    start = perf_counter_ns()
    result = call()
    return result, start, perf_counter_ns()


def measure[T, P](
    prepare: Callable[[], T], write: Callable[[], P], *, parallel: bool
) -> tuple[T, P, dict[str, int]]:
    """Isolate both calls. The writer owns all its resources in either arm."""
    start = perf_counter_ns()
    if parallel:
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="gap-write") as pool:
            pending = pool.submit(Context().run, _timed, write)
            try:
                prepared = copy_context().run(_timed, prepare)
            except BaseException as failure:
                # Drain before leaving, including on interruption. Retain both errors.
                if (other := pending.exception()) is not None:
                    raise BaseExceptionGroup("Preparation and write failed", [failure, other]) from None
                raise
            written = pending.result()
    else:
        prepared = copy_context().run(_timed, prepare)
        written = Context().run(_timed, write)
    wall = perf_counter_ns() - start
    value, p0, p1 = prepared
    proof, w0, w1 = written
    overlap = max(0, min(p1, w1) - max(p0, w0))
    union = (p1 - p0) + (w1 - w0) - overlap
    stats = {
        "wall_ns": wall,
        "prepare_ns": p1 - p0,
        "write_ns": w1 - w0,
        "overlap_ns": overlap,
        "residual_ns": wall - union,
    }
    return value, proof, stats
