"""Immutable, content-addressed explanations and exact-byte recorded responses."""

from __future__ import annotations

import re
from base64 import b64decode, b64encode
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.plan_reads import PlanReads
from focus.data.sql import SqlError
from focus.ids import digest_id
from focus.timebase import as_utc

_COLUMNS = (
    "ExplanationId,PlanId,Provider,RequestSha,PromptSha,ResponseSha,"
    "Validated,FallbackUsed,FailureCode,Payload"
)


def _sql_time(now):
    return as_utc(now).replace(tzinfo=None).isoformat(timespec="microseconds")


@dataclass(frozen=True, slots=True)
class ExplanationRecord:
    scope_key: str
    requester_sha: str
    economics: bool
    team: str
    shift_id: str
    plan_id: str
    provider: str
    request_sha: str
    prompt_sha: str
    response_sha: str | None
    failure_code: str | None
    items: list[dict]
    dispatch_sha: str | None = None

    @property
    def id(self):
        return digest_id("XPL", (self.request_sha, self.provider))

    @property
    def outcome(self):
        if self.failure_code:
            return "FALLBACK"
        return "DETERMINISTIC" if self.provider == "none" else "VALIDATED"

    def _columns(self):
        return (
            self.id,
            self.plan_id,
            self.provider,
            self.request_sha,
            self.prompt_sha,
            self.response_sha,
            self.outcome == "VALIDATED",
            self.outcome != "VALIDATED",
            self.failure_code,
            canonical_bytes(self),
        )

    def public(self):
        return {
            "plan_id": self.plan_id,
            "team": self.team,
            "shift_id": self.shift_id,
            "items": self.items,
            "provider": self.provider,
            "outcome": self.outcome,
            "audit": {
                "request_sha": self.request_sha,
                "prompt_sha": self.prompt_sha,
                "response_sha": self.response_sha,
                "validated": self.outcome == "VALIDATED",
                "fallback_used": self.outcome != "VALIDATED",
                "failure_code": self.failure_code,
            },
        }


def dispatch_stamp(checks, now, age):
    """Any changed or expired team check can affect a selected action's rank."""
    from focus.publication.dispatch import recorded_readiness

    if not checks:
        return None
    return content_sha256(
        [
            (aid, check, recorded_readiness(check, now, age)["dispatchable"])
            for aid, check in sorted(checks.items())
        ]
    )


class ExplanationStore:
    def __init__(self, store, *, fixture_root: Path | None = None):
        self.store = store
        self.fixture = isinstance(store, FixtureStore)
        self.fixture_root = fixture_root

    def _record(self, key, *, insert=None, now=None) -> ExplanationRecord | None:
        if self.fixture:
            slot = "explanation:" + key
            if insert is not None:
                with self.store.transaction(slot) as doc:
                    if not doc:
                        doc["record"] = strict_loads(canonical_bytes(insert))
                        doc["created_at"] = as_utc(now).isoformat()
            else:
                doc = self.store.get(slot)
            if not doc:
                return None
            record = ExplanationRecord(**doc["record"])
            if record.id != key:
                raise SqlError("EXPLANATION_READBACK_FAILED")
            return record

        table = self.store.resolve("focus.Explanation")
        with self.store.transaction() as cur:
            lock = " WITH (HOLDLOCK)" if insert is not None else ""
            query = f"SELECT {_COLUMNS} FROM {table}{lock} WHERE ExplanationId=%s"
            cur.execute(query, (key,))
            row = cur.fetchone()
            if row is None:
                if insert is None:
                    return None
                columns = insert._columns()
                cur.execute(
                    f"INSERT INTO {table} ({_COLUMNS},CreatedAtUtc) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (*columns[:-1], bytearray(columns[-1]), _sql_time(now)),
                )
                cur.execute(query, (key,))
                row = cur.fetchone()
                if row is None:
                    raise SqlError("EXPLANATION_READBACK_FAILED")
            record = ExplanationRecord(**strict_loads(bytes(row[-1])))
            if record.id != key or record._columns() != row:
                raise SqlError("EXPLANATION_READBACK_FAILED")
            return record

    def save(self, record: ExplanationRecord, now: datetime) -> ExplanationRecord:
        """A concurrent identical request gets the same immutable first result."""
        winner = self._record(record.id, insert=record, now=now)
        if (
            winner is None
            or winner.scope_key != record.scope_key
            or winner.requester_sha != record.requester_sha
            or winner.economics != record.economics
            or winner.team != record.team
            or winner.shift_id != record.shift_id
            or winner.dispatch_sha != record.dispatch_sha
            or winner.plan_id != record.plan_id
            or winner.prompt_sha != record.prompt_sha
        ):
            raise SqlError("IDEMPOTENCY_CONFLICT")
        return winner

    def checks_current(self, record, binding, now, age):
        if not binding or binding.status != "ready" or binding.plan_id != record.plan_id:
            return False
        if not now or age is None:
            return False
        with PlanReads(self.store, record.scope_key, binding, (record.team,)) as reader:
            assignments = reader.rows(
                "PlanAssignment", "AssignmentId Team ShiftId", Team=record.team, ShiftId=record.shift_id
            )
            if not {item["candidate_id"] for item in record.items} <= {
                row["AssignmentId"] for row in assignments
            }:
                return False
            return record.dispatch_sha == dispatch_stamp(reader.latest_checks(assignments), now, age)

    def read(
        self,
        scope_key,
        explanation_id,
        *,
        requester,
        teams,
        economics,
        binding=None,
        now=None,
        age=None,
    ):
        record = self._record(explanation_id)
        if (
            record is None
            or record.scope_key != scope_key
            or record.requester_sha != content_sha256(requester)
            or teams is not None
            and record.team not in teams
            or record.economics
            and not economics
        ):
            return None
        if not self.checks_current(record, binding, now, age):
            return {"plan_id": record.plan_id, "stale": True}
        return record.public()

    def recorded(self, request_sha: str) -> bytes | None:
        from focus.explanations.provider import MAX_RESPONSE_BYTES

        if not re.fullmatch("[a-f0-9]{64}", request_sha):
            return None
        if self.fixture:
            doc = self.store.get("recorded-explanation:" + request_sha)
            if doc:
                raw = b64decode(doc["payload"], validate=True)
                expected = doc["response_sha"]
            elif self.fixture_root is not None:
                path = self.fixture_root / (request_sha + ".json")
                try:
                    with path.open("rb") as stream:
                        return stream.read(MAX_RESPONSE_BYTES + 1)
                except FileNotFoundError:
                    return None
            else:
                return None
        else:
            table = self.store.resolve("focus.RecordedExplanationResponse")
            with self.store.transaction() as cur:
                cur.execute(
                    f"SELECT ResponseSha,ResponsePayload FROM {table} WHERE RequestSha=%s",
                    (request_sha,),
                )
                row = cur.fetchone()
                if not row:
                    return None
                expected, raw = row
        if sha256(raw).hexdigest() != expected:
            raise SqlError("RECORDED_RESPONSE_CORRUPT")
        return bytes(raw)

    def record(self, request_sha: str, raw: bytes, now: datetime):
        """Operator-only fixture tool. Never overwrite an existing recording."""
        digest = sha256(raw).hexdigest()
        if self.fixture:
            prior = self.recorded(request_sha)
            if prior is None:
                with self.store.transaction("recorded-explanation:" + request_sha) as doc:
                    if not doc:
                        doc.update(
                            payload=b64encode(raw).decode("ascii"),
                            response_sha=digest,
                            recorded_at=as_utc(now).isoformat(),
                        )
        else:
            table = self.store.resolve("focus.RecordedExplanationResponse")
            with self.store.transaction() as cur:
                cur.execute(
                    f"SELECT ResponseSha FROM {table} WITH (HOLDLOCK) WHERE RequestSha=%s",
                    (request_sha,),
                )
                if cur.fetchone() is None:
                    cur.execute(
                        f"INSERT INTO {table} (RequestSha,ResponseSha,ResponsePayload,RecordedAtUtc) "
                        "VALUES (%s,%s,%s,%s)",
                        (request_sha, digest, bytearray(raw), _sql_time(now)),
                    )
        if self.recorded(request_sha) != raw:
            raise SqlError("IDEMPOTENCY_CONFLICT")
        return digest
