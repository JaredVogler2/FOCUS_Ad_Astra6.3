"""Durable observation batches and receipts. Only sealing a run advances coverage.

Normalize source facts before calling this repository. Inserted events survive an
interruption before the head moves and are safe to submit again on recovery.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal, NamedTuple, Protocol

from focus.codec import Record, canonical_bytes, decode_canonical, require_hashes, strict_loads
from focus.contracts.events import LifecycleEvent
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import decode_base64
from focus.data.sql import SqlError, decode_payload, encode_payload
from focus.data.sql_store import SqlStore, require_exact_scope
from focus.ids import digest_id, require_id
from focus.timebase import as_utc

_REQUIRED = frozenset(
    (
        "lifecycle_events",
        "actual_intervals",
        "goal_amendments",
        "disruption_claims",
        "excusal_decisions",
    )
)
_FEEDS = _REQUIRED | {"defect_evidence", "attendance_evidence", "holding_evidence"}


def _stamp(dt: datetime) -> str:
    return as_utc(dt).replace(tzinfo=None).isoformat(timespec="microseconds")


def _text(value: str, width: int, *, ascii_only: bool = False) -> None:
    if (
        type(value) is not str
        or "\0" in value
        or len(value.encode("utf-16le")) > width * 2
        or (ascii_only and not value.isascii())
    ):
        raise SqlError("INVALID_OBSERVATION_TEXT")


@dataclass(frozen=True, slots=True)
class FeedReceipt(Record):
    feed: str
    status: Literal["ROWS", "CERTIFIED_EMPTY", "EMPTY_UNCERTIFIED", "FAILED", "NOT_PROBED"]
    complete: bool
    rows_seen: int
    admitted: int
    duplicates: int
    quarantined: int
    covered_through_utc: datetime | None
    content_sha: str
    reason: str | None = None

    @property
    def required(self) -> bool:
        return self.feed in _REQUIRED

    def __post_init__(self):
        Record.__post_init__(self)
        require_hashes(self.content_sha)
        if (
            self.feed not in _FEEDS
            or not 0 <= self.rows_seen < 2**31
            or min(self.admitted, self.duplicates, self.quarantined) < 0
            or self.admitted + self.duplicates + self.quarantined > self.rows_seen
            or (self.status in ("ROWS", "CERTIFIED_EMPTY") and not self.complete)
        ):
            raise SqlError("INVALID_FEED_RECEIPT")
        if self.reason is not None:
            _text(self.reason, 400)


@dataclass(frozen=True, slots=True)
class QuarantineRow(Record):
    feed: str
    source_key: str
    source_revision: str
    code: str
    detail: str

    def __post_init__(self):
        Record.__post_init__(self)
        if self.feed not in _FEEDS:
            raise SqlError("INVALID_OBSERVATION_FEED")
        _text(self.source_key, 160)
        _text(self.source_revision, 64)
        _text(self.code, 48, ascii_only=True)
        _text(self.detail, 400)


@dataclass(frozen=True, slots=True)
class ObservationRun(Record):
    scope: str
    as_of: datetime
    mode: Literal["FIXTURE", "LIVE"]
    receipts: tuple[FeedReceipt, ...]
    quarantine: tuple[QuarantineRow, ...] = ()
    graph_snapshot_id: str | None = None

    @property
    def id(self) -> str:
        return digest_id("OBR", (self.scope, self.as_of, self.mode))

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.scope, 128)
        if self.graph_snapshot_id is not None:
            require_id(self.graph_snapshot_id, "SNP")
        if len({r.feed for r in self.receipts}) != len(self.receipts):
            raise SqlError("RECEIPTS_INCOMPLETE", 51504)
        if len({(q.feed, q.source_key, q.source_revision, q.code) for q in self.quarantine}) != len(
            self.quarantine
        ):
            raise SqlError("DUPLICATE_QUARANTINE_KEY")
        # The head's canonical payload and its coverage rows agree even when
        # an upstream receipt claims a watermark later than this collection.
        capped = tuple(
            replace(r, covered_through_utc=self.as_of)
            if r.covered_through_utc and r.covered_through_utc > self.as_of
            else r
            for r in self.receipts
        )
        object.__setattr__(self, "receipts", capped)


class EventBatch(NamedTuple):
    offered: int
    inserted: int
    duplicates: int
    conflicts: tuple[tuple[str, str, str], ...]  # dedupe key, existing sha, offered sha


class ObservationRepository(Protocol):
    def record_observation_run(
        self, run: ObservationRun, expected_version: int, now: datetime
    ) -> tuple[bool, int]: ...
    def head(self, scope: str) -> tuple[int, ObservationRun] | None: ...
    def read_run(self, scope: str, run_id: str) -> ObservationRun | None: ...
    def append_events(self, scope: str, events: Mapping[str, LifecycleEvent]) -> EventBatch: ...
    def lifecycle_events(
        self, scope: str, as_of: datetime, *, after: datetime | None = None
    ) -> tuple[LifecycleEvent, ...]: ...


def _event_row(scope: str, key: str, event: LifecycleEvent) -> dict:
    _text(key, 256, ascii_only=True)
    _text(event.kind, 48, ascii_only=True)
    _text(event.source_revision, 128, ascii_only=True)
    if event.feed is not None:
        _text(event.feed, 32, ascii_only=True)
    if event.id != digest_id("EVT", (scope, key)):
        raise SqlError("EVENT_ID_MISMATCH")
    if key.startswith("commitment:") or event.kind.startswith("COMMITMENT_"):
        raise SqlError("USE_DELIVERY_OBSERVATION")
    if event.source_sequence is not None and not -(2**63) <= event.source_sequence < 2**63:
        raise SqlError("INVALID_SOURCE_SEQUENCE")
    # A later collection can see the same source revision. Its ingestion
    # clock belongs to the log row and must not change the evidence hash.
    body = strict_loads(canonical_bytes(event))
    del body["ingested_at"]
    payload = encode_payload(body)
    work = event.work
    return {
        "event_id": event.id,
        "dedupe_key": key,
        "feed": event.feed,
        "origin": event.origin,
        "event_type": event.kind,
        "line_number": work.job.line if work else None,
        "job_id": work.job.id if work else None,
        "phase_id": work.id if work else None,
        "person_id": event.person.id if event.person else None,
        "verified": event.verified,
        "effective_at_utc": _stamp(event.effective_at),
        "recorded_at_utc": _stamp(event.recorded_at),
        "observed_at_utc": _stamp(event.observed_at),
        "ingested_at_utc": _stamp(event.ingested_at),
        "source_sequence": event.source_sequence,
        "source_revision": event.source_revision,
        "supersedes_event_id": event.supersedes,
        "content_sha": payload.content_sha,
        "payload_b64": payload.payload_b64,
    }


def _append(rows: list[dict], stored: dict) -> EventBatch:
    pending = {}
    duplicates = 0
    conflicts = []
    for row in rows:
        key = row["dedupe_key"]
        if key not in stored:
            pending[row["event_id"]] = row
        elif stored[key]["content_sha"] == row["content_sha"]:
            duplicates += 1
        else:
            conflicts.append((key, stored[key]["content_sha"], row["content_sha"]))
    inserted = len(pending)
    # Resolve the whole batch, including corrections preceding their parents.
    available = {row["event_id"] for row in stored.values()}
    while pending:
        wave = [
            key
            for key, r in pending.items()
            if r["supersedes_event_id"] is None or r["supersedes_event_id"] in available
        ]
        if not wave:
            raise SqlError("SUPERSEDED_EVENT_NOT_FOUND", 51506)
        for key in wave:
            row = pending.pop(key)
            stored[row["dedupe_key"]] = row
        available.update(wave)
    return EventBatch(len(rows), inserted, duplicates, tuple(sorted(conflicts)))


class Observations:
    def __init__(self, store: FixtureStore | SqlStore):
        self.store = store

    def record_observation_run(
        self, run: ObservationRun, expected_version: int, now: datetime
    ) -> tuple[bool, int]:
        """Return (replayed, current version). Replays never move the head."""
        stamp = _stamp(now)
        if type(expected_version) is not int or not 0 <= expected_version < 2**63 - 1:
            raise SqlError("INVALID_INTEGER")
        payload = encode_payload(run)
        store = self.store
        snapshot = run.graph_snapshot_id
        if isinstance(store, SqlStore):
            proc = store.resolve("focus.usp_RecordObservationRun")
            receipts = strict_loads(canonical_bytes(run.receipts))
            for receipt, source in zip(receipts, run.receipts, strict=True):
                receipt["required"] = source.required
                if source.covered_through_utc is not None:
                    receipt["covered_through_utc"] = _stamp(source.covered_through_utc)
            with store.transaction() as cur:
                if snapshot:
                    cur.execute(
                        f"SELECT r.ScopeKey FROM {store.resolve('focus.Snapshot')} s JOIN {store.resolve('focus.SourceRun')} r "
                        "ON s.SourceRunId=r.SourceRunId WHERE s.SnapshotId=%s AND r.ScopeKey=%s",
                        (snapshot, run.scope),
                    )
                    if cur.fetchone() != (run.scope,):
                        raise SqlError("ARTIFACT_LINEAGE_MISMATCH")
                require_exact_scope(cur, store, "focus.ObservationHead", run.scope)
                cur.execute(
                    f"EXEC {proc} %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s",
                    (
                        run.id,
                        run.scope,
                        _stamp(run.as_of),
                        run.mode,
                        snapshot,
                        payload.content_sha,
                        bytearray(payload.raw),
                        canonical_bytes(receipts).decode(),
                        canonical_bytes(run.quarantine).decode(),
                        expected_version,
                        stamp,
                    ),
                )
                return cur.fetchone()
        if snapshot and store.get("artifact:" + snapshot).get("scope") != run.scope:
            raise SqlError("ARTIFACT_LINEAGE_MISMATCH")
        with store.transaction("observations:" + run.scope) as doc:
            runs = doc.setdefault("runs", {})
            version, current = doc.get("head", [0, None])
            if run.id in runs:
                if runs[run.id]["sha"] != payload.content_sha:
                    raise SqlError("REVISION_CONTENT_CONFLICT", 51501)
                return True, version
            if version != expected_version:
                raise SqlError("HEAD_MOVED", 51502)
            if current and runs[current]["as_of"] > _stamp(run.as_of):
                raise SqlError("OBSERVATION_HEAD_ONLY_MOVES_FORWARD_IN_AS_OF_TIME", 51503)
            if len(run.receipts) != len(_FEEDS):
                raise SqlError("RECEIPTS_INCOMPLETE", 51504)
            runs[run.id] = {
                "sha": payload.content_sha,
                "value": strict_loads(payload.raw),
                "as_of": _stamp(run.as_of),
                "created": stamp,
            }
            doc["head"] = [version + 1, run.id]
            return False, version + 1

    def _read(self, scope: str, run_id: str | None) -> tuple[int, ObservationRun] | None:
        store = self.store
        if isinstance(store, SqlStore):
            runs = store.resolve("focus.ObservationRun")
            with store.transaction() as cur:
                if run_id is None:
                    head = store.resolve("focus.ObservationHead")
                    cur.execute(
                        f"SELECT h.Version,r.ObservationRunId,r.Payload,r.ContentSha FROM {head} h JOIN {runs} r "
                        "ON r.ObservationRunId=h.ObservationRunId AND r.ScopeKey=h.ScopeKey "
                        "AND CONVERT(varbinary(256),r.ScopeKey)=CONVERT(varbinary(256),h.ScopeKey) "
                        "WHERE h.ScopeKey=%s AND CONVERT(varbinary(256),h.ScopeKey)=%s",
                        (scope, bytearray(scope.encode("utf-16le"))),
                    )
                else:
                    cur.execute(
                        f"SELECT 0,ObservationRunId,Payload,ContentSha FROM {runs} WHERE ScopeKey=%s AND ObservationRunId=%s "
                        "AND CONVERT(varbinary(256),ScopeKey)=%s",
                        (scope, run_id, bytearray(scope.encode("utf-16le"))),
                    )
                row = cur.fetchone()
        else:
            doc = store.get("observations:" + scope)
            version, current = doc.get("head", [0, None])
            key = run_id or current
            found = doc.get("runs", {}).get(key)
            row = (version, key, canonical_bytes(found["value"]), found["sha"]) if found else None
        if not row:
            return None
        result = decode_payload(row[2], row[3], ObservationRun)
        if result.scope != scope or result.id != row[1]:
            raise SqlError("OBSERVATION_RUN_MISMATCH")
        return row[0], result

    def head(self, scope: str) -> tuple[int, ObservationRun] | None:
        return self._read(scope, None)

    def read_run(self, scope: str, run_id: str) -> ObservationRun | None:
        require_id(run_id, "OBR")
        row = self._read(scope, run_id)
        return row[1] if row else None

    def append_events(self, scope: str, events: Mapping[str, LifecycleEvent]) -> EventBatch:
        _text(scope, 128)
        rows = [_event_row(scope, key, event) for key, event in events.items()]
        store = self.store
        if isinstance(store, SqlStore):
            proc = store.resolve("focus.usp_AppendEvents")
            with store.transaction() as cur:
                # The self-referencing FK alone does not enforce scope.
                parents = {e.supersedes for e in events.values() if e.supersedes} - {
                    e.id for e in events.values()
                }
                if parents:
                    table = store.resolve("focus.Event")
                    cur.execute(
                        f"SELECT COUNT_BIG(*) FROM {table} e JOIN OPENJSON(%s) p ON e.EventId=p.value "
                        "WHERE e.ScopeKey=%s AND CONVERT(varbinary(256),e.ScopeKey)=%s AND e.DedupeKey NOT LIKE 'commitment:%%'",
                        (
                            canonical_bytes(sorted(parents)).decode(),
                            scope,
                            bytearray(scope.encode("utf-16le")),
                        ),
                    )
                    if cur.fetchone() != (len(parents),):
                        raise SqlError("SUPERSEDED_EVENT_NOT_FOUND", 51506)
                require_exact_scope(cur, store, "focus.Event", scope, dedupe_keys=tuple(events))
                cur.execute(f"EXEC {proc} %s,%s", (scope, canonical_bytes(rows).decode()))
                offered, inserted, duplicates, count = cur.fetchone()
                conflicts = []
                if cur.nextset():
                    conflicts = cur.fetchall()
                if len(conflicts) != count or inserted + duplicates + count != offered:
                    raise SqlError("EVENT_COUNT_MISMATCH")
                return EventBatch(offered, inserted, duplicates, tuple(sorted(conflicts)))
        with store.transaction("observations:" + scope) as doc:
            return _append(rows, doc.setdefault("events", {}))

    def lifecycle_events(
        self, scope: str, as_of: datetime, *, after: datetime | None = None
    ) -> tuple[LifecycleEvent, ...]:
        """Read immutable facts known by as_of, optionally since an earlier collection."""
        through = _stamp(as_of)
        since = _stamp(after) if after is not None else None
        store = self.store
        if isinstance(store, SqlStore):
            table = store.resolve("focus.Event")
            with store.transaction() as cur:
                clause = " AND IngestedAtUtc>%s" if since else ""
                args = (scope, bytearray(scope.encode("utf-16le")), through)
                cur.execute(
                    f"SELECT Payload,ContentSha,CONVERT(varchar(27),IngestedAtUtc,126) FROM {table} "
                    "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s "
                    "AND IngestedAtUtc<=%s AND DedupeKey NOT LIKE 'commitment:%%'" + clause,
                    (*args, since) if since else args,
                )
                rows = cur.fetchall()
        else:
            rows = []
            for r in store.get("observations:" + scope).get("events", {}).values():
                stamp = r["ingested_at_utc"]
                if stamp <= through and (not since or stamp > since):
                    raw = decode_base64(r["payload_b64"], r["content_sha"], max_bytes=2**31 - 1)
                    rows.append((raw, r["content_sha"], stamp))
        result = []
        for raw, sha, stamp in rows:
            body = dict(decode_payload(raw, sha))
            body["ingested_at"] = datetime.fromisoformat(stamp).replace(tzinfo=UTC)
            result.append(decode_canonical(canonical_bytes(body), LifecycleEvent))
        return tuple(sorted(result, key=lambda e: (e.ingested_at, e.id)))
