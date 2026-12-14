"""Exercise the paired timing harness with local callbacks and no database."""

from contextvars import Context, ContextVar
from importlib import import_module
from threading import Barrier, current_thread

import pytest

join = import_module("evidence.30.parallel_sql.join")


@pytest.mark.parametrize("parallel", [False, True])
def test_context_threads_and_intervals(monkeypatch, parallel):
    caller = current_thread()
    marker = ContextVar("marker", default="clean")
    context = Context()
    context.run(marker.set, "caller")
    calls = []
    both = Barrier(2, timeout=5)
    value, proof = object(), object()

    def prepare():
        assert current_thread() is caller
        assert marker.get() == "caller"
        marker.set("prepare")
        if parallel:
            both.wait()
        calls.append("prepared")
        return value

    def write():
        assert marker.get() == "clean"
        marker.set("write")
        if parallel:
            both.wait()
        else:
            assert calls == ["prepared"]
        calls.append(current_thread())
        return proof

    # Wall [0,100], prepare [10,60], write [40,70] or [65,95].
    main_times = iter([0, 10, 60, 100] if parallel else [0, 10, 60, 65, 95, 100])
    worker_times = iter([40, 70])
    monkeypatch.setattr(
        join,
        "perf_counter_ns",
        lambda: next(main_times if current_thread() is caller else worker_times),
    )
    actual, receipt, stats = context.run(join.measure, prepare, write, parallel=parallel)
    assert actual is value and receipt is proof
    assert context.run(marker.get) == "caller"
    calls.remove("prepared")
    (writer,) = calls
    if parallel:
        assert writer is not caller and not writer.is_alive()
    else:
        assert writer is caller
    assert stats == {
        "wall_ns": 100,
        "prepare_ns": 50,
        "write_ns": 30,
        "overlap_ns": 20 if parallel else 0,
        "residual_ns": 40 if parallel else 20,
    }


@pytest.mark.parametrize("parallel", [False, True])
def test_worker_failure(parallel):
    threads = []
    failure = ValueError("write")

    def write():
        threads.append(current_thread())
        raise failure

    with pytest.raises(ValueError) as error:
        join.measure(object, write, parallel=parallel)
    assert error.value is failure
    if parallel:
        assert not threads[0].is_alive()


@pytest.mark.parametrize("fail_write", [False, True])
def test_interruption_joins_worker_and_preserves_both_errors(fail_write):
    threads = []
    both = Barrier(2, timeout=5)
    stop = KeyboardInterrupt()
    failure = RuntimeError("rollback")

    def prepare():
        both.wait()
        raise stop

    def write():
        threads.append(current_thread())
        both.wait()
        if fail_write:
            raise failure

    with pytest.raises(BaseExceptionGroup if fail_write else KeyboardInterrupt) as error:
        join.measure(prepare, write, parallel=True)
    if fail_write:
        assert error.value.exceptions == (stop, failure)
    else:
        assert error.value is stop
    assert not threads[0].is_alive()


def test_sequential_failure_skips_write():
    def prepare():
        raise RuntimeError("prepare")

    with pytest.raises(RuntimeError, match="prepare"):
        join.measure(prepare, lambda: pytest.fail("unexpected write"), parallel=False)
