"""Persist a sealed run's snapshot and all of its projections in one transaction.

The run manifest fixes the snapshot identity before this step. It is also the
index for for_run, so fixture storage needs only one atomic artifact revision.
Source-head promotion is a separate step, after committed readback succeeds.
"""

from __future__ import annotations

from base64 import b64decode, b64encode
from collections import Counter
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from os import getpid
from threading import get_ident
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol

from focus.codec import canonical_bytes, canonical_chunks, require_hashes, strict_loads
from focus.contracts.runs import SourceRun
from focus.data import dense_snapshot, fixture_gzip, projections, snapshot_progress, sql_binary
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload, decode_gzip
from focus.data.plan_store import Plans, Projection
from focus.data.plan_store import SnapshotRepository as ArtifactRepository
from focus.data.projections import ProjectionManifest
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import require_id

if TYPE_CHECKING:
    from focus.config import Settings
    from focus.data.snapshot_builder import Snapshot
    from focus.policy import PolicySet

_REBUILD = "SNAPSHOT_REBUILD_MISMATCH"
_READBACK = "PROJECTION_READBACK_MISMATCH"
_STREAM_BYTES = 1 << 20
_SQL_CHUNK_BYTES = 1 << 20
_COUNTS = (
    "CensusAircraft",
    "CensusJobs",
    "AdmittedJobs",
    "BlockedJobs",
    "QuarantinedJobs",
    "ExcludedJobs",
)
_FIELDS = ("SourceRunId", "PolicyId", "Namespace", *_COUNTS, "ProjectionManifestSha")


@dataclass(frozen=True, slots=True)
class StoredSnapshot:
    id: str
    source_run_id: str
    policy_id: str
    namespace: str
    scope: str
    cutoff: datetime
    payload: Payload
    counts: Mapping[str, int]
    projection_manifest_sha: str

    @property
    def content_sha(self) -> str:
        return self.payload.content_sha


class SnapshotRepository(ArtifactRepository, Protocol):
    def insert_with_projections(
        self, snapshot: Snapshot, rows: Projection, manifest: ProjectionManifest
    ) -> str: ...
    def get(self, snapshot_id: str) -> StoredSnapshot | None: ...
    def get_scoped(self, scope: str, snapshot_id: str) -> StoredSnapshot: ...
    def for_run(self, run_id: str) -> StoredSnapshot | None: ...
    def projection_counts(self, snapshot_id: str) -> dict[str, int]: ...
    def verify(self, snapshot_id: str, manifest: ProjectionManifest) -> None: ...


@dataclass(frozen=True, slots=True)
class _Seal:
    run: SourceRun
    policy_id: str
    content_sha: str
    projection_sha: str
    encoding: str | None = None


def _seal(
    sources: Sources, run: str | SourceRun, *, optional: bool = False, scope: str | None = None
) -> _Seal | None:
    """Bind the run and manifest together without trusting a previous artifact read."""
    run_id = run.id if isinstance(run, SourceRun) else run
    pair = sources.read_for_seal(run_id, complete_only=optional, scope=scope)
    if pair is None:
        if optional:
            return None
        raise SqlError("SNAPSHOT_NOT_FOUND")
    if isinstance(run, SourceRun) and pair[0] != run:
        raise SqlError(_REBUILD)
    run, evidence = pair
    if run.status != "COMPLETE" or evidence.manifest is None:
        raise SqlError(_REBUILD)
    try:
        record = strict_loads(evidence.manifest)["snapshot"]
        content, projection = record["content_sha"], record["projection_manifest_sha"]
        require_hashes(content, projection)
        encoding = dense_snapshot.encoding(record)
    except (KeyError, TypeError, ValueError):
        raise SqlError(_REBUILD) from None
    return _Seal(run, evidence.policy_id, content, projection, encoding)


def _canonical_matches(body, raw: bytes) -> bool:
    """Require equality through both ends of the byte streams, including the last byte."""
    if len(raw) < _STREAM_BYTES:
        return canonical_bytes(body) == raw
    offset = 0
    with memoryview(raw) as view:
        for chunk in canonical_chunks(body):
            end = offset + len(chunk)
            if end > len(view) or view[offset:end] != chunk:
                return False
            offset = end
    return offset == len(raw)


def _validate_header(snapshot: Snapshot | StoredSnapshot, seal: _Seal, projection_sha: str) -> None:
    run = seal.run
    if (
        snapshot.id != "SNP-" + seal.content_sha
        or snapshot.payload.content_sha != seal.content_sha
        or snapshot.source_run_id != run.id
        or snapshot.policy_id != seal.policy_id
        or dense_snapshot.wire_encoding(snapshot.payload.raw) != seal.encoding
        or snapshot.namespace != run.mode
        or snapshot.scope != run.scope
        or snapshot.cutoff != run.cutoff
    ):
        raise SqlError(_REBUILD)
    if projection_sha != seal.projection_sha:
        raise SqlError(_READBACK)


def _validate(
    snapshot: Snapshot | StoredSnapshot, seal: _Seal, projection_sha: str, *, dense_batch=None
) -> dict:
    """Strictly decode untrusted bytes. The stager reuses this independent tree."""
    _validate_header(snapshot, seal, projection_sha)
    run = seal.run
    expected = {
        "schema_version": 1,
        "namespace": run.mode,
        "source_run_id": run.id,
        "policy_id": seal.policy_id,
        "cutoff_utc": strict_loads(canonical_bytes(run.cutoff)),
        "datasets": {
            ds.name: {"dataset_id": ds.id, "content_sha": ds.content_sha, "status": ds.receipt_status}
            for ds in run.datasets
        },
    }
    try:
        raw = snapshot.payload.raw
        body = dense_snapshot.document(
            raw, keep=dense_batch.keep if dense_batch else set(), batch=dense_batch
        )
        if (
            (seal.encoding is None and not _canonical_matches(body, raw))
            or type(body["schema_version"]) is not int
            or any(body[key] != val for key, val in expected.items())
        ):
            raise SqlError(_REBUILD)
        census = body["census"]
        lines, jobs = census["lines"], census["jobs"]
        if (
            type(lines) is not list
            or type(jobs) is not list
            or lines != sorted({job["line"] for job in jobs})
            or len({job["job_id"] for job in jobs}) != len(jobs)
        ):
            raise SqlError(_REBUILD)
        statuses = Counter(job["disposition"] for job in jobs)
    except (TypeError, ValueError, KeyError):
        raise SqlError(_REBUILD) from None
    _validate_counts(snapshot, len(lines), len(jobs), statuses)
    return body


def _validate_counts(snapshot, lines, jobs, statuses):
    counts = (
        lines,
        jobs,
        statuses["ADMITTED"] + statuses["VERIFIED_COMPLETE"],
        statuses["BLOCKED"],
        statuses["QUARANTINED"],
        statuses["EXCLUDED"],
    )
    if (
        sum(counts[2:]) != counts[1]
        or any(type(n) is not int for n in snapshot.counts.values())
        or snapshot.counts != dict(zip(_COUNTS, counts, strict=True))
    ):
        raise SqlError(_REBUILD)


def _validate_replay(stored: StoredSnapshot, seal: _Seal, rebuilt: Snapshot) -> None:
    """Called only after fresh source reconstruction and exact canonical comparison.

    _lineage verifies each capture against the same sealed SourceRun. Independently
    re-count the typed census used to construct the byte-identical job rows.
    """
    _validate_header(rebuilt, seal, stored.projection_manifest_sha)
    jobs = rebuilt.census.jobs.values()
    lines = rebuilt.census.lines
    if (
        stored.payload.raw != rebuilt.payload.raw
        or rebuilt.source_manifest_sha != seal.run.manifest_sha
        or not seal.run.datasets
        or tuple(sorted({job.key.line for job in jobs})) != lines
        or len({job.job_id for job in jobs}) != len(jobs)
        or stored.counts != rebuilt.counts
    ):
        raise SqlError(_REBUILD)
    statuses = Counter(rebuilt.dispositions[job.job_id] for job in jobs)
    _validate_counts(stored, len(lines), len(jobs), statuses)


def _verify_fixture(state: dict, snapshot_id: str, manifest: ProjectionManifest) -> None:
    if (
        state.get("fields", {}).get("ProjectionManifestSha") != manifest.sha256
        or state["fields"]["Namespace"] == "SCENARIO"
        or "rows" not in state
    ):
        raise SqlError(_READBACK)
    projections.verify_projections(state["rows"], snapshot_id, manifest)


_paired = ContextVar("paired_app_steps", default=None)


@dataclass(slots=True)
class _AppReplay:
    """One role invocation. No decisions or validation indexes are retained."""

    services: Any
    seal: _Seal | None = None
    snapshot: Snapshot | None = None
    compressed_sha: bytes | None = None
    validating: bool = False
    reused: bool = False
    purpose: str | None = None
    completed: bool = False
    binding: _Binding | None = None
    head: Any = None
    revisions: tuple | None = None

    def matches(self, repo, sources, settings, policies):
        svc = self.services
        return (
            settings is svc.settings
            and policies is svc.policies
            and settings.role == "app"
            and sources is svc.repositories.sources
            and repo.store is sources.store is svc.repositories.plans.store
            and repo.limit == svc.repositories.plans.limit
        )

    def recheck(self, bound, sources):
        """Reauthenticate the immutable cut and all captured rows before every reuse."""
        from focus.data.capture_journal import read_journal

        stored, seal = bound
        snapshot = self.snapshot
        _validate_header(stored, seal, stored.projection_manifest_sha)
        if seal != self.seal or snapshot.source_manifest_sha != seal.run.manifest_sha:
            raise SqlError(_REBUILD)
        _validate_replay(stored, seal, snapshot)
        # Detect source corruption even between steps. Recheck every dataset
        # and receipt, then discard the rows instead of repeating admission.
        evidence = sources.read_evidence(seal.run.id)
        manifest = strict_loads(evidence.manifest)
        if (
            evidence.policy_id != seal.policy_id
            or sha256(evidence.manifest).hexdigest() != seal.run.manifest_sha
            or manifest["code_ref"] != evidence.code_ref
            or canonical_bytes(read_journal(seal.run, sources).entries)
            != canonical_bytes(manifest["datasets"])
        ):
            raise SqlError(_REBUILD)
        cycle = _cycle.get()
        if cycle is not None and self.purpose in _USES:
            # Compare the authenticated manifest, not a worker-supplied revision.
            revision = manifest.get("admission_revision", 1)
            if (
                manifest.get("run_id") != seal.run.id
                or manifest.get("scope_key") != stored.scope
                or manifest.get("mode") != "FIXTURE"
                or manifest.get("policy_id") != seal.policy_id
                or type(manifest.get("schema_version")) is not int
                or manifest["schema_version"] != 1
                or type(revision) is not int
                or not 1 <= revision <= 10
                or not evidence.code_ref
            ):
                raise SqlError(_REBUILD)
            self.revisions = (manifest["schema_version"], revision, evidence.code_ref, seal.encoding)
            if self.binding is not None and self.revisions != self.binding.revisions:
                raise SqlError(_REBUILD)
            cycle.check_head(self, seal)
        return snapshot


_cycle = ContextVar("fixture_app_cycle", default=None)


_USES = ("EXECUTABLE", "FORECAST", "DISPATCH")


def _local_authority(services):
    """Bind a fixture read to one authorized caller, thread, connection factory and catalog."""
    cfg, repos, policies = services.settings, services.repositories, services.policies
    store = repos.sources.store
    factory = getattr(store, "factory", None)
    if (
        store is not repos.plans.store
        or cfg.role != "app"
        or cfg.mode != "fixture"
        or not cfg.scope_key
        or (factory is not None and factory.settings is not cfg)
    ):
        raise SqlError("ROLE_MISMATCH")
    return (
        getpid(),
        get_ident(),
        id(services),
        id(cfg),
        id(repos),
        id(repos.sources),
        id(repos.plans),
        id(repos.plans.store),
        id(store),
        id(factory),
        id(getattr(factory, "settings", None)),
        id(getattr(store, "catalog", None)),
        repos.plans.limit,
        cfg.mode,
        cfg.role,
        cfg.scope_key,
        id(policies),
    )


def _authority(services):
    """Local identities and public revisions only. Never cache a login or secret."""
    policies = services.policies
    return _local_authority(services) + (
        tuple(
            (id(policy), policy.policy_id, policy.revision, policy.semantic_sha, policy.content_sha)
            for policy in (policies.planning, policies.grading, policies.gridiron)
        ),
    )


@dataclass(frozen=True, slots=True)
class _Binding:
    """No services, credentials, decisions, purpose-specific indexes or verdicts."""

    authority: tuple
    seal: _Seal
    snapshot: Snapshot
    compressed_sha: bytes
    head: Any
    revisions: tuple
    permitted: tuple[str, ...] = ("DISPATCH", "FORECAST")


@dataclass(slots=True)
class _CycleReplay:
    """One authorized fixture cut. Verify that the promoted source has not moved."""

    services: Any
    pid: int
    authority: tuple
    saved: _Binding | None = None
    sid: str | None = None
    counts: dict = field(default_factory=lambda: {"rebuilt": 0, "dispatch": 0, "schedule": 0})

    def authorize(self, services):
        try:
            if (
                self.services is not services
                or self.pid != getpid()
                or self.authority != _authority(services)
                or (self.saved is not None and self.saved.authority != self.authority)
            ):
                raise SqlError("ROLE_MISMATCH")
        except BaseException:
            self.saved = None
            raise

    def check_head(self, pair, seal):
        self.authorize(pair.services)
        head = self.services.repositories.sources.head(self.services.settings.scope_key)
        if (
            head is None
            or head.run_id != seal.run.id
            or head.cutoff_utc != seal.run.cutoff
            or (pair.head is not None and head != pair.head)
            or (pair.binding is not None and pair.binding is not self.saved)
        ):
            self.saved = None
            raise SqlError("SOURCE_HEAD_MOVED")
        pair.head = head

    def bind(self, pair, sid):
        self.authorize(pair.services)
        if pair.purpose not in _USES:
            raise SqlError("ROLE_MISMATCH")
        if self.sid is not None and self.sid != sid:
            self.saved = None
            raise SqlError(_REBUILD)
        self.sid = sid
        if self.saved is not None:
            if pair.purpose not in self.saved.permitted:
                raise SqlError("ROLE_MISMATCH")
            if self.saved.snapshot.id != sid:
                raise SqlError(_REBUILD)
            pair.binding = self.saved
            pair.snapshot = self.saved.snapshot
            pair.compressed_sha = self.saved.compressed_sha
            pair.seal = self.saved.seal
            pair.head = self.saved.head

    def finish(self, pair):
        # Pipeline.run_role attests both independently leased steps committed.
        if not pair.completed or not pair.reused or pair.purpose != "EXECUTABLE":
            self.saved = None
            return
        self.check_head(pair, pair.seal)
        if (
            pair.revisions is None
            or pair.compressed_sha is None
            or pair.snapshot.id != self.sid
            or pair.snapshot.scope != self.services.settings.scope_key
            or pair.seal.policy_id != self.services.policies.planning.policy_id
        ):
            raise SqlError(_REBUILD)
        self.saved = _Binding(
            self.authority, pair.seal, pair.snapshot, pair.compressed_sha, pair.head, pair.revisions
        )
        self.counts["rebuilt"] += 1


@contextmanager
def cycle_replay(services):
    """Opt-in isolated experiment. Reauthenticate the input on every use."""
    if (
        services.settings.mode != "fixture"
        or services.settings.role != "app"
        or not services.settings.scope_key
        or _cycle.get() is not None
        or _paired.get() is not None
    ):
        raise SqlError("ROLE_MISMATCH")
    cycle = _CycleReplay(services, getpid(), _authority(services))
    token = _cycle.set(cycle)
    try:
        yield cycle
    finally:
        cycle.saved = cycle.services = None
        _cycle.reset(token)


@contextmanager
def paired_replay(services, *, purpose=None):
    """Confine a verified immutable cut to one schedule and its adjacent validation."""
    cycle = _cycle.get()
    if cycle is not None:
        cycle.authorize(services)
        if _paired.get() is not None or purpose not in ("EXECUTABLE", "FORECAST"):
            cycle.saved = None
            raise SqlError("ROLE_MISMATCH")
    if services.settings.role != "app":
        raise SqlError("ROLE_MISMATCH")
    state = _AppReplay(services, purpose=purpose)
    token = _paired.set(state)
    try:
        yield state
        if cycle is not None:
            cycle.finish(state)
    except BaseException:
        if cycle is not None:
            cycle.saved = None
        raise
    finally:
        state.snapshot = state.seal = state.compressed_sha = state.binding = None
        _paired.reset(token)


class Snapshots(Plans):
    """Keep the stage-04 artifact API while adding checked, atomic admission."""

    def insert_with_projections(
        self, snapshot: Snapshot, rows: Projection, manifest: ProjectionManifest
    ) -> str:
        if len(snapshot.payload.raw) > self.limit:
            raise SqlError("PAYLOAD_TOO_LARGE")
        sources = Sources(self.store)
        snapshot_progress.phase("seal")
        seal = _seal(sources, snapshot.source_run_id)
        snapshot_progress.phase("validate")
        _validate(snapshot, seal, manifest.sha256)
        fields = {
            "SourceRunId": snapshot.source_run_id,
            "PolicyId": snapshot.policy_id,
            "Namespace": snapshot.namespace,
            **snapshot.counts,
            "ProjectionManifestSha": manifest.sha256,
        }
        sid = snapshot.id
        store = self.store
        if isinstance(store, FixtureStore):
            slot = "artifact:" + sid
            dense = seal.encoding is not None
            raw = snapshot.payload.raw
            sidecar = len(raw) >= fixture_gzip.THRESHOLD
            options = {}
            if dense:
                options["snapshot_pages"] = (rows, manifest)
            if sidecar:
                options["snapshot_payload"] = raw
            with store.transaction(slot, **options) as state:
                if state:
                    if (
                        state["scope"] != snapshot.scope
                        or state["fields"] != fields
                        or self._fixture_raw(state, seal.content_sha) != snapshot.payload.raw
                    ):
                        raise SqlError(_REBUILD)
                    projections.verify_projections(rows, sid, manifest)
                    _verify_fixture(state, sid, manifest)
                else:
                    state.update(scope=snapshot.scope, fields=fields)
                    if not sidecar:
                        state["gzip"] = b64encode(snapshot.payload.payload_gzip).decode("ascii")
                    # Paged fixtures verify the actual temporary files before HEAD.
                    if not dense:
                        state["rows"] = projections.projection_fixture_rows(rows)
                        _verify_fixture(state, sid, manifest)
            # A small, scoped list permits fixture retention to find old projections
            # without discovering or decoding other scopes' snapshots. A missed
            # index write only retains extra data and is repaired on replay.
            with store.transaction("snapshot-index:" + snapshot.scope) as index:
                row = {"source": snapshot.source_run_id, "created": seal.run.capture_end.isoformat()}
                if index.setdefault("snapshots", {}).setdefault(sid, row) != row:
                    raise SqlError(_REBUILD)
        else:
            snapshot_progress.phase("locked_read")
            with store.transaction() as cur:
                prior = self._sql_read(cur, sid, lock=True)
                if prior:
                    if prior != (fields, snapshot.payload.raw):
                        raise SqlError(_REBUILD)
                    projections.verify_projections(rows, sid, manifest)
                    projections.verify_projections(cur, sid, manifest, store.catalog)
                else:
                    snapshot_progress.phase("gzip")
                    compressed = snapshot.payload.payload_gzip
                    snapshot_progress.phase("upload")
                    self._sql_insert(cur, sid, fields, seal.content_sha, compressed)
                    del compressed
                    snapshot_progress.phase("manifest")
                    projections.write_projections(cur, sid, rows, manifest, store.catalog)
                    snapshot_progress.phase("commit")
            if not prior:
                snapshot_progress.phase("stored")
        return sid

    def _sql_insert(
        self, cur: Any, sid: str, fields: Mapping[str, Any], content_sha: str, compressed: bytes
    ) -> None:
        """Write one immutable row on the caller's locked projection transaction."""
        if len(compressed) > 2**31 - 1:  # SQL Server varbinary(max)
            raise SqlError("PAYLOAD_TOO_LARGE")
        target = self.store.resolve("focus.Snapshot")
        insert = f"INSERT INTO {target} (SnapshotId,{','.join(_FIELDS)},ContentSha,PayloadGzip)"
        values = (sid, *(fields[k] for k in _FIELDS), content_sha)
        params = ",".join(["%s"] * len(values))
        if len(compressed) <= _SQL_CHUNK_BYTES:
            cur.execute(f"{insert} VALUES ({params},%s)", (*values, bytearray(compressed)))
            snapshot_progress.uploaded(len(compressed))
            return

        # pymssql quotes each bytearray as 0x + two hex digits per byte. Bound
        # each SQL batch, including when a slice happens to contain only ASCII.
        # The temp row is private to SqlStore's fresh connection. On any error
        # the caller rolls back and closes that connection without publishing.
        cur.execute("CREATE TABLE #SnapshotGzip (PayloadGzip varbinary(max) NOT NULL)")
        cur.execute("INSERT INTO #SnapshotGzip (PayloadGzip) VALUES (0x)")
        with memoryview(compressed) as view:
            if sql_binary.enabled():
                with sql_binary.appender(cur) as append:
                    for start in range(0, len(view), _SQL_CHUNK_BYTES):
                        append(bytes(view[start : start + _SQL_CHUNK_BYTES]))
                        snapshot_progress.uploaded(min(len(view), start + _SQL_CHUNK_BYTES))
            else:
                for start in range(0, len(view), _SQL_CHUNK_BYTES):
                    cur.execute(
                        "UPDATE #SnapshotGzip SET PayloadGzip.WRITE(%s,NULL,0)",
                        (bytearray(view[start : start + _SQL_CHUNK_BYTES]),),
                    )
                    snapshot_progress.uploaded(min(len(view), start + _SQL_CHUNK_BYTES))
        # Verify the transport separately from the sealed, uncompressed ContentSha.
        cur.execute(
            "SELECT DATALENGTH(PayloadGzip),HASHBYTES('SHA2_256',PayloadGzip) FROM #SnapshotGzip"
        )
        if (
            cur.fetchone() != (len(compressed), sha256(compressed).digest())
            or cur.fetchone() is not None
        ):
            raise SqlError(_REBUILD)
        cur.execute(f"{insert} SELECT {params},PayloadGzip FROM #SnapshotGzip", values)
        cur.execute("DROP TABLE #SnapshotGzip")

    def _sql_read(
        self, cur: Any, sid: str, *, lock: bool = False, scope_key: str | None = None, pair=None
    ) -> tuple[dict, bytes] | None:
        target = self.store.resolve("focus.Snapshot")
        if scope_key is not None:
            # Check exact equality before retrieving a large payload, even with a
            # case-insensitive SQL collation. Both records are append-only.
            runs = self.store.resolve("focus.SourceRun")
            cur.execute(
                f"SELECT r.ScopeKey FROM {target} s JOIN {runs} r ON s.SourceRunId=r.SourceRunId "
                "WHERE s.SnapshotId=%s AND r.ScopeKey=%s",
                (sid, scope_key),
            )
            header = cur.fetchone()
            if header is None or header[0] != scope_key:
                raise SqlError("SNAPSHOT_NOT_FOUND")
        hint = "WITH (UPDLOCK,HOLDLOCK)" if lock else ""
        # SQL verifies the same compressed bytes before the adjacent app step
        # can use its already authenticated uncompressed document.
        reuse = pair is not None and pair.snapshot is not None and pair.compressed_sha is not None
        payload = "HASHBYTES('SHA2_256',PayloadGzip)" if reuse else "PayloadGzip"
        cur.execute(
            f"SELECT {','.join(_FIELDS)},ContentSha,{payload} FROM {target} {hint} WHERE SnapshotId=%s",
            (sid,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        if row[-2] != sid[4:]:
            raise SqlError(_REBUILD)
        if reuse:
            if pair.snapshot.id != sid or row[-1] != pair.compressed_sha:
                raise SqlError(_REBUILD)
            return dict(zip(_FIELDS, row[:-2], strict=True)), pair.snapshot.payload.raw
        try:
            raw = decode_gzip(row[-1], row[-2], max_bytes=self.limit)
            if pair is not None:
                pair.compressed_sha = sha256(row[-1]).digest()
        except (TypeError, ValueError):
            raise SqlError(_REBUILD) from None
        return dict(zip(_FIELDS, row[:-2], strict=True)), raw

    def _fixture_raw(self, state: dict, digest: str) -> bytes:
        try:
            return self._inflate_snapshot(state, digest)
        except (KeyError, TypeError, ValueError):
            raise SqlError(_REBUILD) from None

    def _read_bound(
        self,
        sid: str,
        seal: _Seal | None = None,
        manifest: ProjectionManifest | None = None,
        *,
        scope_key: str | None = None,
        pair: _AppReplay | None = None,
    ) -> tuple[StoredSnapshot, _Seal] | None:
        """Authorize and authenticate storage. Callers must still prove canonical content."""
        require_id(sid, "SNP")
        store = self.store
        if isinstance(store, FixtureStore):
            state = store.get("artifact:" + sid)
            if not state:
                return None
            if scope_key is not None and state.get("scope") != scope_key:
                raise SqlError("SNAPSHOT_NOT_FOUND")
            if manifest is not None:
                _verify_fixture(state, sid, manifest)
            fields, raw = state["fields"], self._fixture_raw(state, sid[4:])
            if pair is not None and _cycle.get() is not None:
                ref = fixture_gzip.reference("artifact:" + sid, state)
                digest = (
                    bytes.fromhex(ref.sha)
                    if ref
                    else sha256(b64decode(state["gzip"], validate=True)).digest()
                )
                if pair.compressed_sha is not None and pair.compressed_sha != digest:
                    raise SqlError(_REBUILD)
                pair.compressed_sha = digest
            scope = state["scope"]
            del state
        else:
            with store.transaction() as cur:
                prior = self._sql_read(cur, sid, scope_key=scope_key, pair=pair)
                if prior is not None and manifest is not None:
                    projections.verify_projections(cur, sid, manifest, store.catalog)
            if prior is None:
                return None
            fields, raw = prior
        if seal is None:
            sources = Sources(store)
            seal = _seal(sources, fields["SourceRunId"])
        if scope_key is not None and seal.run.scope != scope_key:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        snapshot = StoredSnapshot(
            sid,
            fields["SourceRunId"],
            fields["PolicyId"],
            fields["Namespace"],
            scope if isinstance(store, FixtureStore) else seal.run.scope,
            seal.run.cutoff,
            Payload(raw),
            MappingProxyType({key: fields[key] for key in _COUNTS}),
            fields["ProjectionManifestSha"],
        )
        return snapshot, seal

    def _get(self, sid, seal=None, manifest=None, *, scope_key=None):
        bound = self._read_bound(sid, seal, manifest, scope_key=scope_key)
        if bound is None:
            return None
        snapshot, seal = bound
        _validate(snapshot, seal, snapshot.projection_manifest_sha)
        return snapshot

    def _replay(self, bound, sources: Sources, settings: Settings, policies: PolicySet) -> Snapshot:
        from focus.data.snapshot_builder import AdmissionError, rebuild_from_run

        stored, seal = bound
        _validate_header(stored, seal, stored.projection_manifest_sha)
        if stored.scope != settings.scope_key or stored.policy_id != policies.planning.policy_id:
            raise SqlError("SNAPSHOT_NOT_ADMITTED")
        try:
            evidence = sources.read_evidence(stored.source_run_id)
            rebuilt = rebuild_from_run(
                stored.source_run_id,
                sources,
                policies.planning,
                evidence.code_ref,
                settings=settings,
                policy_set=policies,
                expected_run=seal.run,
                expected_raw=stored.payload.raw,
            )
        except (SqlError, AdmissionError):
            # Keep storage corruption distinguishable from a failed source rebuild.
            _validate(stored, seal, stored.projection_manifest_sha)
            raise
        _validate_replay(stored, seal, rebuilt)
        return rebuilt

    def replay_scoped(
        self, scope: str, snapshot_id: str, sources: Sources, *, settings: Settings, policies: PolicySet
    ) -> Snapshot:
        """Authorize before retrieval. Only return an independently reconstructed cut."""
        if not scope or scope != settings.scope_key:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        pair = _paired.get()
        if pair is not None and (
            not pair.validating
            or not pair.matches(self, sources, settings, policies)
            or pair.snapshot is None
            or pair.snapshot.id != snapshot_id
            or pair.reused
        ):
            pair = None
        bound = self._read_bound(snapshot_id, scope_key=scope, pair=pair)
        if bound is None:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        if pair is None:
            return self._replay(bound, sources, settings, policies)
        snapshot = pair.recheck(bound, sources)
        pair.reused = True
        return snapshot

    def replay_run(
        self, scope: str, run_id: str, sources: Sources, *, settings: Settings, policies: PolicySet
    ) -> Snapshot | None:
        """Worker equivalent of for_run plus rebuild. Scope also guards the artifact read."""
        if not scope or scope != settings.scope_key:
            return None
        seal = _seal(Sources(self.store), run_id, optional=True, scope=scope)
        if seal is None:
            return None
        pair = _paired.get()
        if pair is not None and (
            pair.validating
            or pair.snapshot is not None
            or not pair.matches(self, sources, settings, policies)
        ):
            pair = None
        sid = "SNP-" + seal.content_sha
        cycle = _cycle.get()
        if cycle is not None and pair is not None:
            cycle.bind(pair, sid)
            cycle.check_head(pair, seal)
        bound = self._read_bound(sid, seal, scope_key=scope, pair=pair)
        if bound is None:
            return None
        if cycle is not None and pair is not None and pair.snapshot is not None:
            result = pair.recheck(bound, sources)
            cycle.counts["schedule"] += 1
            return result
        result = self._replay(bound, sources, settings, policies)
        if pair is not None:
            pair.snapshot, pair.seal = result, seal
        return result

    def replay_verified(
        self, run_id: str, sources: Sources, code_ref: str, *, settings: Settings, policies: PolicySet
    ) -> Snapshot | None:
        """Rebuild before checking the artifact and every projection in one revision."""
        from focus.data.snapshot_builder import rebuild_from_run

        run = Sources(self.store).read_run(run_id)
        if not settings.scope_key or run.scope != settings.scope_key:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        rebuilt = rebuild_from_run(
            run_id,
            sources,
            policies.planning,
            code_ref,
            settings=settings,
            policy_set=policies,
            expected_run=run,
        )
        manifest = projections.projection_manifest(projections.projection_rows(rebuilt))
        bound = self._read_bound(rebuilt.id, manifest=manifest, scope_key=settings.scope_key)
        if bound is None:
            return None
        stored, seal = bound
        _validate_header(stored, seal, stored.projection_manifest_sha)
        if stored.projection_manifest_sha != manifest.sha256:
            raise SqlError(_READBACK)
        if seal.run != run:
            raise SqlError(_REBUILD)
        _validate_replay(stored, seal, rebuilt)
        return rebuilt

    def get(self, snapshot_id: str) -> StoredSnapshot | None:
        return self._get(snapshot_id)

    def get_scoped(self, scope: str, snapshot_id: str) -> StoredSnapshot:
        """Check authorization and verify the sealed snapshot with one bounded inflation."""
        if not scope:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        snapshot = self._get(snapshot_id, scope_key=scope)
        if snapshot is None:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        return snapshot

    def get_verified(self, snapshot_id: str, manifest: ProjectionManifest) -> StoredSnapshot | None:
        """Verify rebuilt rows and sealed payload from the same artifact revision."""
        snapshot = self._get(snapshot_id, manifest=manifest)
        if snapshot is not None and snapshot.projection_manifest_sha != manifest.sha256:
            raise SqlError(_READBACK)
        return snapshot

    def for_run(self, run_id: str) -> StoredSnapshot | None:
        seal = _seal(Sources(self.store), run_id, optional=True)
        if seal is None:
            return None
        return self._get("SNP-" + seal.content_sha, seal)

    def projection_counts(self, snapshot_id: str) -> dict[str, int]:
        """Return nonempty table counts, including unexpected rows in deferred tables."""
        require_id(snapshot_id, "SNP")
        store = self.store
        if isinstance(store, FixtureStore):
            rows = store.get("artifact:" + snapshot_id).get("rows", {})
            return {name: len(table) for name, table in rows.items() if table}
        with store.transaction() as cur:
            counts = projections.sql_projection_counts(cur, store.catalog, snapshot_id)
        return {name: count for name, count in counts.items() if count}

    def verify(self, snapshot_id: str, manifest: ProjectionManifest) -> None:
        require_id(snapshot_id, "SNP")
        store = self.store
        if isinstance(store, FixtureStore):
            _verify_fixture(store.get("artifact:" + snapshot_id), snapshot_id, manifest)
        else:
            with store.transaction() as cur:
                projections.verify_projections(cur, snapshot_id, manifest, store.catalog)


class _DispatchReplay:
    """Private to one synchronous synthetic board. Never retain approvals or validator state."""

    def __init__(self, services):
        repos = services.repositories
        self.services, self.pid = services, getpid()
        self.owner = _local_authority(services)
        self.sources = repos.sources
        self.reader = Snapshots(repos.plans.store, max_payload_bytes=repos.plans.limit)
        self.original = self.current = None
        self.cycle = _cycle.get()

    def close(self):
        self.services = self.original = self.current = self.cycle = self.owner = None

    def read(self, services, snapshot_id, *, current=False):
        cycle = _cycle.get()
        try:
            if cycle is not self.cycle:
                raise SqlError("ROLE_MISMATCH")
            if cycle is not None:
                cycle.authorize(services)
            return self._read(services, snapshot_id, current=current)
        except BaseException as exc:
            # An isolated caller can retry a corrupt member with a cold, scoped
            # read. No snapshot, seal, hash, validation or decision survives it.
            # A board invocation still aborts and closes in _dispatch_batches.
            if cycle is self.cycle is None and isinstance(exc, SqlError) and exc.code == _REBUILD:
                self.original = self.current = None
            else:
                if cycle is not None:
                    cycle.saved = None
                if self.cycle is not None:
                    self.cycle.saved = None
                self.close()
            raise

    def _read(self, services, snapshot_id, *, current):
        if self.services is not services or self.owner != _local_authority(services):
            raise SqlError("ROLE_MISMATCH")
        cfg, policies = services.settings, services.policies
        scope = cfg.scope_key
        if not scope:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        # Keep at most the original and one newer cut. Release an obsolete
        # revision before reading another one, including on a failed load.
        pair = self.current if current else self.original
        if pair is None or pair.snapshot.id != snapshot_id:
            self.current = None
            if not current:
                self.original = None
            pair = _AppReplay(services)
        if not pair.matches(self.reader, self.sources, cfg, policies):
            raise SqlError("ROLE_MISMATCH")
        # A newer current cut always follows the ordinary independent path.
        cycle = _cycle.get()
        borrow = cycle is not None and not current and pair.snapshot is None
        if borrow:
            pair.purpose = "DISPATCH"
            cycle.bind(pair, snapshot_id)
            if pair.seal is not None:
                cycle.check_head(pair, pair.seal)
        bound = self.reader._read_bound(snapshot_id, scope_key=scope, pair=pair)
        if bound is None:
            raise SqlError("SNAPSHOT_NOT_FOUND")
        if cycle is not None and not current:
            cycle.check_head(pair, bound[1])
        if pair.snapshot is not None:
            result = pair.recheck(bound, self.sources)
            if borrow:
                cycle.counts["dispatch"] += 1
                self.original = pair
            return result
        snapshot = self.reader._replay(bound, self.sources, cfg, policies)
        pair.snapshot, pair.seal = snapshot, bound[1]
        if current:
            self.current = pair
        else:
            self.original = pair
        return snapshot
