"""Local, synthetic-only transactions. One independently versioned document per scope.

A scope stores its data and idempotency indexes in the same revision. Readers
follow HEAD exactly once. A process death may leave unreferenced bytes, but they
are never interpreted as a commit. Use a local filesystem with atomic rename.
"""

from __future__ import annotations

import errno
import json
import math
import os
import stat
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from time import monotonic, sleep
from typing import Any

from focus.codec import (
    _check_strings,
    _reject_constant,
    _reject_float,
    canonical_bytes,
    encode_plain,
    require_hashes,
    strict_loads,
)
from focus.data import fixture_gzip, fixture_pages
from focus.data.connection import SqlError
from focus.data.fixture_display import FixtureDisplay, save_display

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


def _read_limited(path: Path, limit: int) -> bytes:
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_size <= limit)
    with path.open("rb") as stream:
        data = stream.read(info.st_size + 1)
    _require(len(data) == info.st_size)
    return data


def _sync(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


_private_pages = ContextVar("private_fixture_pages", default=None)


@contextmanager
def _staging_pages(folder: Path):
    """Only the unpublished first snapshot owns a private page directory."""
    token = _private_pages.set(folder)
    try:
        yield
        # All immutable page files have been flushed and checked. Persist the
        # directory entries together before creating the revision and HEAD.
        _sync(folder)
    finally:
        _private_pages.reset(token)


def _write(path: Path, raw: bytes, *, immutable: bool) -> None:
    if immutable and path.suffix == ".rows" and path.parent == _private_pages.get():
        # No reader can reach this generation until the directory rename.
        # A failed or short write aborts staging, leaving HEAD untouched.
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            _require(_read_limited(path, len(raw)) == raw)
        else:
            with os.fdopen(fd, "wb") as stream:
                _require(stream.write(raw) == len(raw))
                stream.flush()
                os.fsync(fd)
        return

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
    # State is already restricted to plain JSON by strict_loads (read) or
    # _validate (write). Avoid copying every projection into another tree.
    return encode_plain(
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


# Bound operator reads independently of the number of jobs, events or gaps.
_SOURCE_HEADER_LIMIT = 256 * 1024
_LEGACY_SOURCE_LIMIT = 1024 * 1024
SOURCE_HEADER_FIELDS = (
    "name",
    "source_object",
    "mandatory",
    "receipt_status",
    "rows",
    "freshness_hours",
    "source_timezone",
)


def _source_report(slot: str, state: Document) -> bytes:
    """Allowlist public dataset fields and aggregate codes. Exclude even the receipt text."""
    try:
        run = state["run"]
        _require(slot == "source:" + run["id"] and type(run["scope"]) is str)
        rows = []
        for name, entry in sorted(state["datasets"].items()):
            header = entry["dataset"]
            _require(header["name"] == name and header["run_id"] == run["id"])
            rows.append(
                {k: header["rows_captured" if k == "rows" else k] for k in SOURCE_HEADER_FIELDS}
            )
        gaps = dict(Counter(gap["code"] for gap in state["gaps"]))
        data = canonical_bytes(
            {"id": run["id"], "scope": run["scope"], "datasets": rows, "gap_counts": gaps}
        )
        if len(data) <= _SOURCE_HEADER_LIMIT:
            return data
    except (KeyError, TypeError, ValueError, SqlError):
        pass
    # Invalid display metadata cannot prevent durable capture or leak details.
    return b'{"invalid":true}'


def _source_index(body: bytes) -> Document:
    return {"sha": sha256(body).hexdigest(), "bytes": len(body)}


def _summary(scope: str, state: Document) -> Document | None:
    if scope.startswith("source:"):
        return _source_index(_source_report(scope, state))
    if scope.startswith("publication:"):
        return _web_summary(state)
    if scope.startswith("worker:"):
        # A bounded queue hint, never a command, authority, result or signing key.
        fields = (
            "WorkerRunId",
            "ScopeKey",
            "Role",
            "Kind",
            "Status",
            "Version",
            "CreatedAtUtc",
            "LeaseUntilUtc",
            "Attempts",
            "MaxAttempts",
        )
        return {
            **{k: state[k] for k in fields},
            "CancellationPending": state["CancelRequestedAtUtc"] is not None,
            "PipelineSchedule": state["Kind"] == "schedule"
            and state["RequestedBy"] == "pipeline"
            and state["IdempotencyKey"].startswith("pipeline:PIP-"),
        }
    return None


def _summary_key(scope):
    if scope.startswith("source:"):
        return "headers"
    return "queue" if scope.startswith("worker:") else "display"


def _pointer(scope, version, digest, summary=None):
    pointer = {"version": version, "sha": digest}
    if summary is not None:
        # Bind the non-authoritative metadata to the same atomic pointer as its data.
        # This detects damage or a scope mixup. A hash is not an attestation.
        binding = canonical_bytes([scope, version, digest, summary])
        key = _summary_key(scope)
        pointer.update({key: summary, key + "_sha": sha256(binding).hexdigest()})
    return canonical_bytes(pointer)


def _save(folder: Path, scope: str, version: int, prior: str | None, state: Document) -> None:
    raw = _revision(scope, version, prior, fixture_pages.stored(folder, scope, state))
    digest = sha256(raw).hexdigest()
    if scope.startswith("source:"):
        headers = _source_report(scope, state)
        summary = _source_index(headers)
        # Like the full document, the immutable sidecar precedes the one atomic HEAD move.
        _write(folder / (summary["sha"] + ".headers"), headers, immutable=True)
    else:
        summary = _summary(scope, state)
    projection = save_display(folder, scope, state, digest)
    if projection is not None:
        summary = dict(summary or {}, projection=projection)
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
    summary = head.get(_summary_key(scope))
    if summary is not None:
        _require(
            type(summary) is dict
            and (
                scope.startswith(("publication:", "worker:", "source:"))
                or (
                    scope.startswith(
                        (
                            "artifact:",
                            "history:",
                            "observations:",
                            "pipelines:",
                            "dispatch:",
                            "additions:",
                        )
                    )
                    and set(summary) == {"projection"}
                )
            )
        )
    _require(_pointer(scope, version, digest, summary) == raw)
    return version, digest, summary


def _source_revision(raw: bytes) -> Document:
    """Tentative tree only. _load must reproduce every byte before using it.

    A dictionary cannot reproduce duplicate keys, even when an escape spells
    one differently. Avoid Python pairs hooks for each readiness gap while
    retaining the strict reader's Unicode, number and recursion checks.
    """
    decoder = json.JSONDecoder(parse_float=_reject_float, parse_constant=_reject_constant)
    try:
        revision = decoder.decode(raw.decode("utf-8"))
        _check_strings(revision)
    except RecursionError:
        raise SqlError("FIXTURE_CORRUPT") from None
    return revision


def _load(folder: Path, scope: str) -> tuple[int, str | None, Document]:
    if not _directory(folder):
        return 0, None, {}
    try:
        version, digest, summary = _read_pointer(folder, scope)
        raw = _read(folder / f"{digest}.json")
        _require(sha256(raw).hexdigest() == digest)
        revision = _source_revision(raw) if scope.startswith("source:") else strict_loads(raw)
        _require(type(revision) is dict and type(revision["payload"]) is dict)
        data = revision["payload"]
        _require(type(data["state"]) is dict)
        previous = data["previous"]
        if version == 1:
            _require(previous is None)
        else:
            require_hashes(previous)
        # This exact comparison also rejects duplicate and aliased source keys.
        _require(raw == _revision(scope, version, previous, data["state"]))
        if summary is not None:
            original = {k: v for k, v in summary.items() if k != "projection"}
            _require(original == (_summary(scope, data["state"]) or {}))
        fixture_gzip.reference(scope, data["state"])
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


class FixtureStore(FixtureDisplay):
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

    def worker_headers(self, scope: str, role: str) -> Iterator[Document]:
        """Stream bounded hints. No snapshot, publication, or command payload reads.

        These pointers only suggest work. A separate exact read and optimistic
        claim under the writer lock check the scope, authority, bytes and version.
        """
        try:
            if not _directory(self.path):
                return
            with os.scandir(self.path) as entries:
                for entry in entries:
                    if len(entry.name) != 64 or any(c not in "0123456789abcdef" for c in entry.name):
                        continue
                    folder = Path(entry.path)
                    if not _directory(folder) or not (folder / "HEAD").exists():
                        continue
                    path = folder / "HEAD"
                    _require(stat.S_ISREG(path.lstat().st_mode))
                    with path.open("rb") as stream:
                        raw = stream.read(4097)
                    _require(len(raw) <= 4096)
                    head = strict_loads(raw)
                    _require(type(head) is dict)
                    item = head.get("queue")
                    if not item or item["ScopeKey"] != scope or item["Role"] != role:
                        continue
                    slot = "worker:" + item["WorkerRunId"]
                    _require(self._folder(slot) == folder)
                    _require(_pointer(slot, head["version"], head["sha"], item) == raw)
                    yield item
        except (KeyError, ValueError, TypeError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def source_headers(self, scope: str, run_id: str) -> Document | None:
        """Read one bounded source summary. Never follow capture or snapshot references."""
        slot = "source:" + run_id
        pointer = self._pointer_for(slot)
        if not pointer:
            return None
        version, digest, index = pointer
        folder = self._folder(slot)
        try:
            if index is None:
                # Older source revisions stored receipts and gap details inline,
                # with gzipped captures already isolated in separate slots.
                raw = _read_limited(folder / (digest + ".json"), _LEGACY_SOURCE_LIMIT)
                _require(sha256(raw).hexdigest() == digest)
                data = strict_loads(raw)["payload"]
                _require(raw == _revision(slot, version, data["previous"], data["state"]))
                body = _source_report(slot, data["state"])
            else:
                require_hashes(index["sha"])
                _require(type(index["bytes"]) is int and 0 < index["bytes"] <= _SOURCE_HEADER_LIMIT)
                body = _read_limited(folder / (index["sha"] + ".headers"), index["bytes"])
                _require({k: index[k] for k in ("sha", "bytes")} == _source_index(body))
            report = strict_loads(body)
            _require(set(report) == {"scope", "id", "datasets", "gap_counts"})
            if (report["scope"], report["id"]) != (scope, run_id):
                return None
            _require(all(set(row) == set(SOURCE_HEADER_FIELDS) for row in report["datasets"]))
            return {"datasets": report["datasets"], "gap_counts": report["gap_counts"]}
        except (KeyError, TypeError, ValueError, FileNotFoundError, RecursionError):
            raise SqlError("FIXTURE_CORRUPT") from None
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def publication_headers(self, scope: str) -> Document:
        """Read one bounded pointer per web request. Workers always use the full journal."""
        pointer = self._pointer_for("publication:" + scope)
        # Older fixtures without this projection cannot establish display readiness.
        return {k: v for k, v in (pointer[2] or {}).items() if k != "projection"} if pointer else {}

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
        """Detached metadata. Dense snapshot tables stream detached rows on each pass."""
        folder = self._folder(scope)
        try:
            if not _directory(self.path):
                return {}
            return fixture_pages.opened(folder, scope, _load(folder, scope)[2])
        except OSError:
            raise SqlError("REPOSITORY_UNAVAILABLE") from None

    def read_snapshot_gzip(self, state: Document, digest: str, max_bytes: int) -> bytes:
        """Call after checking the requested scope against this same artifact revision."""
        slot = "artifact:SNP-" + digest
        return fixture_gzip.read(self._folder(slot), slot, state, max_bytes)

    @contextmanager
    def transaction(
        self, scope: str, *, snapshot_pages=None, snapshot_payload: bytes | None = None
    ) -> Iterator[Document]:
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
                before = encode_plain(state) if version else None
                transport = fixture_gzip.reference(scope, state)
                original_scope = state.get("scope")
                state = fixture_pages.opened(folder, scope, state)
                previous = (
                    state.get("rows")
                    if isinstance(state.get("rows"), fixture_pages.SnapshotPages)
                    else None
                )
            except OSError:
                raise SqlError("REPOSITORY_UNAVAILABLE") from None
            yield state
            try:
                record = fixture_pages.stored(folder, scope, state)
                _validate(record)
                if version:
                    # Python equality treats True as 1. Preserve byte equality
                    # for updates, and avoid encoding a first insert twice.
                    if encode_plain(record) == before:
                        return
                    if transport is not None and state.get("scope") != original_scope:
                        raise SqlError("FIXTURE_INVALID_DATA")
                    fixture_gzip.check_update(folder, scope, state, transport)
                    if previous is not None:
                        previous.check_bytes()
                    _save(folder, scope, version + 1, prior, state)
                elif state:
                    # Publish a complete first generation. A missing HEAD inside
                    # an existing scope can then only indicate damage.
                    if scope.startswith("artifact:SNP-") and fixture_gzip.TAG in state:
                        raise SqlError("FIXTURE_INVALID_DATA")
                    with TemporaryDirectory(dir=self.path) as tmp:
                        if snapshot_payload is not None:
                            state = fixture_gzip.stage(Path(tmp), scope, state, snapshot_payload)
                        if snapshot_pages is not None:
                            with _staging_pages(Path(tmp)):
                                state = fixture_pages.stage(Path(tmp), scope, state, *snapshot_pages)
                        _save(Path(tmp), scope, 1, None, state)
                        os.rename(tmp, folder)
                    _sync(self.path)
            except (RecursionError, ValueError):
                raise SqlError("FIXTURE_INVALID_DATA") from None
            except OSError:
                raise SqlError("REPOSITORY_UNAVAILABLE") from None
        finally:
            os.close(fd)
