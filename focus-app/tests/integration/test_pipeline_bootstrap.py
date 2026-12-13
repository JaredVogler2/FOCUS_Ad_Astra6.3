"""The pre-shift demo reset never deletes or overwrites existing user data."""

from focus.data.fixture_store import FixtureStore
from focus.demo_bootstrap import cli_bootstrap


def test_bootstrap_preserves_history_on_replay_and_rotates_on_reset(monkeypatch, tmp_path):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    initial = cli_bootstrap(["--scenario", "manufacturing_demo", "--reset"])
    assert initial["status"] == "ok" and initial["verified_datasets"] == 45
    assert not initial["backup"] and initial["imported_incumbents"] == 0
    folder = tmp_path / initial["scenario"]
    store = FixtureStore(folder)
    with store.transaction("demo") as doc:
        doc["head"] = "old"
    assert cli_bootstrap([]) == initial
    assert store.get("demo")["head"] == "old"
    backup = cli_bootstrap(["--reset"])["backup"]
    assert FixtureStore(tmp_path / backup / folder.name).get("demo") == {"head": "old"}
    assert not store.get("demo")
    (folder / "notes").write_text("keep")
    assert cli_bootstrap(["--reset"])["code"] == "UNOWNED_DEMO_RUNTIME"
    assert (folder / "notes").read_text() == "keep"


def test_bootstrap_refuses_external_storage(monkeypatch, tmp_path):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    other = tmp_path / "other"
    other.mkdir()
    (tmp_path / "manufacturing_demo").symlink_to(other, target_is_directory=True)
    assert cli_bootstrap(["--reset"])["code"] == "UNOWNED_DEMO_RUNTIME"
    assert not list(other.iterdir())
    assert cli_bootstrap(["--scenario", "../other"])["code"] == "INVALID_ARGUMENTS"
    monkeypatch.setenv("FOCUS_SQL_HOST", "127.0.0.1")
    assert cli_bootstrap(["--reset"])["code"] == "LOCAL_DEMO_REQUIRED"
    monkeypatch.setenv("FOCUS_MODE", "live")
    assert cli_bootstrap(["--reset"])["status"] == "invalid"


def test_bootstrap_malformed_input_cannot_rotate(monkeypatch, tmp_path):
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    assert cli_bootstrap([])["status"] == "ok"
    from types import SimpleNamespace

    from focus.data.datasets import FixtureDatasetReader

    monkeypatch.setattr(FixtureDatasetReader, "capture", lambda *a: SimpleNamespace(captured=False))
    assert cli_bootstrap(["--reset"])["code"] == "DEMO_INPUT_INVALID"
    assert not list(tmp_path.glob(".demo-backup-*"))


def test_demo_run_reuses_plan_and_closed_evidence(tmp_path, monkeypatch):
    from focus.demo_bootstrap import cli_run

    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    first = cli_run([])
    assert first["status"] == "ok", first.get("code")
    evidence = first["performance"]
    assert evidence["as_of"] == "2026-10-26T20:00:00Z"
    assert evidence["evaluated"] == evidence["appended"] > 0
    replay = cli_run([])
    assert replay["status"] == "ok", replay.get("code")
    for field in ("pipeline_id", "executable_plan_id", "forecast_plan_id"):
        assert first[field] and replay[field] == first[field]
    assert replay["performance"]["observation_run_id"] == evidence["observation_run_id"]
    assert replay["performance"]["unchanged"] == evidence["evaluated"]
    assert replay["performance"]["appended"] == 0


def test_closed_demo_clock_is_opt_in_and_local_only(monkeypatch, tmp_path):
    from dataclasses import replace

    import pytest

    from focus.clock import CLOSED_DEMO_CLOCK
    from focus.commands import InvalidArguments, demo_clock, serve
    from focus.config import load_settings

    settings = load_settings({"FOCUS_RUNTIME_DIR": str(tmp_path)})
    assert demo_clock(settings, False) is None
    for cfg in (
        replace(settings, mode="live"),
        replace(settings, sql_host="localhost"),
        replace(settings, scenario_id="other"),
    ):
        with pytest.raises(InvalidArguments):
            demo_clock(cfg, True)
    clocks = []

    def inspect(app, **kwargs):
        clocks.append(app.extensions["focus"].clock)

    monkeypatch.setattr("focus.web.app.serve", inspect)
    monkeypatch.setenv("FOCUS_RUNTIME_DIR", str(tmp_path))
    assert serve(["--closed-demo"])["status"] == "served"
    assert clocks == [CLOSED_DEMO_CLOCK]
