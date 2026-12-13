"""Persist a sealed run's snapshot and all of its projections in one transaction.

The run manifest fixes the snapshot identity before this step. It is also the
index for for_run, so fixture storage needs only one atomic artifact revision.
Source-head promotion is a separate step, after committed readback succeeds.
"""

from __future__ import annotations

from base64 import b64encode
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Protocol

from focus.codec import canonical_bytes, canonical_chunks, require_hashes, strict_loads
from focus.contracts.runs import SourceRun
from focus.data import projections
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import Payload, decode_gzip
from focus.data.plan_store import Plans, Projection
from focus.data.plan_store import SnapshotRepository as ArtifactRepository
from focus.data.projections import ProjectionManifest
from focus.data.source_store import Sources
from focus.data.sql import SqlError
from focus.ids import require_id

if TYPE_CHECKING:
    from focus.data.snapshot_builder import Snapshot

_REBUILD = "SNAPSHOT_REBUILD_MISMATCH"
_READBACK = "PROJECTION_READBACK_MISMATCH"
_STREAM_BYTES = 1 << 20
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


def _seal(sources: Sources, run: SourceRun) -> _Seal:
    evidence = sources.read_evidence(run.id)
    if run.status != "COMPLETE" or evidence.manifest is None:
        raise SqlError(_REBUILD)
    try:
        record = strict_loads(evidence.manifest)["snapshot"]
        content, projection = record["content_sha"], record["projection_manifest_sha"]
        require_hashes(content, projection)
    except (KeyError, TypeError, ValueError):
        raise SqlError(_REBUILD) from None
    return _Seal(run, evidence.policy_id, content, projection)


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


def _validate(snapshot: Snapshot | StoredSnapshot, seal: _Seal, projection_sha: str) -> dict:
    """Check header, canonical payload and sealed capture. Reuse the decoded tree on readback."""
    run = seal.run
    if (
        snapshot.id != "SNP-" + seal.content_sha
        or snapshot.payload.content_sha != seal.content_sha
        or snapshot.source_run_id != run.id
        or snapshot.policy_id != seal.policy_id
        or snapshot.namespace != run.mode
        or snapshot.scope != run.scope
        or snapshot.cutoff != run.cutoff
    ):
        raise SqlError(_REBUILD)
    if projection_sha != seal.projection_sha:
        raise SqlError(_READBACK)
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
        body = strict_loads(raw)
        if (
            not _canonical_matches(body, raw)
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
        counts = (
            len(lines),
            len(jobs),
            statuses["ADMITTED"] + statuses["VERIFIED_COMPLETE"],
            statuses["BLOCKED"],
            statuses["QUARANTINED"],
            statuses["EXCLUDED"],
        )
    except (TypeError, ValueError, KeyError):
        raise SqlError(_REBUILD) from None
    if (
        sum(counts[2:]) != counts[1]
        or any(type(n) is not int for n in snapshot.counts.values())
        or snapshot.counts != dict(zip(_COUNTS, counts, strict=True))
    ):
        raise SqlError(_REBUILD)
    return body


def _verify_fixture(state: dict, snapshot_id: str, manifest: ProjectionManifest) -> None:
    if (
        state.get("fields", {}).get("ProjectionManifestSha") != manifest.sha256
        or state["fields"]["Namespace"] == "SCENARIO"
        or "rows" not in state
    ):
        raise SqlError(_READBACK)
    projections.verify_projections(state["rows"], snapshot_id, manifest)


class Snapshots(Plans):
    """Keep the stage-04 artifact API while adding checked, atomic admission."""

    def insert_with_projections(
        self, snapshot: Snapshot, rows: Projection, manifest: ProjectionManifest
    ) -> str:
        if len(snapshot.payload.raw) > self.limit:
            raise SqlError("PAYLOAD_TOO_LARGE")
        sources = Sources(self.store)
        seal = _seal(sources, sources.read_run(snapshot.source_run_id))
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
            with store.transaction("artifact:" + sid) as state:
                if state:
                    if (
                        state["scope"] != snapshot.scope
                        or state["fields"] != fields
                        or self._fixture_raw(state, seal.content_sha) != snapshot.payload.raw
                    ):
                        raise SqlError(_REBUILD)
                    projections.verify_projections(rows, sid, manifest)
                else:
                    state.update(
                        scope=snapshot.scope,
                        fields=fields,
                        gzip=b64encode(snapshot.payload.payload_gzip).decode("ascii"),
                        rows=projections.projection_fixture_rows(rows),
                    )
                _verify_fixture(state, sid, manifest)
            # A small, scoped list permits fixture retention to find old projections
            # without discovering or decoding other scopes' snapshots. A missed
            # index write only retains extra data and is repaired on replay.
            with store.transaction("snapshot-index:" + snapshot.scope) as index:
                row = {"source": snapshot.source_run_id, "created": seal.run.capture_end.isoformat()}
                if index.setdefault("snapshots", {}).setdefault(sid, row) != row:
                    raise SqlError(_REBUILD)
        else:
            with store.transaction() as cur:
                prior = self._sql_read(cur, sid, lock=True)
                if prior:
                    if prior != (fields, snapshot.payload.raw):
                        raise SqlError(_REBUILD)
                    projections.verify_projections(rows, sid, manifest)
                    projections.verify_projections(cur, sid, manifest, store.catalog)
                else:
                    target = store.resolve("focus.Snapshot")
                    values = (
                        sid,
                        *(fields[k] for k in _FIELDS),
                        seal.content_sha,
                        bytearray(snapshot.payload.payload_gzip),
                    )
                    cur.execute(
                        f"INSERT INTO {target} (SnapshotId,{','.join(_FIELDS)},ContentSha,PayloadGzip) "
                        f"VALUES ({','.join(['%s'] * len(values))})",
                        values,
                    )
                    projections.write_projections(cur, sid, rows, manifest, store.catalog)
        return sid

    def _sql_read(
        self, cur: Any, sid: str, *, lock: bool = False, scope_key: str | None = None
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
        cur.execute(
            f"SELECT {','.join(_FIELDS)},ContentSha,PayloadGzip FROM {target} {hint} WHERE SnapshotId=%s",
            (sid,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        if row[-2] != sid[4:]:
            raise SqlError(_REBUILD)
        try:
            raw = decode_gzip(row[-1], row[-2], max_bytes=self.limit)
        except (TypeError, ValueError):
            raise SqlError(_REBUILD) from None
        return dict(zip(_FIELDS, row[:-2], strict=True)), raw

    def _fixture_raw(self, state: dict, digest: str) -> bytes:
        try:
            return self._inflate(state, digest)
        except (KeyError, TypeError, ValueError):
            raise SqlError(_REBUILD) from None

    def _get(
        self,
        sid: str,
        seal: _Seal | None = None,
        manifest: ProjectionManifest | None = None,
        *,
        scope_key: str | None = None,
    ) -> StoredSnapshot | None:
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
            scope = state["scope"]
            del state
        else:
            with store.transaction() as cur:
                prior = self._sql_read(cur, sid, scope_key=scope_key)
                if prior is not None and manifest is not None:
                    projections.verify_projections(cur, sid, manifest, store.catalog)
            if prior is None:
                return None
            fields, raw = prior
        if seal is None:
            sources = Sources(store)
            seal = _seal(sources, sources.read_run(fields["SourceRunId"]))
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
        _validate(snapshot, seal, snapshot.projection_manifest_sha)
        return snapshot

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
        sources = Sources(self.store)
        run = sources.read_run(run_id)
        if run.status != "COMPLETE":
            return None
        seal = _seal(sources, run)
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
