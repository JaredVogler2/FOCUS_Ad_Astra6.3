"""A01/A02 imports, application construction and driver-free fixture requests."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKER = Path("tools/check_imports.py")


def run_checker(root: Path, exit_code: int) -> dict:
    result = subprocess.run(
        [sys.executable, str(CHECKER)], cwd=root, capture_output=True, timeout=40, check=False
    )
    assert result.returncode == exit_code, result.stdout
    assert result.stderr == b""
    report = json.loads(result.stdout)
    assert report["schema_version"] == 1
    assert report["command"] == "check_imports"
    assert report["targets"] == ["focus", "app", "focus.cli"]
    assert report["status"] == ("ok" if exit_code == 0 else "error")
    return report


@pytest.fixture(scope="module")
def application_report():
    return run_checker(ROOT, 0)


def test_import_is_side_effect_free(application_report):
    assert application_report["violations"] == []


def test_import_has_no_side_effects(application_report):
    assert application_report["factory_checked"] is True
    expected = {
        ".".join(
            (path.parent if path.name == "__init__.py" else path.with_suffix(""))
            .relative_to(ROOT)
            .parts
        )
        for path in (ROOT / "focus").rglob("*.py")
    }
    assert set(application_report["modules"]) == expected - {"focus"}


def test_optional_dependencies_absent():
    code = """
import sys
for name in ("pyodbc", "pymssql", "teradatasql", "ortools", "playwright", "httpx", "requests", "aiohttp"):
    sys.modules[name] = None
from focus.config import load_settings
from focus.web.app import create_app

client = create_app(load_settings({})).test_client()
assert client.get("/").status_code == 200
dashboard = client.get("/dashboard")
assert dashboard.status_code == 302 and dashboard.location == "/"
assert client.get("/api/v1/context").status_code == 200
"""
    subprocess.run([sys.executable, "-B", "-E", "-s", "-c", code], cwd=ROOT, timeout=20, check=True)


@pytest.fixture
def sample(tmp_path):
    (tmp_path / "tools").mkdir()
    shutil.copyfile(ROOT / CHECKER, tmp_path / CHECKER)
    (tmp_path / "focus").mkdir()
    (tmp_path / "focus/__init__.py").touch()
    (tmp_path / "focus/cli.py").touch()
    (tmp_path / "focus/web").mkdir()
    (tmp_path / "focus/web/__init__.py").touch()
    (tmp_path / "focus/web/app.py").write_text("def create_app(): return object()", encoding="utf-8")
    (tmp_path / "app.py").touch()
    return tmp_path


def test_checks_nested_modules_and_factory(sample):
    (sample / "focus/web/unused.py").write_text(
        "import signal\ntry:\n    signal.signal(signal.SIGINT, signal.SIG_IGN)\nexcept PermissionError:\n    pass\n",
        encoding="utf-8",
    )
    (sample / "focus/web/app.py").write_text("def create_app(): open('marker', 'w')", encoding="utf-8")
    assert run_checker(sample, 1)["violations"] == ["file_write", "signal_handler"]
    assert not (sample / "marker").exists()


def test_factory_cannot_read_runtime_or_arbitrary_files(sample):
    (sample / "outside.txt").write_text("private", encoding="utf-8")
    (sample / "focus/web/app.py").write_text("def create_app(): open('outside.txt')", encoding="utf-8")
    assert run_checker(sample, 1)["violations"] == ["external_read"]


def test_flask_and_stdlib_are_allowed(sample):
    (sample / "app.py").write_text("from flask import Flask\napp = Flask(__name__)\n", encoding="utf-8")
    assert run_checker(sample, 0)["violations"] == []
    assert not list(sample.rglob("*.pyc"))


@pytest.mark.parametrize("name", ["turtle", "flask"])
def test_local_files_cannot_impersonate_allowed_modules(sample, name):
    (sample / f"focus/{name}.py").touch()
    (sample / "app.py").write_text(
        f"import sys\nfrom focus import {name}\nsys.modules['{name}'] = {name}\n", encoding="utf-8"
    )
    assert run_checker(sample, 1)["violations"] == [f"unexpected_module:{name}"]


@pytest.mark.parametrize(
    "statement,reason",
    [
        ("open('marker', 'w').close()", "file_write"),
        ("os.open('marker', os.O_CREAT | os.O_RDWR)", "file_write"),
        ("os.mkdir('marker')", "os.mkdir"),
        ("import sqlite3; sqlite3.connect(':memory:')", "sqlite3.connect"),
        ("import socket; socket.socket().close()", "socket.__new__"),
        ("import subprocess; subprocess.run([sys.executable, '-V'])", "subprocess.Popen"),
        ("import threading; threading.Thread().start()", "thread_start"),
        ("import _thread; _thread.start_new_thread(lambda: None, ())", "thread_start"),
        ("sys.path.append('unexpected'); sys.path.pop()", "sys.path"),
        ("import other", "external_read"),
    ],
)
def test_import_attempts_are_detected_even_when_caught(sample, statement, reason):
    (sample / "other.py").touch()
    (sample / "focus/cli.py").write_text(
        f"import os, sys\ntry:\n    {statement}\nexcept Exception:\n    pass\n", encoding="utf-8"
    )
    assert run_checker(sample, 1)["violations"] == [reason]
    assert not (sample / "marker").exists()


@pytest.mark.parametrize("name", ["pyodbc", "pymssql", "teradatasql", "ortools", "playwright"])
def test_lazy_imports_are_blocked_before_module_execution(sample, name):
    (sample / f"{name}.py").write_text("open('marker', 'w').close()", encoding="utf-8")
    (sample / "focus/__init__.py").write_text(
        f"from importlib import import_module\ntry:\n    import_module('{name}')\nexcept ImportError:\n    pass\n",
        encoding="utf-8",
    )
    assert run_checker(sample, 1)["violations"] == [f"eager_import:{name}"]
    assert not (sample / "marker").exists()


def test_import_failure_does_not_expose_exception_text(sample):
    (sample / "app.py").write_text("raise RuntimeError('sensitive detail')", encoding="utf-8")
    assert run_checker(sample, 1)["violations"] == ["import_failed:app:RuntimeError"]
