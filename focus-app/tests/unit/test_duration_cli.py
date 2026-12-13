"""Reject malformed requests and check permissions before accessing a source run."""

import pytest

from focus.cli import main
from focus.codec import strict_loads
from focus.data import duration_cli

RUN = "RUN-" + "a" * 64


@pytest.mark.parametrize(
    ("options", "exit_code", "code"),
    [
        (["--source-run", "oops"], 2, "INVALID_ARGUMENTS"),
        (["--source-run", RUN, "--measurement", "effort"], 2, "INVALID_ARGUMENTS"),
        (["--source-run", RUN, "--policy", RUN], 2, "INVALID_ARGUMENTS"),
        (["--source-run", RUN, "--episode", " "], 2, "INVALID_ARGUMENTS"),
        (["--source-run", RUN], 3, "SOURCE_RUN_UNAVAILABLE"),
    ],
)
def test_duration_reject_before_fetch(monkeypatch, capsys, options, exit_code, code):
    monkeypatch.setenv("FOCUS_ROLE", "web")
    monkeypatch.setattr(duration_cli, "fixture_store", lambda *_: pytest.fail("unauthorized fetch"))
    assert main(["duration-stats", "--json", *options]) == exit_code
    report = strict_loads(capsys.readouterr().out.encode())
    assert report["code"] == code
    assert "groups" not in report and "run_id" not in report
