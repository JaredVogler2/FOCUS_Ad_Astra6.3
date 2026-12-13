"""Persistence, concurrency and recovery on a local temporary filesystem (D-11)."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from focus.codec import canonical_bytes, strict_loads
from focus.data.connection import SqlError
from focus.data.fixture_store import FixtureStore

ROOT = Path(__file__).resolve().parents[2]
SCOPE = "SITE=DEMO;PROGRAM=787"


def _read_head(path):
    (file,) = path.glob("*/HEAD")
    raw = file.read_bytes()
    head = strict_loads(raw)
    assert canonical_bytes(head) == raw
    body = file.parent / f"{head['sha']}.json"
    assert sha256(body.read_bytes()).hexdigest() == head["sha"]
    return head, body


def test_reopen_scoped_history_noop_and_detached_reads(tmp_path):
    base = tmp_path / "fixture"
    store = FixtureStore(base)
    assert store.get(SCOPE) == {} and not base.exists()
    with store.transaction(SCOPE) as state:
        state["index"] = {"event": [True, -1, None, "München"]}
        assert store.get(SCOPE) == {}
    state.clear()
    first, original = _read_head(base)
    raw = original.read_bytes()
    assert first["version"] == 1
    expected = {"index": {"event": [True, -1, None, "München"]}}
    assert store.get(SCOPE) == expected
    store.get(SCOPE)["index"].clear()
    reopened = FixtureStore(base)
    initial = {p: p.stat().st_mtime_ns for p in base.rglob("*") if p.is_file()}
    with reopened.transaction(SCOPE) as state:
        assert state == expected
        state.update(expected)
    assert {p: p.stat().st_mtime_ns for p in base.rglob("*") if p.is_file()} == initial
    with reopened.transaction(SCOPE) as state:
        # True == 1 in Python, but their canonical bytes are different.
        state["index"]["event"][0] = 1
    second, latest = _read_head(base)
    assert second["version"] == 2 and second["sha"] != first["sha"]
    assert original.read_bytes() == raw
    payload = strict_loads(latest.read_bytes())["payload"]
    assert payload["previous"] == first["sha"] and payload["scope"] == SCOPE
    assert type(store.get(SCOPE)["index"]["event"][0]) is int


@pytest.mark.parametrize("bad", [1.0, None, "", "   ", "\ud800"])
def test_reject_invalid_scope(tmp_path, bad):
    store = FixtureStore(tmp_path)
    with pytest.raises(SqlError, match="FIXTURE_INVALID_SCOPE"), store.transaction(bad):
        pytest.fail("Never reached")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("bad", [0.1, Decimal(2), b"x", {"bad": {0: 1}}, (1,), "\ud800"])
def test_lossy_writes_do_not_commit(tmp_path, bad):
    store = FixtureStore(tmp_path)
    with store.transaction(SCOPE) as d:
        d["good"] = 1
    with pytest.raises(SqlError, match="FIXTURE_INVALID_DATA"), store.transaction(SCOPE) as d:
        d["bad"] = [bad]
    assert store.get(SCOPE) == {"good": 1}
    assert _read_head(tmp_path)[0]["version"] == 1


def test_abort_retains_data_and_preserves_application_error(tmp_path):
    store = FixtureStore(tmp_path)
    with store.transaction(SCOPE) as d:
        d["good"] = 1
    with pytest.raises(OSError, match="application"), store.transaction(SCOPE) as d:
        d["good"] = 2
        raise OSError("application")
    assert store.get(SCOPE) == {"good": 1}
    assert _read_head(tmp_path)[0]["version"] == 1


def test_lock_timeout_and_different_scopes_are_independent(tmp_path):
    first = FixtureStore(tmp_path / "fixtures")
    second = FixtureStore(first.path, lock_timeout=0)
    other = "../../outside"
    with first.transaction(SCOPE) as state:
        state["run"] = "pending"
        assert second.get(SCOPE) == {}
        with second.transaction(other) as concurrent:
            concurrent["run"] = "other"
        with (
            pytest.raises(SqlError, match="FIXTURE_LOCK_UNAVAILABLE"),
            second.transaction(SCOPE),
        ):
            pytest.fail("Must not steal a busy lock")
    assert second.get(SCOPE) == state and first.get(other) == concurrent
    assert not (tmp_path / "outside").exists()
    assert all(len(p.parent.name) == 64 for p in first.path.glob("*/HEAD"))


def test_concurrent_writers_do_not_lose_updates(tmp_path):
    def commit(index):
        with FixtureStore(tmp_path).transaction(SCOPE) as state:
            state.setdefault("ids", []).append(index)

    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(commit, range(20)))
    assert sorted(FixtureStore(tmp_path).get(SCOPE)["ids"]) == list(range(20))
    assert _read_head(tmp_path)[0]["version"] == 20


def test_cross_process_writers_share_lock_and_never_observe_uncommitted_data(tmp_path):
    store = FixtureStore(tmp_path)
    with store.transaction(SCOPE) as state:
        state["version"] = 1
    with store.transaction(SCOPE) as state:
        state["version"] = 2
        subprocess.run(
            [
                sys.executable,
                "-c",
                """
from pathlib import Path
import sys
from focus.data.fixture_store import FixtureStore
from focus.data.connection import SqlError
store = FixtureStore(Path(sys.argv[1]),lock_timeout=0.01)
scope = sys.argv[2]
assert store.get(scope) == {"version":1}
try:
    with store.transaction(scope):
        raise AssertionError("Writer entered an active transaction")
except SqlError as exc:
    assert exc.code == "FIXTURE_LOCK_UNAVAILABLE"
""",
                str(tmp_path),
                SCOPE,
            ],
            cwd=ROOT,
            check=True,
            timeout=15,
        )
    assert store.get(SCOPE) == {"version": 2}


@pytest.mark.parametrize(
    "damage", ["missing_head", "head", "payload", "missing_payload", "revision", "path"]
)
def test_never_fall_back_to_empty_or_older_data_on_corruption(tmp_path, damage):
    store = FixtureStore(tmp_path)
    for n in (1, 2):
        with store.transaction(SCOPE) as d:
            d["verified"] = n
    head, body = _read_head(tmp_path)
    target = body.parent / "HEAD"
    if damage == "missing_head":
        target.unlink()
    elif damage == "head":
        target.write_bytes(b'{ "version": 2 }')
    elif damage == "payload":
        body.write_bytes(b"{}")
    elif damage == "missing_payload":
        body.unlink()
    elif damage == "revision":
        target.write_bytes(canonical_bytes({**head, "version": 1}))
    else:
        target.write_bytes(canonical_bytes({**head, "sha": "../outside"}))
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store.get(SCOPE)
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"), store.transaction(SCOPE):
        pytest.fail("Never reached")


def test_scope_identity_checked_even_when_the_head_and_body_match(tmp_path):
    store = FixtureStore(tmp_path)
    with store.transaction(SCOPE) as d:
        d["ok"] = 1
    _, body = _read_head(tmp_path)
    body.parent.rename(tmp_path / sha256(b"different").hexdigest())
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
        store.get("different")


@pytest.mark.skipif(os.name == "nt", reason="Creating symlinks requires a Windows developer account")
@pytest.mark.parametrize("redirect", ["scope", "lock", "revision", "head"])
def test_symlink_redirection_rejected(tmp_path, redirect):
    store = FixtureStore(tmp_path)
    with store.transaction(SCOPE) as d:
        d["ok"] = 1
    _, body = _read_head(tmp_path)
    folder = body.parent
    target = {
        "scope": folder,
        "lock": folder.with_suffix(".lock"),
        "revision": body,
        "head": folder / "HEAD",
    }[redirect]
    alternate = tmp_path / "redirect"
    target.rename(alternate)
    target.symlink_to(alternate, target_is_directory=alternate.is_dir())
    with pytest.raises(SqlError, match="FIXTURE_CORRUPT"), store.transaction(SCOPE):
        pytest.fail("Never reached")


@pytest.mark.parametrize("initial,after_replace", [(False, False), (True, False), (True, True)])
def test_process_loss_around_head_write_and_idempotent_retry(tmp_path, initial, after_replace):
    store = FixtureStore(tmp_path, lock_timeout=0)
    if initial:
        with store.transaction(SCOPE) as d:
            d["verified"] = 1
    # Simulate lost acknowledgement after the head swap, as well as death
    # between persistence of the immutable revision and publishing its head.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, sys
from pathlib import Path
from focus.data.fixture_store import FixtureStore
replace = os.replace
def terminate(source, target):
    assert target.name == 'HEAD'
    if sys.argv[3] == 'after':
        replace(source, target)
    os._exit(67)
os.replace = terminate
with FixtureStore(Path(sys.argv[1])).transaction(sys.argv[2]) as state:
    state["verified"] = 2
""",
            str(tmp_path),
            SCOPE,
            "after" if after_replace else "before",
        ],
        cwd=ROOT,
        timeout=15,
        check=False,
    )
    assert result.returncode == 67
    expected = {"verified": 2 if after_replace else 1} if initial else {}
    assert store.get(SCOPE) == expected
    with store.transaction(SCOPE) as state:
        state["verified"] = 2
    assert store.get(SCOPE) == {"verified": 2}
    assert _read_head(tmp_path)[0]["version"] == 1 + int(initial)
