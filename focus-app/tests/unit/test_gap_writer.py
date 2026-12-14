"""Check the handoff between manifest preparation and a pending gap transaction."""

from concurrent.futures import CancelledError
from contextvars import ContextVar
from decimal import Decimal
from threading import Event, current_thread

import pytest

from focus.data.gap_writer import pending_seal
from focus.data.source_store import ReadinessGap

RUN = "RUN-" + "a" * 64
GAP = ReadinessGap("CODE", "JOB", "INFO", "Sample")
GAPS = (GAP, ReadinessGap("OTHER", "RUN", "INFO", "Other"), GAP)
RAW = b'{"cut":"synthetic"}'
SKEW = Decimal("1.25")
SCOPE = ContextVar("scope", default=None)


class Writer:
    def __init__(self, fail_at=None):
        self.fail_at = fail_at
        self.failure = OSError("write failed")
        self.started = Event()
        self.calls = []
        self.commits = []
        self.rollbacks = []

    def write_and_seal(self, run_id, gaps, wait):
        self.calls.append((current_thread(), run_id, tuple(gaps), SCOPE.get()))
        SCOPE.set("writer")
        self.started.set()
        try:
            if self.fail_at == "insert":
                raise self.failure
            raw, skew = wait()
            if self.fail_at == "seal":
                raise self.failure
            self.commits.append((raw, skew))
        except BaseException as exc:
            self.rollbacks.append(exc)
            raise

    def check_joined(self):
        ((worker, run_id, gaps, scope),) = self.calls
        assert (run_id, gaps, scope) == (RUN, GAPS, SCOPE.get())
        assert worker is not current_thread()
        assert not worker.is_alive()

    def check_cancelled(self):
        self.check_joined()
        assert not self.commits
        (error,) = self.rollbacks
        assert isinstance(error, CancelledError)


def test_starts_during_preparation_and_commits_once_on_success():
    repo = Writer()
    token = SCOPE.set("caller")
    try:
        with pending_seal(repo, RUN, GAPS) as deliver:
            assert repo.started.wait(timeout=5)
            assert SCOPE.get() == "caller"
            deliver(RAW, SKEW)
            assert not repo.commits
        assert SCOPE.get() == "caller"
        repo.check_joined()
        assert repo.commits == [(RAW, SKEW)]
        assert not repo.rollbacks
    finally:
        SCOPE.reset(token)


@pytest.mark.parametrize("delivered", [False, True])
@pytest.mark.parametrize("error_type", [ValueError, KeyboardInterrupt])
def test_control_failure_cancels_even_after_delivery(delivered, error_type):
    repo = Writer()
    failure = error_type("preparation interrupted")
    with pytest.raises(error_type) as caught, pending_seal(repo, RUN, GAPS) as deliver:
        assert repo.started.wait(timeout=5)
        if delivered:
            deliver(RAW, SKEW)
        raise failure
    assert caught.value is failure
    repo.check_cancelled()


@pytest.mark.parametrize("deliveries", [0, 2], ids=["missing", "duplicate"])
def test_exactly_one_delivery_required(deliveries):
    repo = Writer()
    with pytest.raises(RuntimeError), pending_seal(repo, RUN, GAPS) as deliver:
        assert repo.started.wait(timeout=5)
        for _ in range(deliveries):
            deliver(RAW, SKEW)
    repo.check_cancelled()


@pytest.mark.parametrize("failure", ["insert", "seal"])
def test_worker_failure_propagates_before_return(failure):
    repo = Writer(fail_at=failure)
    with pytest.raises(OSError) as caught, pending_seal(repo, RUN, GAPS) as deliver:
        deliver(RAW, SKEW)
    assert caught.value is repo.failure
    repo.check_joined()
    assert repo.rollbacks == [repo.failure]
    assert not repo.commits


def test_control_failure_takes_precedence_over_concurrent_insert_failure():
    repo = Writer(fail_at="insert")
    failure = ValueError("snapshot rejected")
    with pytest.raises(ValueError) as caught, pending_seal(repo, RUN, GAPS):
        assert repo.started.wait(timeout=5)
        raise failure
    assert caught.value is failure
    assert caught.value.__cause__ is repo.failure
    repo.check_joined()
    assert repo.rollbacks == [repo.failure]
    assert not repo.commits
