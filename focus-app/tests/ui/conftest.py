"""An isolated, signed demonstration for the shared browser checks."""

import logging
import os
import subprocess
import sys

import pytest

from tests.ui.check_workflows import app_for_demo
from tests.ui.test_shell import _serve, browser, page

__all__ = ("browser", "page")


@pytest.fixture(scope="session")
def dashboard_demo(tmp_path_factory):
    directory = tmp_path_factory.mktemp("workspace-demo")
    env = {k: v for k, v in os.environ.items() if not k.startswith("FOCUS_")}
    env.update(FOCUS_RUNTIME_DIR=str(directory), FOCUS_MODE="fixture")
    subprocess.run(
        [sys.executable, "-m", "focus.cli", "demo-run"], env=env, check=True, capture_output=True
    )
    log = logging.getLogger("werkzeug")
    level = log.level
    log.setLevel(logging.ERROR)
    try:
        yield from _serve(app_for_demo(directory))
    finally:
        log.setLevel(level)


@pytest.fixture(scope="session")
def gridiron_site(gridiron_app):
    yield from _serve(gridiron_app)
