"""One synthetic app worker per cut. Only the first stdin frame carries a login.

The app cannot choose another scope, pipeline, operation or role after startup.
Every later request is just a step name. The installer gates each step after
the intervening stager, signer and reader processes have completed.
"""

from __future__ import annotations

import os
import re
import selectors
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from focus.codec import canonical_bytes, strict_loads
from focus.simulation.benchmark_failures import error_code
from focus.simulation.benchmark_receipts import peak_rss_mb

_ROOT = Path(__file__).resolve().parents[1]
_LIMIT = 1 << 20
_FIELDS = {
    "scope",
    "policy_sha",
    "start",
    "cutoff",
    "options",
    "pipeline_id",
    "request_sha",
    "runtime_dir",
}


def _check(ok, code="BENCHMARK_SESSION_INVALID"):
    if not ok:
        raise ValueError(code)


def _order(base):
    _check(base.keys() == _FIELDS and type(base["options"]) is dict)
    board = base["options"].get("observe_board", False)
    _check(type(board) is bool)
    return ("schedule_executable",) + (("board_dispatch",) if board else ()) + ("schedule_forecast",)


def _line(value):
    raw = canonical_bytes(value) + b"\n"
    _check(len(raw) <= _LIMIT)
    return raw


def _read():
    raw = sys.stdin.buffer.readline(_LIMIT + 1)
    _check(raw.endswith(b"\n") and len(raw) <= _LIMIT)
    value = strict_loads(raw)
    _check(type(value) is dict)
    return value


def _respond(step, result):
    sys.stdout.buffer.write(_line({"step": step, "result": dict(result, peak_rss_mb=peak_rss_mb())}))
    sys.stdout.buffer.flush()


def _main():
    step = "schedule_executable"
    try:
        from focus.data.snapshot_store import cycle_replay
        from tools.benchmark_cycle import _services, _worker

        base = _read()
        _check(base.pop("step") == step and os.environ.get("FOCUS_ROLE") == "app")
        login = base.pop("login")
        _check(re.fullmatch("trial30_[0-9a-f]{32}", login), "DISPOSABLE_REPLICA_REQUIRED")
        password = base.pop("password")
        order = _order(base)
        base.update(login=login, role="app")
        # Keep immutable launch bytes. A worker may consume or edit its own request.
        fixed = canonical_bytes(base)
        services = _services(dict(base, step=step, password=password, through_validation=True))
        del password, base
        with cycle_replay(services) as cache:
            for index, step in enumerate(order):
                if index:
                    _check(_read() == {"step": step})
                params = dict(strict_loads(fixed), step=step)
                if step != "board_dispatch":
                    params["through_validation"] = True
                data, inserts = _worker(params, services=services)
                _respond(step, {"data": data, "inserts": inserts, "reuse": dict(cache.counts)})
    except Exception as exc:  # noqa: BLE001 - never pass exceptions, login or SQL values across the pipe
        _respond(step, {"error": error_code(exc)})


def _remaining(deadline):
    if deadline is None:
        return None
    remaining = deadline - monotonic()
    _check(remaining > 0, "BENCHMARK_TIMEOUT")
    return remaining


def _observe(process, observe):
    try:
        status = (Path("/proc") / str(process.pid) / "status").read_text(
            encoding="ascii", errors="ignore"
        )
        line = next(row for row in status.splitlines() if row.startswith("VmHWM:"))
        mb = (int(line.split()[1]) + 1023) // 1024
    except (OSError, ValueError, IndexError, StopIteration):
        return
    observe(mb)


def _exit(process, deadline):
    try:
        code = process.wait(timeout=_remaining(deadline))
    except subprocess.TimeoutExpired:
        raise ValueError("BENCHMARK_TIMEOUT") from None
    _check(code == 0, f"BENCHMARK_SIGNAL_{-code}" if code < 0 else "BENCHMARK_PROCESS_FAILED")


def _exchange(process, message, deadline, observe):
    """Bound input, output and wait time even if the child stalls before reading."""
    response = bytearray()
    pending = memoryview(message)
    with selectors.DefaultSelector() as ready:
        ready.register(process.stdin, selectors.EVENT_WRITE)
        while True:
            seconds = min(1.0, _remaining(deadline) or 1.0)
            if not ready.select(seconds):
                _observe(process, observe)
                continue
            if pending:
                try:
                    pending = pending[os.write(process.stdin.fileno(), pending) :]
                except BrokenPipeError:
                    _exit(process, deadline)
                    raise ValueError("BENCHMARK_PROCESS_FAILED") from None
                if not pending:
                    ready.unregister(process.stdin)
                    ready.register(process.stdout, selectors.EVENT_READ)
                continue
            part = os.read(process.stdout.fileno(), 65536)
            if not part:
                _exit(process, deadline)
                raise ValueError("BENCHMARK_PROCESS_FAILED")
            response.extend(part)
            _check(len(response) <= _LIMIT)
            if b"\n" in part:
                _check(part.endswith(b"\n") and part.count(b"\n") == 1)
                return strict_loads(bytes(response))


class _Session:
    """A disposable subprocess, never shared with a different cut or role."""

    def __init__(self, home: Path, *, enabled=True):
        self.enabled = enabled
        self.home = home
        self.private = None
        self.process = self.binding = self.credential = None
        self.index = 0
        self.active = False

    def __enter__(self):
        _check(not self.active and self.process is None)
        self.active = True
        return self

    def __exit__(self, *exc):
        self._close()

    def _close(self):
        self.active = False
        self.credential = self.binding = None
        process = self.process
        if process is not None and not process.stdin.closed:
            if process.poll() is None:
                process.kill()
            process.stdin.close()
            process.stdout.close()
            process.wait()
        if self.private is not None:
            self.private.cleanup()
            self.private = None

    def _launch(self):
        # Keep disposable role homes apart. The runtime directory in the
        # bound request is the only intentional publication exchange.
        self.private = TemporaryDirectory(prefix=self.role + "-", dir=self.home)
        private = self.private.name
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", self.module],
            cwd=_ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            env={
                "PATH": os.defpath,
                "HOME": private,
                "TMPDIR": private,
                "LANG": "C.UTF-8",
                "FOCUS_ROLE": self.role,
            },
        )
        self.process = process
        os.set_blocking(process.stdin.fileno(), False)

    def call(self, store, role, payload, timeout, home, observe):
        from tools.benchmark_cycle import _TARGET

        deadline = None if timeout is None else monotonic() + timeout
        succeeded = False
        try:
            _check(self.enabled is True and self.active)
            _remaining(deadline)
            bound = store.factory.settings
            _check(
                role == bound.role == self.role
                and bound.mode == "fixture"
                and (bound.sql_host, bound.sql_port, bound.sql_database) == _TARGET
                and re.fullmatch("trial30_[0-9a-f]{32}", bound.sql_user or "")
                and bound.sql_password,
                "DISPOSABLE_REPLICA_REQUIRED",
            )
            base = dict(payload)
            step = base.pop("step", None)
            order = self.sequence(base, step)
            _check(self.index < len(order) and order[self.index] == step)
            base["login"] = bound.sql_user
            binding = canonical_bytes(base)
            if self.index == 0:
                self.credential, self.binding = bound.sql_password, binding
                message = _line(dict(base, step=step, password=self.credential.reveal()))
                self._launch()
            else:
                # Secret is a masked str. Equality does not authenticate its value.
                _check(self.credential is bound.sql_password and self.binding == binding)
                message = _line({"step": step})
            reply = _exchange(self.process, message, deadline, observe)
            _check(
                type(reply) is dict and reply.get("step") == step and type(reply.get("result")) is dict
            )
            result = reply["result"]
            _check(
                result.keys() in ({"data", "inserts", "reuse", "peak_rss_mb"}, {"error", "peak_rss_mb"})
            )
            self.index += 1
            if self.index == len(order) or "error" in result:
                _exit(self.process, deadline)
                self._close()
            succeeded = True
            return result
        finally:
            if not succeeded:
                self._close()


class AppSession(_Session):
    role = "app"
    module = "tools.benchmark_session"

    @staticmethod
    def sequence(base, step):
        if step != "board_dispatch":
            _check(base.pop("through_validation", None) is True)
        return _order(base)


class StagerSession(_Session):
    role = "stager"
    module = "tools.benchmark_stager"
    steps = ("stage_readback_executable", "stage_readback_forecast")

    @classmethod
    def sequence(cls, base, step):
        _check(base.pop("through_validation", None) is False)
        cls.verify(base)
        return cls.steps

    @staticmethod
    def verify(base):
        _check(base.keys() == _FIELDS and type(base["options"]) is dict)
        _check(base["options"].get("resident_stager") is True)


if __name__ == "__main__":
    _main()
