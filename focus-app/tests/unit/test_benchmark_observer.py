"""Exercise worker cleanup without starting a subprocess or relying on Linux procfs."""

from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import MagicMock, Mock, call, patch

import pytest

from focus.simulation import benchmark


@pytest.fixture
def child():
    worker = MagicMock(pid=123, returncode=0)
    worker.__enter__.return_value = worker
    worker.communicate.side_effect = [TimeoutExpired("worker", 1), (b"response", None)]
    with patch.object(benchmark.subprocess, "Popen", return_value=worker):
        yield worker


@pytest.mark.parametrize("error", [ValueError, OSError, IndexError, RuntimeError])
def test_observer_failure_aborts_and_reaps_live_worker(child, tmp_path, error):
    child.poll.return_value = None
    failure = error("observer refused sample")
    observe = Mock(side_effect=failure)
    with (
        patch.object(Path, "read_text", return_value="Name: worker\nVmHWM: 2049 kB\n"),
        pytest.raises(error) as caught,
    ):
        benchmark._child({"size": 1}, tmp_path, None, observe)
    assert caught.value is failure
    observe.assert_called_once_with(3)
    assert child.method_calls == [
        call.communicate(input=b'{"size":1}', timeout=1),
        call.poll(),
        call.kill(),
        call.communicate(),
    ]


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (FileNotFoundError(), []),
        ("Name: worker\n", []),
        ("VmHWM:\n", []),
        ("VmHWM: ? kB\n", []),
        ("VmHWM: 0 kB\n", [0]),
        ("VmHWM: 2048 kB\n", [2]),
    ],
)
def test_optional_samples_and_single_stdin_write(child, tmp_path, sample, expected):
    child.poll.return_value = 0
    observed = []
    with patch.object(Path, "read_text", side_effect=[sample]):
        result = benchmark._child({"size": 1}, tmp_path, None, observed.append)
    assert result == (0, b"response")
    assert observed == expected
    assert child.communicate.call_args_list == [
        call(input=b'{"size":1}', timeout=1),
        call(input=None, timeout=1),
    ]
    child.kill.assert_not_called()
