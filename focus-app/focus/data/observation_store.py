"""Durable observation batches and receipts. Only sealing a run advances coverage.

Normalize source facts before calling this repository. Inserted events survive an
interruption before the head moves and are safe to submit again on recovery.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, NamedTuple, Protocol

from focus.codec import canonical_bytes, strict_loads
from focus.contracts.events import (
    _FEEDS,
    ActualIntervalFact,
    AttendanceEvidenceFact,
    DefectEvidenceFact,
    DisruptionClaim,
    ExcusalDecision,
    FeedReceipt,
    GoalAmendmentFact,
    HoldingEvidenceFact,
    LifecycleEvent,
    ObservationRun,
    QuarantineRow,
)
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError, decode_payload, encode_payload
from focus.data.sql_store import SqlStore, require_exact_scope
from focus.ids import digest_id, require_id
from focus.timebase import as_utc

__all__ = [
    "EventBatch",
    "FeedReceipt",
    "ObservationHistory",
    "ObservationRepository",
    "ObservationRun",
    "Observations",
    "QuarantineRow",
]

if TYPE_CHECKING:
    from focus.contracts.sequence import SequenceViolation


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
class ObservationHistory:
    events: tuple[LifecycleEvent, ...] = ()
    intervals: tuple[ActualIntervalFact, ...] = ()
    defects: tuple[DefectEvidenceFact, ...] = ()
    attendance: tuple[AttendanceEvidenceFact, ...] = ()
    holdings: tuple[HoldingEvidenceFact, ...] = ()
    amendments: tuple[GoalAmendmentFact, ...] = ()
    claims: tuple[DisruptionClaim, ...] = ()
    decisions: tuple[ExcusalDecision, ...] = ()
    violations: tuple[SequenceViolation, ...] = ()


class EventBatch(NamedTuple):
    offered: int
    inserted: int
    duplicates: int
    conflicts: tuple[
        tuple[str, str, str], ...
    ]  # dedupe key (legacy append_events) or fact ID, existing sha, offered sha


class ObservationRepository(Protocol):
    def history(
        self, scope: str, as_of: datetime, *, after: datetime | None = None, areas=None
    ) -> ObservationHistory: ...
    def append(self, scope: str, facts, *, goal=None, expected_version=None) -> EventBatch: ...
    def review_queue(
        self, scope: str, as_of: datetime | None = None
    ) -> tuple[DisruptionClaim, ...]: ...

    def reports(self, scope: str, as_of: datetime) -> tuple[LifecycleEvent, ...]: ...
    def coverage(self, scope: str) -> dict[str, bool]: ...
    def review_page(
        self, scope: str, as_of: datetime | None = None, *, limit: int = 100
    ) -> tuple[tuple[DisruptionClaim, ...], int]: ...
    def reports_page(
        self, scope: str, as_of: datetime, *, limit: int = 100
    ) -> tuple[tuple[LifecycleEvent, ...], int]: ...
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
    job = work.job if work else event.job
    return {
        "event_id": event.id,
        "dedupe_key": key,
        "feed": event.feed,
        "origin": event.origin,
        "event_type": event.kind,
        "line_number": job.line if job else None,
        "job_id": job.id if job else None,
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

    def history(
        self, scope: str, as_of: datetime, *, after: datetime | None = None, areas=None
    ) -> ObservationHistory:
        from focus.data.sql_observations import history

        return history(self.store, scope, as_of, after=after, select=areas)

    def append(self, scope: str, facts, *, goal=None, expected_version=None) -> EventBatch:
        """Append one fact type. Conflicts identify fact IDs, never row offsets."""
        from focus.data.sql_observations import append

        return append(self, scope, facts, goal, expected_version)

    def review_queue(self, scope: str, as_of: datetime | None = None) -> tuple[DisruptionClaim, ...]:
        from focus.data.sql_observations import review_queue

        return review_queue(self.store, scope, as_of)

    def reports(self, scope: str, as_of: datetime) -> tuple[LifecycleEvent, ...]:
        """Only floor-reported blockers. These are not verified completion records."""
        from focus.data.sql_observations import history

        return history(self.store, scope, as_of, select=("events",), blockers=True).events

    def review_page(
        self, scope: str, as_of: datetime | None = None, *, limit: int = 100
    ) -> tuple[tuple[DisruptionClaim, ...], int]:
        from focus.data.sql_observations import queue_page

        return queue_page(self, scope, as_of, limit, reports=False)

    def reports_page(
        self, scope: str, as_of: datetime, *, limit: int = 100
    ) -> tuple[tuple[LifecycleEvent, ...], int]:
        from focus.data.sql_observations import queue_page

        return queue_page(self, scope, as_of, limit, reports=True)

    def coverage(self, scope: str):
        from focus.data.sql_observations import coverage

        return coverage(self, scope)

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
        key = "observations:" + run.id
        message = {"observation_run_id": run.id, "as_of": run.as_of, "content_sha": payload.content_sha}
        topic = "observations.collected"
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
                # Enqueue on the same outer transaction. A failed receipt or CAS
                # rolls back this row as well. The head remains the last write.
                event = encode_payload(message)
                table = store.resolve("focus.Outbox")
                cur.execute(
                    f"INSERT {table}(ScopeKey,DedupeKey,Topic,ContentSha,Payload) "
                    "SELECT %s,%s,%s,%s,%s WHERE NOT EXISTS "
                    f"(SELECT 1 FROM {table} WITH (UPDLOCK,HOLDLOCK) WHERE ScopeKey=%s AND DedupeKey=%s)",
                    (run.scope, key, topic, event.content_sha, bytearray(event.raw), run.scope, key),
                )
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
            from focus.data.runtime_store import _fixture_event

            _fixture_event(doc, key, topic, message)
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

    def latest_at(self, scope: str, as_of: datetime) -> ObservationRun | None:
        """Read a committed receipt. A later head cannot grade an earlier shift replay."""
        instant = _stamp(as_of)
        if isinstance(self.store, SqlStore):
            table = self.store.resolve("focus.ObservationRun")
            with self.store.transaction() as cur:
                cur.execute(
                    f"SELECT TOP (1) ObservationRunId FROM {table} WHERE ScopeKey=%s "
                    "AND CONVERT(varbinary(256), ScopeKey)=%s AND AsOfUtc<=%s "
                    "ORDER BY AsOfUtc DESC,ObservationRunId DESC",
                    (scope, bytearray(scope.encode("utf-16le")), instant),
                )
                row = cur.fetchone()
            key = row[0] if row else None
        else:
            runs = self.store.get("observations:" + scope).get("runs", {})
            _, key = max(
                ((r["as_of"], k) for k, r in runs.items() if r["as_of"] <= instant),
                default=(None, None),
            )
        run = self.read_run(scope, key) if key else None
        if run and run.as_of > as_of:
            raise SqlError("OBSERVATION_RUN_MISMATCH")
        return run

    def append_events(self, scope: str, events: Mapping[str, LifecycleEvent]) -> EventBatch:
        _text(scope, 128)
        rows = [_event_row(scope, key, event) for key, event in events.items()]
        return self._append_event_rows(scope, rows)

    def _append_event_rows(self, scope, rows):
        store = self.store
        if isinstance(store, SqlStore):
            proc = store.resolve("focus.usp_AppendEvents")
            with store.transaction() as cur:
                # The self-referencing FK alone does not enforce scope.
                parents = {r["supersedes_event_id"] for r in rows if r["supersedes_event_id"]} - {
                    r["event_id"] for r in rows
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
                require_exact_scope(
                    cur, store, "focus.Event", scope, dedupe_keys=tuple(r["dedupe_key"] for r in rows)
                )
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
        from focus.data.sql_observations import history

        return history(self.store, scope, as_of, after=after, select=("events",)).events
