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
