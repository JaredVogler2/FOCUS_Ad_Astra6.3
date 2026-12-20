"""The experimental worker owns one app credential, one cut and no other roles."""

import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from focus.clock import FIXTURE_CLOCK
from focus.codec import strict_loads
from focus.config import Secret, load_settings
from tests.bench.test_benchmark_cycle import _stores
from tools import benchmark_session as session


@pytest.fixture
def request_data(tmp_path):
    return _stores(load_settings({}))["app"], {
        "scope": "SITE=DEMO;PROGRAM=787:test:0",
        "start": 42,
        "cutoff": FIXTURE_CLOCK.now(),
        "policy_sha": "0" * 64,  # fails before the first transaction in the real child
        "pipeline_id": "PLN-" + "3" * 64,
        "request_sha": "4" * 64,
        "runtime_dir": str(tmp_path),
        "options": {"sample": 0, "observe_board": True},
        "step": "schedule_executable",
        "through_validation": True,
    }


def _invoke(app, store, payload, timeout=15, observe=None):
    return app.call(store, "app", payload, timeout, app.home, observe or Mock())


def _child(monkeypatch, code):
    original = subprocess.Popen

    def spawn(argv, **options):
        assert argv == [sys.executable, "-B", "-m", "tools.benchmark_session"]
        assert set(options["env"]) == {"PATH", "HOME", "TMPDIR", "LANG", "FOCUS_ROLE"}
        assert options["env"]["FOCUS_ROLE"] == "app"
        assert "test-password" not in str(options)
        assert options["stderr"] == subprocess.DEVNULL
        return original([sys.executable, "-B", "-c", code], **options)

    monkeypatch.setattr(session.subprocess, "Popen", spawn)


# Exercise real pipes, framing and the worker loop with the database boundary replaced.
_STUB = """
import os
from dataclasses import replace
from focus.config import load_settings
from focus.runtime import build_services
from focus.data import snapshot_store
from tools import benchmark_cycle, benchmark_session
def services(params):
    assert params['role'] == os.environ['FOCUS_ROLE'] == 'app'
    assert params['password'].endswith('-test-password')
    settings = replace(load_settings({}), role='app', scope_key=params['scope'])
    return build_services(settings)
def worker(params, *, services):
    slot = snapshot_store._cycle.get()
    assert slot.services is services and 'password' not in params
    assert params['options'].pop('sample') == 0
    assert ('through_validation' in params) == (params['step'] != 'board_dispatch')
    slot.counts['rebuilt'] += 1
    return {'pid':os.getpid(), 'step':params['step'], 'body':'x'*90000}, []
benchmark_cycle._services, benchmark_cycle._worker = services, worker
benchmark_session._main()
"""


@pytest.mark.parametrize("board", [True, False])
def test_same_process_app_only_first_password_and_verified_step_sequence(
    tmp_path, monkeypatch, request_data, board
):
    monkeypatch.setenv("FOCUS_VERIFY_PASSWORD", "admin-test-password")
    monkeypatch.setenv("FOCUS_SQL_PASSWORD", "unrelated-test-password")
    _child(monkeypatch, _STUB)
    store, payload = request_data
    payload["options"]["observe_board"] = board
    # Exceed the default Linux pipe capacity in both directions.
    payload["options"]["padding"] = "x" * 90000
    requests = []
    exchange = session._exchange

    def capture(process, message, *args):
        requests.append(strict_loads(message))
        return exchange(process, message, *args)

    monkeypatch.setattr(session, "_exchange", capture)
    with session.AppSession(tmp_path) as app:
        assert app.process is None
        steps = ["schedule_executable"] + (["board_dispatch"] if board else []) + ["schedule_forecast"]
        for index, step in enumerate(steps):
            message = dict(payload, step=step)
            if step == "board_dispatch":
                del message["through_validation"]
            result = _invoke(app, store, message)
            assert result["data"]["pid"] == app.process.pid
            assert result["data"]["step"] == step
            assert result["reuse"]["rebuilt"] == index + 1 and result["peak_rss_mb"] > 0
            assert not result["inserts"]
            assert "test-password" not in str(result)
        assert app.process.returncode == 0
        assert app.process.stdin.closed and app.process.stdout.closed
        assert requests[0]["password"] == "app-test-password"
        assert requests[1:] == [{"step": step} for step in steps[1:]]
        with pytest.raises(ValueError, match="BENCHMARK_SESSION_INVALID"):
            _invoke(app, store, payload)
    assert not list(tmp_path.iterdir())


def test_actual_worker_rejects_policy_before_any_sql_and_exits(tmp_path, request_data):
    store, payload = request_data
    with session.AppSession(tmp_path) as app:
        result = _invoke(app, store, payload)
        assert result["error"] == "POLICY_MISMATCH"
        assert result.keys() == {"error", "peak_rss_mb"}
        assert app.process.returncode == 0
        assert app.credential is None and app.binding is None


@pytest.mark.parametrize(
    "changed",
    [
        {"sql_host": "other"},
        {"mode": "live"},
        {"sql_port": 1433},
        {"sql_database": "other"},
        {"sql_user": "sa"},
        {"sql_password": None},
        {"role": "signer"},
    ],
)
def test_refuse_non_disposable_or_other_roles_before_launch(tmp_path, request_data, changed):
    store, payload = request_data
    store.factory.settings = replace(store.factory.settings, **changed)
    with session.AppSession(tmp_path) as app:
        with pytest.raises(ValueError, match="DISPOSABLE_REPLICA_REQUIRED"):
            _invoke(app, store, payload)
        assert app.process is None


@pytest.mark.parametrize(
    "wrong",
    [
        {"step": "board_dispatch"},
        {"step": "schedule_forecast"},
        {"step": "sign_accept_executable"},
        {"through_validation": False},
        {"role": "signer"},
        {"replay": True},
        {"interrupt": True},
        {"password": "outside"},
        {"options": {"observe_board": 1}},
    ],
)
def test_unexpected_first_command_never_launches(tmp_path, request_data, wrong):
    store, payload = request_data
    with session.AppSession(tmp_path) as app:
        with pytest.raises(ValueError, match="BENCHMARK_SESSION_INVALID"):
            _invoke(app, store, payload | wrong)
        assert app.process is None


@pytest.mark.parametrize(
    "field",
    [
        "scope",
        "login",
        "password",
        "pipeline_id",
        "request_sha",
        "policy_sha",
        "cutoff",
        "start",
        "runtime_dir",
        "options",
        "step",
    ],
)
def test_context_change_terminates_waiting_worker(tmp_path, request_data, monkeypatch, field):
    _child(monkeypatch, _STUB)
    store, payload = request_data
    with session.AppSession(tmp_path) as app:
        _invoke(app, store, payload)
        payload["step"] = "board_dispatch"
        del payload["through_validation"]
        if field == "login":
            store.factory.settings = replace(store.factory.settings, sql_user="trial30_" + "e" * 32)
        elif field == "password":
            store.factory.settings = replace(store.factory.settings, sql_password=Secret("other"))
        elif field == "options":
            payload["options"]["sample"] = 1
        else:
            payload[field] = "changed"
        with pytest.raises(ValueError, match="BENCHMARK_SESSION_INVALID"):
            _invoke(app, store, payload)
        assert app.process.poll() is not None and app.process.stdout.closed


def test_early_exit_closes_waiting_app(tmp_path, monkeypatch, request_data):
    _child(monkeypatch, _STUB)
    with session.AppSession(tmp_path) as app:
        _invoke(app, *request_data)
        assert app.process.poll() is None
    assert app.process.poll() is not None


@pytest.mark.parametrize(
    "code",
    [
        "import time;time.sleep(30)",
        "import time,sys;sys.stdin.buffer.readline();time.sleep(30)",
    ],
)
def test_deadline_keeps_process_high_water_and_reaps_child(tmp_path, monkeypatch, request_data, code):
    _child(monkeypatch, code)
    store, payload = request_data
    payload["options"]["padding"] = "x" * 90000
    observed = []
    with session.AppSession(tmp_path) as app:
        with pytest.raises(ValueError, match="BENCHMARK_TIMEOUT"):
            _invoke(app, store, payload, 0.25, observed.append)
        assert app.process.poll() is not None
    if Path("/proc/self/status").exists():
        assert observed and max(observed) > 0


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("raise SystemExit(7)", "BENCHMARK_PROCESS_FAILED"),
        ("print('wrong')", "INVALID_JSON"),
        ("print('{}')", "BENCHMARK_SESSION_INVALID"),
        ("print('x'*1048577)", "BENCHMARK_SESSION_INVALID"),
        ("print('{}\\n{}')", "BENCHMARK_SESSION_INVALID"),
    ],
)
def test_bad_response_or_premature_exit_fails_closed(tmp_path, monkeypatch, request_data, code, reason):
    _child(monkeypatch, "import sys; sys.stdin.buffer.readline();" + code)
    with session.AppSession(tmp_path) as app:
        with pytest.raises(ValueError, match=reason):
            _invoke(app, *request_data)
        assert app.process.poll() is not None


def test_disposable_roles_do_not_share_temporary_files(tmp_path, monkeypatch):
    homes = []

    def spawn(argv, **kwargs):
        env = kwargs["env"]
        home = Path(env["HOME"])
        assert home.parent == tmp_path and home.is_dir() and home.name.startswith(env["FOCUS_ROLE"])
        assert str(home) == env["TMPDIR"] and home.stat().st_mode & 0o077 == 0
        homes.append(home)
        raise OSError("deliberate stop before SQL connection")

    monkeypatch.setattr(session.subprocess, "Popen", spawn)
    for cls in (session.AppSession, session.StagerSession):
        with cls(tmp_path) as child, pytest.raises(OSError):
            child._launch()
    assert len(set(homes)) == 2
