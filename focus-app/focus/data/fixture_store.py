"""Local, synthetic-only transactions. One independently versioned document per scope.

A scope stores its data and idempotency indexes in the same revision. Readers
follow HEAD exactly once. A process death may leave unreferenced bytes, but they
are never interpreted as a commit. Use a local filesystem with atomic rename.
"""

from __future__ import annotations

import errno
import math
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic, sleep
from typing import Any

from focus.codec import canonical_bytes, require_hashes, strict_loads
from focus.data.connection import SqlError

type Document = dict[str, Any]


def _require(ok: bool) -> None:
    if not ok:
        raise SqlError("FIXTURE_CORRUPT")


def _directory(path: Path, *, create: bool = False) -> bool:
    if create:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return False
    _require(stat.S_ISDIR(entry.st_mode) and not path.is_junction())
    return True


def _read(path: Path) -> bytes:
    _require(stat.S_ISREG(path.lstat().st_mode))
    return path.read_bytes()


def _sync(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _write(path: Path, raw: bytes, *, immutable: bool) -> None:
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as temp:
        temp.write(raw)
        temp.flush()
        os.fsync(temp.fileno())
        temp.close()
        if immutable:
            # A retry after a crash can encounter an identical unreferenced revision.
            try:
                path.hardlink_to(temp.name)
            except FileExistsError:
                _require(_read(path) == raw)
        else:
            os.replace(temp.name, path)
    _sync(path.parent)


def _revision(scope: str, version: int, prior: str | None, state: Document) -> bytes:
    return canonical_bytes(
        {
            "schema": "FixtureRevision",
            "schema_version": 1,
            "payload": {"scope": scope, "version": version, "previous": prior, "state": state},
        }
    )


def _web_summary(state: Document) -> Document:
    """Project only two unverified display headers. Never include rows or staged bytes."""
    summary = {}
    for purpose in ("EXECUTABLE", "FORECAST"):
        head = state.get("heads", {}).get(purpose)
        if not head:
            continue
        identity = head["plan_id"]
        plan = state.get("plans", {}).get(identity)
        manifest = state.get("models", {}).get(identity, {}).get("manifest")
        if (
            plan
            and manifest
            and not manifest.get("purged_at")
            and manifest.get("sha")
            and manifest["sha"] == plan.get("projection_manifest_sha")
        ):
            summary[purpose] = {k: head[k] for k in ("plan_id", "version", "accepted_at")}
    return summary


def _pointer(scope, version, digest, summary=None):
    pointer = {"version": version, "sha": digest}
    if summary is not None:
        # Bind the non-authoritative metadata to the same atomic pointer as its data.
        # This detects damage or a scope mixup. A hash is not an attestation.
        binding = canonical_bytes([scope, version, digest, summary])
        pointer.update(display=summary, display_sha=sha256(binding).hexdigest())
    return canonical_bytes(pointer)


def _save(folder: Path, scope: str, version: int, prior: str | None, state: Document) -> None:
    raw = _revision(scope, version, prior, state)
    digest = sha256(raw).hexdigest()
    summary = _web_summary(state) if scope.startswith("publication:") else None
    head = _pointer(scope, version, digest, summary)
    _require(len(head) <= 4096)
    _write(folder / f"{digest}.json", raw, immutable=True)
    _write(folder / "HEAD", head, immutable=False)


def _read_pointer(folder, scope):
    path = folder / "HEAD"
    _require(stat.S_ISREG(path.lstat().st_mode))
    with path.open("rb") as stream:
        raw = stream.read(4097)
    _require(len(raw) <= 4096)
    head = strict_loads(raw)
    _require(type(head) is dict)
    version, digest = head["version"], head["sha"]
    _require(type(version) is int and version > 0)
    require_hashes(digest)
    summary = head.get("display")
    if summary is not None:
        _require(scope.startswith("publication:") and type(summary) is dict)
    _require(_pointer(scope, version, digest, summary) == raw)
    return version, digest, summary


def _load(folder: Path, scope: str) -> tuple[int, str | None, Document]:
    if not _directory(folder):
        return 0, None, {}
    try:
        version, digest, summary = _read_pointer(folder, scope)
        raw = _read(folder / f"{digest}.json")
        _require(sha256(raw).hexdigest() == digest)
        revision = strict_loads(raw)
        _require(type(revision) is dict and type(revision["payload"]) is dict)
        data = revision["payload"]
        _require(type(data["state"]) is dict)
        previous = data["previous"]
        if version == 1:
            _require(previous is None)
        else:
            require_hashes(previous)
        _require(raw == _revision(scope, version, previous, data["state"]))
        if summary is not None:
            _require(summary == _web_summary(data["state"]))
        return version, digest, data["state"]
    except (KeyError, ValueError, FileNotFoundError):
        raise SqlError("FIXTURE_CORRUPT") from None


def _validate(value: Any) -> None:
    # Reject implicit conversions (e.g. Decimal to string or tuple to list).
    if type(value) is dict:
        for k, v in value.items():
            if type(k) is not str:
                raise SqlError("FIXTURE_INVALID_DATA")
            _validate(v)
    elif type(value) is list:
        for v in value:
            _validate(v)
    elif value is not None and type(value) not in (bool, str, int):
        raise SqlError("FIXTURE_INVALID_DATA")


def _acquire(directory: Path, timeout: float) -> int:
    """Kernel locks release on process death. Never remove a lock directory under waiters."""
    _directory(directory, create=True)
    if os.name == "nt":
        import msvcrt

        guard = directory / "writer"
        if guard.is_symlink():
            raise SqlError("FIXTURE_CORRUPT")
        fd = os.open(guard, os.O_RDWR | os.O_CREAT, 0o600)
    else:
        import fcntl

        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        until = monotonic() + timeout
        while True:
            try:
                if os.name == "nt":
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                left = until - monotonic()
                if left <= 0:
                    raise SqlError("FIXTURE_LOCK_UNAVAILABLE") from None
                sleep(min(0.01, left))
    except BaseException:
        os.close(fd)
        raise


class FixtureStore:
    """The caller supplies a trusted local scenario root. Scope names are never paths."""

    def __init__(self, path: Path, *, lock_timeout: float = 30):
        if not math.isfinite(lock_timeout) or lock_timeout < 0:
            raise ValueError("Invalid lock timeout")
        self.path = Path(path).absolute()
        self.lock_timeout = lock_timeout

    def _folder(self, scope: str) -> Path:
        if type(scope) is not str or not scope.strip():
            raise SqlError("FIXTURE_INVALID_SCOPE")
        try:
            return self.path / sha256(scope.encode("utf-8")).hexdigest()
        except UnicodeError:
            raise SqlError("FIXTURE_INVALID_SCOPE") from None

    def publication_headers(self, scope: str) -> Document:
        """Read one bounded pointer per web request. Workers always use the full journal."""
        pointer = self._pointer_for("publication:" + scope)
        # Older fixtures without this projection cannot establish display readiness.
        return (pointer[2] or {}) if pointer else {}

    def revision_id(self, scope: str) -> tuple[int, str] | None:
        """Identity of the committed generation. Validate its contents before caching."""
        pointer = self._pointer_for(scope)
        if not pointer:
            return None
        version, digest, summary = pointer
        try:
            with (self._folder(scope) / f"{digest}.json").open("rb") as stream:
                _require(file_digest(stream, "sha256").hexdigest() == digest)
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None
        return version, sha256(_pointer(scope, version, digest, summary)).hexdigest()

    def _pointer_for(self, slot):
        folder = self._folder(slot)
        try:
            if not _directory(self.path) or not _directory(folder):
                return None
            version, digest, summary = _read_pointer(folder, slot)
            _require(stat.S_ISREG((folder / f"{digest}.json").lstat().st_mode))
            return version, digest, summary
        except (KeyError, ValueError, FileNotFoundError, RecursionError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def get(self, scope: str) -> Document:
        """Read the last committed revision into a detached, mutable copy."""
        folder = self._folder(scope)
        try:
            if not _directory(self.path):
                return {}
            return _load(folder, scope)[2]
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    @contextmanager
    def transaction(self, scope: str) -> Iterator[Document]:
        """Serialize writers across processes. A body exception discards the working copy."""
        folder = self._folder(scope)
        try:
            _directory(self.path, create=True)
            fd = _acquire(folder.with_suffix(".lock"), self.lock_timeout)
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None
        try:
            try:
                version, prior, state = _load(folder, scope)
                before = canonical_bytes(state)
            except OSError:
                raise SqlError("REPOSITORY_UNAVAILABLE") from None
            yield state
            try:
                _validate(state)
                if canonical_bytes(state) == before:
                    return
                if version:
                    _save(folder, scope, version + 1, prior, state)
                else:
                    # Publish a complete first generation. A missing HEAD inside
                    # an existing scope can then only indicate damage.
                    with TemporaryDirectory(dir=self.path) as tmp:
                        _save(Path(tmp), scope, 1, None, state)
                        os.rename(tmp, folder)
                    _sync(self.path)
            except (RecursionError, ValueError):
                raise SqlError("FIXTURE_INVALID_DATA") from None
            except OSError:
                raise SqlError("REPOSITORY_UNAVAILABLE") from None
        finally:
            os.close(fd)
