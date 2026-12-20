"""Assign a separate private JUnit file to each pytest process in the disposable rehearsal."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config, parser, args):
    folder = Path(os.environ["SYNTHETIC_TEST_RESULTS"])
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("PRIVATE_DIRECTORY_REQUIRED")
    with NamedTemporaryFile(dir=folder, prefix="suite-", suffix=".xml", delete=False) as stream:
        args.append("--junitxml=" + stream.name)
