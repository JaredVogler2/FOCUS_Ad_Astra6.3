"""Private snapshot pages are durable before any worker or display can see them."""

import os
import stat
from contextlib import nullcontext
from hashlib import sha256

import pytest

from focus.data import fixture_store as journal
from focus.data.snapshot_store import Snapshots
from focus.data.sql import SqlError
from tests.unit.test_dense_fixture_pages import SLOT, SNAPSHOT, _publish


def _hashes(store):
    return {p.name: sha256(p.read_bytes()).hexdigest() for p in store._folder(SLOT).iterdir()}


def test_files_are_identical_to_original_immutable_path(tmp_path, monkeypatch):
    original = journal.FixtureStore(tmp_path / "previous")
    with monkeypatch.context() as patch:
        patch.setattr(journal, "_staging_pages", nullcontext)
        expected = _publish(original)
    candidate = journal.FixtureStore(tmp_path / "candidate")
    assert _publish(candidate) == expected
    assert _hashes(candidate) == _hashes(original)
    Snapshots(candidate).verify(SNAPSHOT, expected)
    assert journal._private_pages.get() is None
    assert _publish(candidate) == expected
    assert _hashes(candidate) == _hashes(original)


@pytest.mark.skipif(os.name != "posix", reason="Directory fsync is POSIX specific")
def test_sync_every_file_and_directory_before_revision(tmp_path, monkeypatch):
    events = []
    fsync, write = os.fsync, journal._write

    def observe(fd):
        if journal._private_pages.get() is not None:
            mode = os.fstat(fd).st_mode
            if stat.S_ISDIR(mode):
                events.append("pages persisted")
            else:
                assert stat.S_ISREG(mode) and stat.S_IMODE(mode) == 0o600
                events.append("file flushed")
        fsync(fd)

    def writing(path, raw, *, immutable):
        if path.suffix == ".json" or path.name == "HEAD":
            assert journal._private_pages.get() is None
            events.append(path.suffix or path.name)
        write(path, raw, immutable=immutable)

    monkeypatch.setattr(os, "fsync", observe)
    monkeypatch.setattr(journal, "_write", writing)
    store = journal.FixtureStore(tmp_path)
    _publish(store)
    assert events == ["file flushed"] * 3 + ["pages persisted", ".json", "HEAD"]
    assert len(list(store._folder(SLOT).glob("*.rows"))) == 3


@pytest.mark.skipif(os.name != "posix", reason="Directory fsync is POSIX specific")
@pytest.mark.parametrize("failure", ["file", "directory", "head", "rename"])
def test_interruption_never_exposes_an_incomplete_cut(tmp_path, monkeypatch, failure):
    store = journal.FixtureStore(tmp_path)
    fsync, write = os.fsync, journal._write

    def interrupt(fd):
        if journal._private_pages.get() is not None:
            kind = "directory" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file"
            if kind == failure:
                raise OSError("simulated fsync failure")
        fsync(fd)

    def writing(path, raw, *, immutable):
        if path.name == "HEAD" and failure == "head":
            raise OSError("simulated head failure")
        write(path, raw, immutable=immutable)

    def refuse_rename(*args):
        raise OSError("simulated rename failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", interrupt)
        patch.setattr(journal, "_write", writing)
        if failure == "rename":
            patch.setattr(os, "rename", refuse_rename)
        with pytest.raises(SqlError, match="REPOSITORY_UNAVAILABLE"):
            _publish(store)
    assert journal._private_pages.get() is None
    assert not store.get(SLOT) and not store._folder(SLOT).exists()
    expected = _publish(store)
    assert store.revision_id(SLOT)[0] == 1
    Snapshots(store).verify(SNAPSHOT, expected)


def test_exclusive_create_does_not_replace_an_existing_page(tmp_path):
    path = tmp_path / "A.rows"
    with journal._staging_pages(tmp_path):
        journal._write(path, b"one", immutable=True)
        inode = path.stat().st_ino
        journal._write(path, b"one", immutable=True)
        with pytest.raises(SqlError, match="FIXTURE_CORRUPT"):
            journal._write(path, b"two", immutable=True)
        assert path.read_bytes() == b"one" and path.stat().st_ino == inode


def test_scope_is_limited_to_first_insert_page_folder(tmp_path, monkeypatch):
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    paths = []
    create = journal.NamedTemporaryFile

    def previous(*args, **kwargs):
        paths.append(kwargs["dir"])
        return create(*args, **kwargs)

    monkeypatch.setattr(journal, "NamedTemporaryFile", previous)
    with journal._staging_pages(left):
        journal._write(left / "private.rows", b"row", immutable=True)
        journal._write(right / "visible.rows", b"row", immutable=True)
        journal._write(left / "index.display", b"index", immutable=True)
        journal._write(left / "mutable.rows", b"new", immutable=False)
    journal._write(left / "late.rows", b"late", immutable=True)
    assert paths == [right, left, left, left]
