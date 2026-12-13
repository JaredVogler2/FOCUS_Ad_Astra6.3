"""Durable command, pipeline and outbox repositories. No handlers or live wiring here."""

from __future__ import annotations

import re
from base64 import b64encode
from collections.abc import Sequence
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from focus.clock import Clock, SystemClock
from focus.codec import canonical_bytes, require_hashes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.plan_store import Plans
from focus.data.source_store import Sources
from focus.data.sql import SqlError, bulk_insert, decode_payload
from focus.data.sql_store import SqlStore
from focus.ids import digest_id, require_id
from focus.runtime import (
    Heads,
    IdempotencyConflict,
    PlanHead,
    RepositoryUnavailable,
    RunNotCancellable,
    WorkerRun,
    WorkerRuns,
)
from focus.timebase import as_utc

type Store = FixtureStore | SqlStore

PIPELINE_OPTIONAL_STEPS = frozenset({"retention", "gridiron_week"})
_ROLES = {"app", "source", "stager", "signer", "evaluator", "retention", "gridiron"}
# Preserve index seeks and compare all UTF-16 code units, including trailing spaces.
_SCOPE = (
    "ScopeKey=%s AND CONVERT(varbinary(max),ScopeKey)=CONVERT(varbinary(max),CONVERT(nvarchar(max),%s))"
)
_OWNER = "CONVERT(varbinary(max),RequestedBy)=CONVERT(varbinary(max),CONVERT(nvarchar(max),%s))"


def _require(condition, code="INVALID_PIPELINE_INPUT"):
    if not condition:
        raise SqlError(code)


def _text(value: str, width: int, *, unicode=False):
    _require(type(value) is str and value.strip() and "\0" not in value)
    _require((unicode or value.isascii()) and len(value.encode("utf-16-le")) <= width * 2)


def _stamp(value: datetime) -> str:
    return as_utc(value).replace(tzinfo=None).isoformat(timespec="microseconds")


def _utc(value):
    if value is None:
        return None
    if isinstance(value, str):
        return as_utc(datetime.fromisoformat(value))
    return value.replace(tzinfo=UTC)  # SQL datetime2 values are UTC


def _plain(row):
    return strict_loads(
        canonical_bytes({k: v.hex() if isinstance(v, bytes) else v for k, v in row.items()})
    )


def _payload(raw, digest=None) -> bytes:
    if isinstance(raw, str):
        raw = bytes.fromhex(raw)
    _require(type(raw) is bytes)
    try:
        decode_payload(raw, digest if digest is not None else sha256(raw).hexdigest())
    except ValueError:
        raise SqlError("PAYLOAD_SHA_MISMATCH") from None
    return raw


def _exec(store, cur, name, *args, domain_events=()):
    proc = store.resolve("focus.usp_" + name)
    command = f"EXEC {proc} " + ",".join(["%s"] * len(args))
    if domain_events:
        # The weekly role can execute this procedure but cannot write to the
        # outbox. The step receipt and all its events must commit together.
        events = [
            {
                "dedupe_key": key,
                "topic": topic,
                "payload_b64": b64encode(canonical_bytes(payload)).decode("ascii"),
            }
            for key, topic, payload in domain_events
        ]
        command += ",@DomainEventsJson=%s"
        args = (*args, canonical_bytes(events).decode("ascii"))
    cur.execute(command, args)


@contextmanager
def _web_errors():
    try:
        yield
    except SqlError:
        raise RepositoryUnavailable from None


@dataclass(frozen=True, slots=True)
class Lease:
    scope: str
    identifier: str
    role: str
    owner: str
    version: int
    until: datetime
    attempts: int
    step: str | None = None
    completion_only: bool = False


class WorkerRepository(WorkerRuns, Protocol):
    def ready(
        self, scope: str, role: str, kinds: Sequence[str], *, limit: int = 32
    ) -> list[tuple[str, int]]: ...
    def inspect(self, scope: str, role: str, run_id: str) -> tuple[WorkerRun, int] | None: ...
    def claim(
        self,
        scope: str,
        run_id: str,
        *,
        role: str,
        owner: str,
        expected_version: int,
        lease_seconds: int,
    ) -> Lease: ...
    def finish(
        self, lease: Lease, status: str, receipt: bytes | None, *, error_code: str | None = None
    ) -> None: ...


def _claim(row, now, expected, owner, seconds, limit):
    """Fixture equivalent of the two optimistic SQL claims."""
    if "WorkerRunId" in row and row["Status"] == "failed":
        raise SqlError("ALREADY_COMPLETED")
    _require(row["Status"] not in ("completed", "cancelled"), "ALREADY_COMPLETED")
    if row["Status"] in ("blocked", "failed"):
        raise SqlError("EXHAUSTED" if row["ErrorCode"] == "EXHAUSTED" else "BLOCKED")
    if row["Status"] == "running":
        _require(_utc(row["LeaseUntilUtc"]) < now, "LEASED")
    _require(row["Version"] == expected, "CONTENDED")
    _require(row["Attempts"] < limit, "EXHAUSTED")
    row.update(
        Status="running",
        LeaseOwner=owner,
        LeaseUntilUtc=(now + timedelta(seconds=seconds)).isoformat(),
        StartedAtUtc=row.get("StartedAtUtc") or now.isoformat(),
        Version=expected + 1,
        Attempts=row["Attempts"] + 1,
        ErrorCode=None,
    )


def _check_claim(role, owner, expected, seconds):
    _text(owner, 128)
    _require(role in _ROLES, "ROLE_MISMATCH")
    _require(type(expected) is int and 1 <= expected < 2**63)
    _require(type(seconds) is int and 1 <= seconds < 2**31)


def _lease(scope, identifier, row, step=None, *, completion_only=False):
    return Lease(
        scope,
        identifier,
        row["Role"],
        row["LeaseOwner"],
        row["Version"],
        _utc(row["LeaseUntilUtc"]),
        row["Attempts"],
        step,
        completion_only,
    )


def _release(row, lease, now, status, code=None):
    _require(
        row["Status"] == "running"
        and row["Version"] == lease.version
        and row["LeaseOwner"] == lease.owner
        and _utc(row["LeaseUntilUtc"]) >= now,
        "LEASE_LOST",
    )
    row.update(
        Status=status,
        LeaseOwner=None,
        LeaseUntilUtc=None,
        Version=lease.version + 1,
        FinishedAtUtc=None if status == "pending" else now.isoformat(),
        ErrorCode=code,
    )


_WORKER = (
    "WorkerRunId",
    "Kind",
    "ScopeKey",
    "IdempotencyKey",
    "Role",
    "Status",
    "RequestedBy",
    "RequestSha",
    "RequestPayload",
    "LeaseOwner",
    "LeaseUntilUtc",
    "Attempts",
    "MaxAttempts",
    "BudgetSeconds",
    "CancelRequestedAtUtc",
    "Version",
    "ResultSha",
    "ResultReceipt",
    "ErrorCode",
    "CreatedAtUtc",
    "StartedAtUtc",
    "FinishedAtUtc",
)


def _run(row):
    receipt = row["ResultReceipt"]
    _require((receipt is None) == (row["ResultSha"] is None), "PAYLOAD_SHA_MISMATCH")
    return WorkerRun(
        row["WorkerRunId"],
        row["Kind"],
        row["ScopeKey"],
        row["IdempotencyKey"],
        row["Role"],
        row["RequestedBy"],
        _payload(row["RequestPayload"], row["RequestSha"]),
        row["BudgetSeconds"],
        _utc(row["CreatedAtUtc"]),
        row["Status"],
        row["Attempts"],
        _utc(row["CancelRequestedAtUtc"]),
        _utc(row["StartedAtUtc"]),
        _utc(row["FinishedAtUtc"]),
        None if receipt is None else _payload(receipt, row["ResultSha"]),
        row["ErrorCode"],
    )


def _worker_row(run):
    _text(run.kind, 32)
    _text(run.scope_key, 128, unicode=True)
    _text(run.idempotency_key, 128)
    _text(run.requested_by, 128, unicode=True)
    _require(run.run_id == digest_id("WRK", (run.kind, run.scope_key, run.idempotency_key)))
    _require(run.role in _ROLES and run.status == "queued" and run.attempts == 0)
    _require(
        all(
            v is None
            for v in (
                run.started_at,
                run.finished_at,
                run.cancel_requested_at,
                run.result_receipt,
                run.error_code,
            )
        )
    )
    _require(
        run.budget_seconds is None or type(run.budget_seconds) is int and 0 < run.budget_seconds < 2**31
    )
    _payload(run.request_payload)
    return dict(
        zip(
            _WORKER,
            (
                run.run_id,
                run.kind,
                run.scope_key,
                run.idempotency_key,
                run.role,
                run.status,
                run.requested_by,
                run.request_sha,
                run.request_payload,
                None,
                None,
                0,
                3,
                run.budget_seconds,
                None,
                1,
                None,
                None,
                None,
                as_utc(run.created_at),
                None,
                None,
            ),
            strict=True,
        )
    )


class Workers:
    def __init__(self, store: Store, *, clock: Clock | None = None):
        self.store = store
        self.clock = clock or SystemClock()

    @contextmanager
    def _transaction(self, run_id):
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("worker:" + run_id) as doc:
                yield doc
        else:
            with self.store.transaction() as cur:
                yield cur

    def _read(self, tx, scope, run_id, subject=None, *, lock=False):
        if isinstance(self.store, FixtureStore):
            row = tx
        else:
            table = self.store.resolve("focus.WorkerRun")
            hint = " WITH(UPDLOCK,HOLDLOCK)" if lock else ""
            query = f"SELECT {','.join(_WORKER)} FROM {table}{hint} WHERE WorkerRunId=%s AND {_SCOPE}"
            args = (run_id, scope, scope)
            if subject is not None:
                query += " AND " + _OWNER
                args += (subject,)
            tx.execute(query, args)
            values = tx.fetchone()
            row = dict(zip(_WORKER, values, strict=True)) if values else None
        if not row or row["ScopeKey"] != scope or row["WorkerRunId"] != run_id:
            return None
        if subject is not None and subject != row["RequestedBy"]:
            return None
        return row

    def ready(
        self, scope: str, role: str, kinds: Sequence[str], *, limit: int = 32
    ) -> list[tuple[str, int]]:
        """Return only bounded claim hints for this executor, in FIFO order."""
        from heapq import nsmallest

        _text(scope, 128, unicode=True)
        _require(role in _ROLES, "ROLE_MISMATCH")
        _require(type(limit) is int and 1 <= limit <= 1000)
        for kind in kinds:
            _text(kind, 32)
        if isinstance(self.store, SqlStore):
            with self.store.transaction() as cur:
                _exec(
                    self.store,
                    cur,
                    "ClaimWorkerRun",
                    None,
                    None,
                    None,
                    None,
                    scope,
                    role,
                    1,
                    canonical_bytes(kinds).decode(),
                    limit,
                )
                return [(require_id(wid, "WRK"), version) for wid, version in cur.fetchall()]
        now = as_utc(self.clock.now())
        queue = (
            (_utc(row["CreatedAtUtc"]), row["WorkerRunId"], row["Version"])
            for row in self.store.worker_headers(scope, role)
            if (
                row["Status"] == "queued"
                or row["Status"] == "running"
                and _utc(row["LeaseUntilUtc"]) < now
            )
            and (
                row["Status"] == "running"
                and row["Attempts"] >= row["MaxAttempts"]
                or (
                    row["Attempts"] < row["MaxAttempts"]
                    and (row["Kind"] in kinds or row.get("CancellationPending"))
                    and not row["PipelineSchedule"]
                )
            )
        )
        return [(require_id(wid, "WRK"), version) for _, wid, version in nsmallest(limit, queue)]

    def inspect(self, scope: str, role: str, run_id: str) -> tuple[WorkerRun, int] | None:
        """Worker-side read guarded by the role-specific claim procedure on SQL."""
        require_id(run_id, "WRK")
        _text(scope, 128, unicode=True)
        _require(role in _ROLES, "ROLE_MISMATCH")
        if isinstance(self.store, SqlStore):
            with self.store.transaction() as cur:
                _exec(self.store, cur, "ClaimWorkerRun", run_id, None, None, None, scope, role, 1)
                values = cur.fetchone()
                row = dict(zip(_WORKER, values, strict=True)) if values else None
        else:
            row = self.store.get("worker:" + run_id)
        if not row or row["ScopeKey"] != scope or row["Role"] != role or row["WorkerRunId"] != run_id:
            return None
        return _run(row), row["Version"]

    def insert(self, run: WorkerRun) -> tuple[WorkerRun, bool]:
        new = _worker_row(run)
        with _web_errors(), self._transaction(run.run_id) as tx:
            if isinstance(self.store, SqlStore):
                table = self.store.resolve("focus.WorkerRun")
                tx.execute(
                    f"SELECT WorkerRunId FROM {table} WITH(UPDLOCK,HOLDLOCK) "
                    "WHERE Kind=%s AND ScopeKey=%s AND IdempotencyKey=%s",
                    (run.kind, run.scope_key, run.idempotency_key),
                )
                exists = tx.fetchone()
                if exists and exists[0] != run.run_id:
                    raise IdempotencyConflict
            else:
                exists = bool(tx)
            if exists:
                prior = self._read(tx, run.scope_key, run.run_id, run.requested_by)
                if not prior or any(
                    prior[k] != new[k]
                    for k in ("Kind", "Role", "IdempotencyKey", "RequestSha", "BudgetSeconds")
                ):
                    raise IdempotencyConflict
                stored = _run(prior)
                if stored.request_payload != run.request_payload:
                    raise IdempotencyConflict
                return stored, True
            if isinstance(self.store, FixtureStore):
                tx.update(_plain(new))
            else:
                bulk_insert(tx, self.store.catalog, "focus.WorkerRun", [new], columns=_WORKER)
            return run, False

    def get(self, run_id: str, *, scope_key: str, requested_by: str | None) -> WorkerRun | None:
        with _web_errors(), self._transaction(run_id) as tx:
            row = self._read(tx, scope_key, run_id, requested_by)
            return _run(row) if row else None

    def request_cancel(
        self, run_id: str, at: datetime, *, scope_key: str, requested_by: str | None
    ) -> WorkerRun | None:
        with _web_errors(), self._transaction(run_id) as tx:
            row = self._read(tx, scope_key, run_id, requested_by, lock=True)
            if row is None:
                return None
            if row["Status"] not in ("queued", "running"):
                raise RunNotCancellable
            if row["CancelRequestedAtUtc"] is None:
                if isinstance(self.store, SqlStore):
                    table = self.store.resolve("focus.WorkerRun")
                    tx.execute(
                        f"UPDATE {table} SET CancelRequestedAtUtc=%s WHERE WorkerRunId=%s",
                        (_stamp(at), run_id),
                    )
                row["CancelRequestedAtUtc"] = as_utc(at).isoformat()
            return _run(row)

    def claim(
        self,
        scope: str,
        run_id: str,
        *,
        role: str,
        owner: str,
        expected_version: int,
        lease_seconds: int,
    ) -> Lease:
        require_id(run_id, "WRK")
        _check_claim(role, owner, expected_version, lease_seconds)
        _text(scope, 128, unicode=True)
        with self._transaction(run_id) as tx:
            if isinstance(self.store, SqlStore):
                # Some roles have EXECUTE but no SELECT on WorkerRun. The procedure
                # checks the row, caller, scope, version and digest under one lock.
                _exec(
                    self.store,
                    tx,
                    "ClaimWorkerRun",
                    run_id,
                    expected_version,
                    owner,
                    lease_seconds,
                    scope,
                    role,
                )
                version, until, attempts, stored_role = tx.fetchone()
                _require(stored_role == role and version == expected_version + 1, "CONTENDED")
                if until is not None:
                    return Lease(scope, run_id, role, owner, version, _utc(until), attempts)
            else:
                row = self._read(tx, scope, run_id)
                _require(row, "CONTENDED")
                _require(row["Role"] == role, "ROLE_MISMATCH")
                _run(row)
                now = as_utc(self.clock.now())
                if (
                    row["Status"] == "running"
                    and row["Attempts"] >= row["MaxAttempts"]
                    and row["Version"] == expected_version
                    and _utc(row["LeaseUntilUtc"]) < now
                ):
                    cancelled = row["CancelRequestedAtUtc"] is not None
                    failure = canonical_bytes({"status": "error", "code": "EXHAUSTED"})
                    row.update(
                        Status="cancelled" if cancelled else "failed",
                        ErrorCode=None if cancelled else "EXHAUSTED",
                        ResultReceipt=None if cancelled else failure.hex(),
                        ResultSha=None if cancelled else sha256(failure).hexdigest(),
                        Version=expected_version + 1,
                        LeaseOwner=None,
                        LeaseUntilUtc=None,
                        FinishedAtUtc=now.isoformat(),
                    )
                else:
                    _claim(row, now, expected_version, owner, lease_seconds, row["MaxAttempts"])
                    return _lease(scope, run_id, row)
        # Raise after the terminal record is committed, including on SQL.
        raise SqlError("EXHAUSTED")

    def finish(
        self, lease: Lease, status: str, receipt: bytes | None, *, error_code: str | None = None
    ) -> None:
        _require(lease.step is None and status in ("completed", "failed", "cancelled"))
        _require((status == "failed") == (error_code is not None))
        if error_code is not None:
            _text(error_code, 64)
        _text(lease.owner, 128)
        _require(receipt is not None or status == "cancelled")
        digest = sha256(_payload(receipt)).hexdigest() if receipt is not None else None
        require_id(lease.identifier, "WRK")
        _text(lease.scope, 128, unicode=True)
        _require(lease.role in _ROLES, "ROLE_MISMATCH")
        with self._transaction(lease.identifier) as tx:
            if isinstance(self.store, SqlStore):
                _exec(
                    self.store,
                    tx,
                    "FinishWorkerRun",
                    lease.identifier,
                    lease.version,
                    lease.owner,
                    status,
                    digest,
                    bytearray(receipt) if receipt is not None else None,
                    error_code,
                    lease.scope,
                    lease.role,
                )
                return
            row = self._read(tx, lease.scope, lease.identifier)
            _require(row, "CONTENDED")
            _require(row["Role"] == lease.role, "ROLE_MISMATCH")
            encoded = receipt.hex() if receipt is not None else None
            if row["Status"] in ("completed", "failed", "cancelled"):
                _require(
                    row["Status"] == status
                    and row["ResultSha"] == digest
                    and row["ResultReceipt"] == encoded
                    and row["ErrorCode"] == error_code,
                    "IDEMPOTENCY_CONFLICT",
                )
            else:
                if status != "cancelled" and row["CancelRequestedAtUtc"] is not None:
                    status, error_code, digest, encoded = "cancelled", None, None, None
                _release(row, lease, as_utc(self.clock.now()), status, error_code)
                row.update(ResultSha=digest, ResultReceipt=encoded)


class RuntimeRepositories:
    """Read scoped heads and submit durable commands. Never choose a fallback store."""

    def __init__(self, store: Store):
        self.kind = "fixture" if isinstance(store, FixtureStore) else "sql"
        self.worker_runs = Workers(store)
        self.sources = Sources(store)
        self.plans = Plans(store)

    def heads(self, scope_key: str) -> Heads:
        with _web_errors():
            if isinstance(self.plans.store, FixtureStore):
                latest = self.plans.store.publication_headers(scope_key)

                def header(purpose):
                    if purpose not in latest:
                        return None
                    try:
                        row = latest[purpose]
                        identity = require_id(row["plan_id"], "PLN")
                        _require(type(row["version"]) is int and row["version"] > 0, "FIXTURE_CORRUPT")
                        return PlanHead(
                            identity,
                            row["version"],
                            as_utc(datetime.fromisoformat(row["accepted_at"])),
                            False,
                        )
                    except (ValueError, KeyError, TypeError):
                        raise SqlError("FIXTURE_CORRUPT") from None

                return Heads(self.sources.head(scope_key), header("EXECUTABLE"), header("FORECAST"))
            return Heads(
                self.sources.head(scope_key),
                self.plans.head(scope_key, "EXECUTABLE"),
                self.plans.head(scope_key, "FORECAST"),
            )


@dataclass(frozen=True, slots=True)
class PipelineRequest:
    scope: str
    key: str
    shift_date: date
    shift_number: int
    shift_start: datetime
    cutoff: datetime
    mode: str
    budget_minutes: int
    payload: bytes = field(repr=False)
    code_ref: str
    stage_receipt_path: Path | None = field(default=None, repr=False, compare=False)

    @property
    def pipeline_id(self):
        return digest_id("PIP", (self.scope, self.key))


@dataclass(frozen=True, slots=True)
class StepDefinition:
    name: str
    ordinal: int
    role: str
    needs: tuple[str, ...] = ()
    after: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PipelineStep:
    name: str
    role: str
    status: str
    version: int
    attempts: int
    lease: Lease | None
    input_sha: str | None
    output_sha: str | None
    receipt: bytes | None = field(repr=False)
    error_code: str | None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int | None = None


@dataclass(frozen=True, slots=True)
class OutboxEvent:
    key: str
    topic: str
    payload: bytes = field(repr=False)
    delivered_at: datetime | None
    delivered_by: str | None


class PipelineRepository(Protocol):
    def request(self, scope: str, pipeline_id: str) -> PipelineRequest | None: ...
    def latest(self, scope: str) -> PipelineRequest | None: ...
    def active(self, scope: str) -> PipelineRequest | None: ...
    def status(self, scope: str, pipeline_id: str) -> dict | None: ...
    def save_status(self, scope: str, pipeline_id: str, report: dict) -> None: ...
    def late_risk(self, scope: str, pipeline_id: str) -> bool: ...
    def reconcile_outbox(self, scope: str, pipeline_id: str) -> int: ...
    def outbox_for(self, scope: str, pipeline_id: str) -> tuple[OutboxEvent, ...]: ...
    def ensure(self, request: PipelineRequest, steps: Sequence[StepDefinition]) -> bool: ...
    def steps(self, scope: str, pipeline_id: str) -> tuple[PipelineStep, ...]: ...
    def claim(
        self,
        scope: str,
        pipeline_id: str,
        step: StepDefinition,
        *,
        role: str,
        owner: str,
        expected_version: int,
        lease_seconds: int,
        max_attempts: int,
    ) -> Lease: ...
    def complete(self, lease: Lease, output_sha: str, receipt: bytes, duration_ms: int) -> None: ...
    def fail(self, lease: Lease, error_code: str, *, retryable: bool, max_attempts: int) -> None: ...
    def outbox(self, scope: str, *, pending_only: bool = False) -> tuple[OutboxEvent, ...]: ...
    def mark_delivered(self, scope: str, key: str, dispatcher: str, at: datetime) -> bool: ...


_STEP = (
    "Step",
    "Ordinal",
    "Role",
    "NeedsJson",
    "Status",
    "InputSha",
    "OutputSha",
    "LeaseOwner",
    "LeaseUntilUtc",
    "Attempts",
    "Version",
    "StartedAtUtc",
    "FinishedAtUtc",
    "DurationMs",
    "ErrorCode",
    "ReceiptPayload",
)


def _registry(steps):
    result = []
    known = set()
    previous = -1
    for s in steps:
        _require(re.fullmatch("[a-z][a-z0-9_]{0,31}", s.name) and s.name not in known)
        _require(s.role in _ROLES and type(s.ordinal) is int and previous < s.ordinal < 2**31)
        _require(set(s.needs).union(s.after) <= known and len(canonical_bytes(s.needs)) <= 400)
        result.append({"step": s.name, "ordinal": s.ordinal, "role": s.role, "needs": s.needs})
        known.add(s.name)
        previous = s.ordinal
    _require(result)
    return result


def _inputs(rows, spec):
    # P20-05/P20-06. The registry supplies after. Hash only the ordered hard needs.
    row = rows[spec.name]
    _require(
        (row["Ordinal"], row["Role"], tuple(strict_loads(row["NeedsJson"])))
        == (spec.ordinal, spec.role, spec.needs),
        "PIPELINE_REGISTRY_MISMATCH",
    )
    _require(
        all(
            dep in rows and rows[dep]["Status"] in ("completed", "failed", "blocked")
            for dep in spec.after
        ),
        "BLOCKED",
    )
    _require(all(dep in rows and rows[dep]["Status"] == "completed" for dep in spec.needs), "BLOCKED")
    outputs = [rows[dep]["OutputSha"] for dep in spec.needs]
    require_hashes(*outputs)
    digest = sha256("".join(outputs).encode("ascii")).hexdigest()
    _require(row["InputSha"] in (None, digest), "PAYLOAD_SHA_MISMATCH")
    return digest


def _cascade(rows, name, now):
    # Step ordinals are topological. Do not block an after-only dependent.
    blocked = {name}
    for row in sorted(rows.values(), key=lambda row: row["Ordinal"]):
        if row["Status"] == "pending" and blocked.intersection(strict_loads(row["NeedsJson"])):
            row.update(
                Status="blocked",
                ErrorCode=name,
                Version=row["Version"] + 1,
                FinishedAtUtc=now.isoformat(),
            )
            blocked.add(row["Step"])


def _run_state(run, now):
    rows = tuple(run["steps"].values())
    if all(r["Status"] in ("completed", "failed", "blocked") for r in rows):
        # Keep even an optional failure on the step. Only the aggregate is non-blocking.
        required = [r["Status"] for r in rows if r["Step"] not in PIPELINE_OPTIONAL_STEPS]
        run["status"] = (
            "failed" if "failed" in required else "blocked" if "blocked" in required else "completed"
        )
        run["completed_at"] = now.isoformat()


def _step_events(pid, name, output_sha, receipt):
    key = f"pipeline:{pid}:"
    yield key + name, "step.completed", {"output_sha": output_sha, "pipeline_id": pid, "step": name}
    if name in ("sign_accept_executable", "sign_accept_forecast"):
        plan_id = strict_loads(receipt).get("plan_id")
        if plan_id:
            purpose = name.removeprefix("sign_accept_").upper()
            yield (
                key + "plan:" + purpose,
                "plan.accepted",
                {"pipeline_id": pid, "plan_id": require_id(plan_id, "PLN"), "purpose": purpose},
            )


def _week_events(step, role, body):
    """Project only durable week identities. Per-attempt timings never enter a dedupe key."""
    if step != "gridiron_week":
        return ()
    weeks = body.get("weeks", [])
    _require(role == "gridiron" and isinstance(weeks, list), "DOMAIN_EVENT_NOT_ALLOWED")
    topic = "gridiron.week.closed"
    events = {}
    for week in weeks:
        _require(isinstance(week, dict), "DOMAIN_EVENT_NOT_ALLOWED")
        if week.get("status") != "completed":
            continue
        week_id, revision = week.get("week_id"), week.get("revision")
        _require(
            type(week_id) is str
            and re.fullmatch("GWK-[a-f0-9]{64}", week_id)
            and type(revision) is int
            and 1 <= revision < 2**31
            and week.get("to_state", "CLOSED") == "CLOSED"
            and week.get("rating_revision", revision) == revision,
            "DOMAIN_EVENT_NOT_ALLOWED",
        )
        key = f"{topic}:{week_id}:{revision}"
        events[key] = (key, topic, {"week_id": week_id, "revision": revision})
    return tuple(events.values())


def _fixture_event(tx, key, topic, payload):
    events = tx.setdefault("outbox", {})
    raw = canonical_bytes(payload)
    digest = sha256(raw).hexdigest()
    if key in events:
        event = events[key]
        _require(
            (event["topic"], event["payload"], event["sha"]) == (topic, raw.hex(), digest),
            "IDEMPOTENCY_CONFLICT",
        )
        return False
    tx["outbox_sequence"] = tx.get("outbox_sequence", len(events)) + 1
    events[key] = {
        "topic": topic,
        "payload": raw.hex(),
        "sha": digest,
        "delivered_at": None,
        "delivered_by": None,
        "ordinal": tx["outbox_sequence"],
    }
    return True


def _fixture_finalized(store, scope, pipeline_id, run, step):
    purpose = step.removeprefix("sign_accept_").upper()
    publication = store.get("publication:" + scope)
    key = pipeline_id + ":" + purpose
    stage_id = digest_id("STG", (scope, key))
    stage = publication.get("stages", {}).get(stage_id)
    if (
        not stage
        or stage["key"] != key
        or stage["source"] != run.get("source_run_id")
        or stage["purpose"] != purpose
    ):
        return False
    return any(
        publication["plans"][entry["plan_id"]]["stage_id"] == stage_id
        for entry in publication.get("history", {}).get(purpose, ())
    )


def _fixture_request(scope, row):
    return PipelineRequest(
        scope,
        row["key"],
        date.fromisoformat(row["shift_date"]),
        row["shift_number"],
        datetime.fromisoformat(row["shift_start"]).replace(tzinfo=UTC),
        datetime.fromisoformat(row["cutoff"]).replace(tzinfo=UTC),
        row["mode"],
        row["budget_minutes"],
        _payload(row["payload"]),
        row["code_ref"],
    )


def _summary_values(report):
    window = report.get("window") or {}
    objective = report.get("objective") or {}

    def steering(purpose):
        value = (objective.get(purpose) or {}).get("cost_steering")
        _require(value in (None, "full", "partial", "none"))
        return value

    within, late = window.get("within_budget"), window.get("late")
    _require(all(v is None or type(v) is bool for v in (within, late)))
    return window.get("minutes_used"), within, late, steering("EXECUTABLE"), steering("FORECAST")


class Pipelines:
    """One scope transaction publishes step state, receipt and outbox event together."""

    def __init__(self, store: Store, *, clock: Clock | None = None):
        self.store = store
        self.clock = clock or SystemClock()

    def _transaction(self, scope):
        _text(scope, 128, unicode=True)
        if isinstance(self.store, FixtureStore):
            return self.store.transaction("pipelines:" + scope)
        return self.store.transaction()

    def _read(self, scope):
        _text(scope, 128, unicode=True)
        if isinstance(self.store, FixtureStore):
            return nullcontext(self.store.get("pipelines:" + scope))
        return self.store.transaction()

    def _read_request(self, scope, pid=None, *, active=False, target=None):
        with self._read(scope) as tx:
            if isinstance(self.store, FixtureStore):
                runs = tx.get("runs", {})
                if pid is not None:
                    row = runs.get(pid)
                else:
                    eligible = (
                        r
                        for r in runs.values()
                        if (not active or r["status"] in ("pending", "running"))
                        and (
                            target is None
                            or (
                                "sign_accept_executable" in r["steps"]
                                and target[0] <= r["shift_start"] <= target[1]
                            )
                        )
                    )
                    row = max(eligible, key=lambda r: r.get("sequence", 0), default=None)
                return _fixture_request(scope, row) if row else None
            table = self.store.resolve("focus.PipelineRun")
            predicate = ""
            params = (scope, scope)
            if pid is not None:
                predicate += " AND PipelineId=%s"
                params += (pid,)
            if active:
                predicate += " AND Status IN ('pending','running')"
            if target is not None:
                steps = self.store.resolve("focus.PipelineStep")
                predicate += (
                    " AND TargetShiftStartUtc BETWEEN %s AND %s"
                    f" AND EXISTS(SELECT 1 FROM {steps} s WHERE s.PipelineId=r.PipelineId "
                    "AND s.Step='sign_accept_executable')"
                )
                params += target
            tx.execute(
                "SELECT TOP (1) IdempotencyKey,TargetShiftDate,TargetShiftNumber,TargetShiftStartUtc,"
                "CutoffUtc,Mode,BudgetMinutes,RequestPayload,CodeRef,PipelineId "
                f"FROM {table} r WHERE {_SCOPE}{predicate} ORDER BY CreatedAtUtc DESC, PipelineId DESC",
                params,
            )
            row = tx.fetchone()
            if row is None:
                return None
            result = PipelineRequest(
                scope,
                row[0],
                row[1],
                row[2],
                _utc(row[3]),
                _utc(row[4]),
                row[5],
                row[6],
                _payload(row[7]),
                row[8],
            )
            _require(result.pipeline_id == row[9], "PAYLOAD_SHA_MISMATCH")
            return result

    def request(self, scope: str, pipeline_id: str) -> PipelineRequest | None:
        return self._read_request(scope, require_id(pipeline_id, "PIP"))

    def latest(self, scope: str) -> PipelineRequest | None:
        return self._read_request(scope)

    def alert_target(self, scope: str, now: datetime, until: datetime) -> PipelineRequest | None:
        """Include failed cuts, even when a newer evaluation owns the active lease."""
        return self._read_request(scope, target=(_stamp(now), _stamp(until)))

    def active(self, scope: str) -> PipelineRequest | None:
        return self._read_request(scope, active=True)

    def status(self, scope: str, pipeline_id: str) -> dict | None:
        """Flag an older report without replaying steps or opening any step payload."""
        require_id(pipeline_id, "PIP")
        with self._read(scope) as tx:
            if isinstance(self.store, FixtureStore):
                row = tx.get("runs", {}).get(pipeline_id, {})
                body, digest = row.get("report"), row.get("report_sha")
                version = sum(s["Version"] for s in row.get("steps", {}).values())
            else:
                table = self.store.resolve("focus.PipelineRun")
                steps = self.store.resolve("focus.PipelineStep")
                # Read the scoped report first. Step versions only increase, so
                # a commit racing these reads can only make this report older.
                tx.execute(
                    f"SELECT StatusReport,StatusReportSha FROM {table} WHERE {_SCOPE} AND PipelineId=%s",
                    (scope, scope, pipeline_id),
                )
                body, digest = tx.fetchone() or (None, None)
                if body is not None:
                    tx.execute(f"SELECT SUM(Version) FROM {steps} WHERE PipelineId=%s", (pipeline_id,))
                    version = tx.fetchone()[0]
            if body is None and digest is None:
                return None
            _require(body is not None and digest is not None, "PAYLOAD_SHA_MISMATCH")
            report = strict_loads(_payload(body, digest))
            _require(
                report.get("pipeline_id") == pipeline_id
                and report.get("scope") == scope
                and type(report.get("version")) is int
                and version is not None
                and 0 < report["version"] <= version,
                "PAYLOAD_SHA_MISMATCH",
            )
            if report["version"] < version:
                report["stale"] = True
            return report

    def save_status(self, scope: str, pipeline_id: str, report: dict) -> None:
        """CAS against every step version. A stale reporter cannot overwrite newer results."""
        require_id(pipeline_id, "PIP")
        _require(report.get("pipeline_id") == pipeline_id and report.get("scope") == scope)
        version = report.get("version")
        _require(type(version) is int and version > 0)
        body = canonical_bytes(report)
        digest = sha256(body).hexdigest()
        values = _summary_values(report)
        with self._transaction(scope) as tx:
            if isinstance(self.store, SqlStore):
                proc = self.store.resolve("focus.usp_CompletePipelineStep")
                tx.execute(
                    f"EXEC {proc} %s,NULL,%s,NULL,NULL,NULL,NULL, @Action='STATUS', @ClientScope=%s,"
                    "@StatusReport=%s,@StatusReportSha=%s,@WindowMinutesUsed=%s,@WithinBudget=%s,"
                    "@AcceptedAfterShiftStart=%s,@CostSteeringExecutable=%s,@CostSteeringForecast=%s",
                    (pipeline_id, version, scope, bytearray(body), digest, *values),
                )
                return
            run = tx.get("runs", {}).get(pipeline_id)
            _require(run and sum(r["Version"] for r in run["steps"].values()) == version, "CONTENDED")
            run.update(
                report=body.hex(),
                report_sha=digest,
                window_minutes_used=values[0],
                within_budget=values[1],
                late=values[2],
                steering_executable=values[3],
                steering_forecast=values[4],
            )

    def ensure(self, request: PipelineRequest, steps: Sequence[StepDefinition]) -> bool:
        """True only for a replay of the original canonical request."""
        r = request
        pid = r.pipeline_id
        _text(r.key, 128)
        _text(r.code_ref, 80)
        _require(
            type(r.shift_date) is date and type(r.shift_number) is int and 1 <= r.shift_number <= 3
        )
        _require(r.mode in ("AUTO", "FULL_SOLVE", "REPAIR"))
        _require(type(r.budget_minutes) is int and 1 <= r.budget_minutes <= 240)
        _payload(r.payload)
        start, cut = _stamp(r.shift_start), _stamp(r.cutoff)
        specs = _registry(steps)
        # Provider retries keep their key. A second trigger with a new key
        # cannot replace an already finalized executable for this shift.
        # A failed cut without publication is still recoverable with a new key.
        planning = any(step.name == "sign_accept_executable" for step in steps)
        with self._transaction(r.scope) as tx:
            if isinstance(self.store, SqlStore):
                # The procedure checks same-key replay before the finalized-shift
                # guard, both under the same per-scope transaction lock.
                _exec(
                    self.store,
                    tx,
                    "EnsurePipelineRun",
                    pid,
                    r.scope,
                    r.key,
                    r.shift_date.isoformat(),
                    r.shift_number,
                    start,
                    cut,
                    r.mode,
                    r.budget_minutes,
                    bytearray(r.payload),
                    r.code_ref,
                    canonical_bytes(specs).decode(),
                )
                return bool(tx.fetchone()[0])
            runs = tx.setdefault("runs", {})
            if pid in runs:
                _require(_fixture_request(r.scope, runs[pid]) == r, "IDEMPOTENCY_CONFLICT")
                existing = runs[pid]["steps"]
                _require(
                    len(existing) == len(steps)
                    and all(
                        s.name in existing
                        and (
                            existing[s.name]["Ordinal"],
                            existing[s.name]["Role"],
                            tuple(strict_loads(existing[s.name]["NeedsJson"])),
                        )
                        == (s.ordinal, s.role, s.needs)
                        for s in steps
                    ),
                    "IDEMPOTENCY_CONFLICT",
                )
                return True
            _require(
                not any(run["status"] in ("pending", "running") for run in runs.values()), "CONTENDED"
            )
            if planning:
                publication = self.store.get("publication:" + r.scope)
                shift = [r.shift_date.isoformat(), r.shift_number]
                targets = publication.get("target_shifts", {})
                _require(
                    not any(
                        targets.get(entry["plan_id"]) == shift
                        for entry in publication.get("history", {}).get("EXECUTABLE", ())
                    )
                    and not any(
                        run.get("executable_plan_id")
                        and run["shift_date"] == r.shift_date.isoformat()
                        and run["shift_number"] == r.shift_number
                        for run in runs.values()
                    ),
                    "SHIFT_ALREADY_PLANNED",
                )
            rows = {}
            for spec in specs:
                row = dict.fromkeys(_STEP)
                row.update(
                    Step=spec["step"],
                    Ordinal=spec["ordinal"],
                    Role=spec["role"],
                    NeedsJson=canonical_bytes(spec["needs"]).decode(),
                    Status="pending",
                    Attempts=0,
                    Version=1,
                )
                rows[row["Step"]] = row
            runs[pid] = {
                "sequence": len(runs) + 1,
                "key": r.key,
                "shift_date": r.shift_date.isoformat(),
                "shift_number": r.shift_number,
                "shift_start": start,
                "cutoff": cut,
                "mode": r.mode,
                "budget_minutes": r.budget_minutes,
                "code_ref": r.code_ref,
                "payload": r.payload.hex(),
                "status": "pending",
                "steps": rows,
            }
            return False

    def _rows(self, tx, scope, pid):
        require_id(pid, "PIP")
        if isinstance(self.store, FixtureStore):
            return tx.get("runs", {}).get(pid, {}).get("steps", {})
        steps = self.store.resolve("focus.PipelineStep")
        runs = self.store.resolve("focus.PipelineRun")
        tx.execute(
            f"SELECT {','.join(_STEP)} FROM {steps} WHERE PipelineId=%s "
            f"AND EXISTS(SELECT 1 FROM {runs} WHERE PipelineId=%s AND {_SCOPE}) ORDER BY Ordinal",
            (pid, pid, scope, scope),
        )
        return {v[0]: dict(zip(_STEP, v, strict=True)) for v in tx.fetchall()}

    def steps(self, scope: str, pipeline_id: str) -> tuple[PipelineStep, ...]:
        with self._read(scope) as tx:
            rows = self._rows(tx, scope, pipeline_id)
            return tuple(
                PipelineStep(
                    r["Step"],
                    r["Role"],
                    r["Status"],
                    r["Version"],
                    r["Attempts"],
                    _lease(scope, pipeline_id, r, r["Step"]) if r["Status"] == "running" else None,
                    r["InputSha"],
                    r["OutputSha"],
                    _payload(r["ReceiptPayload"]) if r["ReceiptPayload"] is not None else None,
                    r["ErrorCode"],
                    _utc(r["StartedAtUtc"]),
                    _utc(r["FinishedAtUtc"]),
                    r["DurationMs"],
                )
                for r in sorted(rows.values(), key=lambda r: r["Ordinal"])
            )

    def claim(
        self,
        scope: str,
        pipeline_id: str,
        step: StepDefinition,
        *,
        role: str,
        owner: str,
        expected_version: int,
        lease_seconds: int,
        max_attempts: int,
    ) -> Lease:
        _check_claim(role, owner, expected_version, lease_seconds)
        _require(type(max_attempts) is int and 1 <= max_attempts <= 10)
        with self._transaction(scope) as tx:
            rows = self._rows(tx, scope, pipeline_id)
            row = rows.get(step.name)
            _require(row, "CONTENDED")
            _require(row["Role"] == role, "ROLE_MISMATCH")
            digest = _inputs(rows, step)
            final_expiry = row["Status"] == "running" and row["Attempts"] >= max_attempts
            if isinstance(self.store, SqlStore):
                _exec(
                    self.store,
                    tx,
                    "ClaimPipelineStep",
                    pipeline_id,
                    step.name,
                    expected_version,
                    owner,
                    lease_seconds,
                    digest,
                    max_attempts,
                )
                row = self._rows(tx, scope, pipeline_id)[step.name]
            else:
                now = as_utc(self.clock.now())
                run = tx["runs"][pipeline_id]
                if (
                    final_expiry
                    and row["Version"] == expected_version
                    and _utc(row["LeaseUntilUtc"]) < now
                ):
                    if (
                        role == "signer"
                        and step.name in ("sign_accept_executable", "sign_accept_forecast")
                        and _fixture_finalized(self.store, scope, pipeline_id, run, step.name)
                    ):
                        # Only renew receipt delivery. The plan already moved the head.
                        row.update(
                            LeaseOwner=owner,
                            LeaseUntilUtc=(now + timedelta(seconds=lease_seconds)).isoformat(),
                            Version=expected_version + 1,
                            InputSha=digest,
                        )
                        return _lease(scope, pipeline_id, row, step.name, completion_only=True)
                    row.update(
                        Status="failed",
                        ErrorCode="EXHAUSTED",
                        Version=expected_version + 1,
                        LeaseOwner=None,
                        LeaseUntilUtc=None,
                        FinishedAtUtc=now.isoformat(),
                    )
                    _cascade(rows, step.name, now)
                    _run_state(run, now)
                else:
                    _claim(row, now, expected_version, owner, lease_seconds, max_attempts)
                    row["InputSha"] = digest
                    run["status"] = "running"
            if row["Status"] == "running":
                return _lease(scope, pipeline_id, row, step.name, completion_only=final_expiry)
        # Persist exhaustion and its dependent cascade before reporting it.
        raise SqlError("EXHAUSTED")

    def check_lease(self, lease: Lease) -> None:
        """Fence a paused signer at durable publication boundaries."""
        with self._transaction(lease.scope) as tx:
            if isinstance(self.store, SqlStore):
                target = self.store.resolve("focus.PipelineStep")
                tx.execute(
                    f"SELECT 1 FROM {target} WHERE PipelineId=%s AND Step=%s "
                    "AND Status='running' AND Version=%s AND Role=%s AND LeaseOwner=%s "
                    "AND LeaseUntilUtc>=SYSUTCDATETIME()",
                    (lease.identifier, lease.step, lease.version, lease.role, lease.owner),
                )
                _require(tx.fetchone(), "LEASE_LOST")
            else:
                row = self._owned(tx, lease)[lease.step]
                _require(
                    row["Status"] == "running"
                    and row["Version"] == lease.version
                    and row["LeaseOwner"] == lease.owner
                    and _utc(row["LeaseUntilUtc"]) >= as_utc(self.clock.now()),
                    "LEASE_LOST",
                )

    def _owned(self, tx, lease):
        _text(lease.owner, 128)
        rows = self._rows(tx, lease.scope, lease.identifier)
        _require(lease.step in rows, "CONTENDED")
        _require(rows[lease.step]["Role"] == lease.role, "ROLE_MISMATCH")
        return rows

    def complete(self, lease: Lease, output_sha: str, receipt: bytes, duration_ms: int) -> None:
        require_hashes(output_sha)
        _payload(receipt)
        _require(type(duration_ms) is int and 0 <= duration_ms < 2**31)
        with self._transaction(lease.scope) as tx:
            row = self._owned(tx, lease)[lease.step]
            body = strict_loads(receipt)
            domain = _week_events(lease.step, lease.role, body)
            refs = (
                body.get("source_run_id") if lease.step == "acquire_admit" else None,
                body.get("plan_id") if lease.step == "sign_accept_executable" else None,
                body.get("plan_id") if lease.step == "sign_accept_forecast" else None,
            )
            for ident, prefix in zip(refs, ("RUN", "PLN", "PLN"), strict=True):
                if ident is not None:
                    require_id(ident, prefix)
            if isinstance(self.store, SqlStore):
                _exec(
                    self.store,
                    tx,
                    "CompletePipelineStep",
                    lease.identifier,
                    lease.step,
                    lease.version,
                    lease.owner,
                    output_sha,
                    bytearray(receipt),
                    duration_ms,
                    None,
                    *refs,
                    domain_events=domain,
                )
                return
            if row["Status"] == "completed":
                _require(
                    (row["OutputSha"], row["ReceiptPayload"]) == (output_sha, receipt.hex()),
                    "IDEMPOTENCY_CONFLICT",
                )
                return
            now = as_utc(self.clock.now())
            _release(row, lease, now, "completed")
            row.update(OutputSha=output_sha, ReceiptPayload=receipt.hex(), DurationMs=duration_ms)
            run = tx["runs"][lease.identifier]
            _run_state(run, now)
            for name, value in zip(
                ("source_run_id", "executable_plan_id", "forecast_plan_id"), refs, strict=True
            ):
                if value is not None:
                    run[name] = value
            for event in _step_events(lease.identifier, lease.step, output_sha, receipt):
                _fixture_event(tx, *event)
            for event in domain:
                _fixture_event(tx, *event)

    def fail(self, lease: Lease, error_code: str, *, retryable: bool, max_attempts: int) -> None:
        _text(error_code, 64)
        _require(type(retryable) is bool and type(max_attempts) is int and 1 <= max_attempts <= 10)
        with self._transaction(lease.scope) as tx:
            rows = self._owned(tx, lease)
            if isinstance(self.store, SqlStore):
                _exec(
                    self.store,
                    tx,
                    "FailPipelineStep",
                    lease.identifier,
                    lease.step,
                    lease.version,
                    lease.owner,
                    error_code,
                    int(retryable),
                    max_attempts,
                )
                return
            row = rows[lease.step]
            now = as_utc(self.clock.now())
            retry = retryable and row["Attempts"] < max_attempts
            code = "EXHAUSTED" if retryable and not retry else error_code
            _release(row, lease, now, "pending" if retry else "failed", code)
            if not retry:
                _cascade(rows, lease.step, now)
                _run_state(tx["runs"][lease.identifier], now)

    def reconcile_outbox(self, scope: str, pipeline_id: str) -> int:
        require_id(pipeline_id, "PIP")
        with self._transaction(scope) as tx:
            if isinstance(self.store, SqlStore):
                proc = self.store.resolve("focus.usp_CompletePipelineStep")
                tx.execute(
                    f"EXEC {proc} %s,NULL,NULL,NULL,NULL,NULL,NULL,@Action='RECONCILE',@ClientScope=%s",
                    (pipeline_id, scope),
                )
                return tx.fetchone()[0]
            rows = self._rows(tx, scope, pipeline_id)
            _require(rows, "CONTENDED")
            count = 0
            for row in sorted(rows.values(), key=lambda r: r["Ordinal"]):
                if row["Status"] == "completed":
                    for event in _step_events(
                        pipeline_id, row["Step"], row["OutputSha"], _payload(row["ReceiptPayload"])
                    ):
                        count += _fixture_event(tx, *event)
            return count

    def late_risk(self, scope: str, pipeline_id: str) -> bool:
        """App calls inside its alert window. Recheck completion while locked."""
        require_id(pipeline_id, "PIP")
        _text(scope, 128, unicode=True)
        stage = digest_id("STG", (scope, pipeline_id + ":EXECUTABLE"))
        # Finalize commits before the signer's step receipt. Serialize against
        # the exact stage in that gap. A later retry under a different key
        # can also have finalized this same shift after the first run failed.
        guard = (
            self.store.transaction("publication:" + scope)
            if isinstance(self.store, FixtureStore)
            else nullcontext()
        )
        with guard as publication, self._transaction(scope) as tx:
            steps = self._rows(tx, scope, pipeline_id)
            sign = steps.get("sign_accept_executable")
            if not sign or sign["Status"] == "completed":
                return False
            key = f"pipeline:{pipeline_id}:late_risk"
            payload = {"pipeline_id": pipeline_id}
            if isinstance(self.store, FixtureStore):
                history = publication.get("history", {}).get("EXECUTABLE", ())
                run = tx["runs"][pipeline_id]
                shift = [run["shift_date"], run["shift_number"]]
                targets = publication.get("target_shifts", {})
                if any(
                    publication["plans"][r["plan_id"]]["stage_id"] == stage
                    or targets.get(r["plan_id"]) == shift
                    for r in history
                ):
                    return False
                return _fixture_event(tx, key, "pipeline.late_risk", payload)
            runs = self.store.resolve("focus.PipelineRun")
            plans = self.store.resolve("focus.PublishedPlan")
            history = self.store.resolve("focus.PlanHeadHistory")
            step_table = self.store.resolve("focus.PipelineStep")
            outbox = self.store.resolve("focus.Outbox")
            raw = canonical_bytes(payload)
            tx.execute(
                f"INSERT {outbox}(ScopeKey,DedupeKey,Topic,ContentSha,Payload) "
                "SELECT %s,%s,'pipeline.late_risk',%s,%s "
                f"WHERE EXISTS(SELECT 1 FROM {step_table} WITH (UPDLOCK,HOLDLOCK) "
                "WHERE PipelineId=%s AND Step='sign_accept_executable' AND Status<>'completed') "
                f"AND NOT EXISTS(SELECT 1 FROM {plans} p WITH (HOLDLOCK) "
                f"JOIN {history} h WITH (HOLDLOCK) ON h.PlanId=p.PlanId "
                f"JOIN {runs} r ON r.ScopeKey=h.ScopeKey AND r.PipelineId=%s "
                "WHERE h.ScopeKey=%s AND h.Purpose='EXECUTABLE' AND p.Purpose='EXECUTABLE' "
                "AND (p.StageId=%s OR (p.PlannedForShiftDate=r.TargetShiftDate "
                "AND p.PlannedForShiftNumber=r.TargetShiftNumber))) "
                f"AND NOT EXISTS(SELECT 1 FROM {outbox} WITH (UPDLOCK,HOLDLOCK) WHERE ScopeKey=%s AND DedupeKey=%s); SELECT @@ROWCOUNT",
                (
                    scope,
                    key,
                    sha256(raw).hexdigest(),
                    bytearray(raw),
                    pipeline_id,
                    pipeline_id,
                    scope,
                    stage,
                    scope,
                    key,
                ),
            )
            return bool(tx.fetchone()[0])

    def outbox_for(self, scope: str, pipeline_id: str) -> tuple[OutboxEvent, ...]:
        require_id(pipeline_id, "PIP")
        if isinstance(self.store, FixtureStore):
            return tuple(
                event
                for event in self._outbox(scope, pending_only=False, include_observations=False)
                if event.key.startswith(f"pipeline:{pipeline_id}:")
            )
        with self._transaction(scope) as tx:
            proc = self.store.resolve("focus.usp_CompletePipelineStep")
            tx.execute(
                f"EXEC {proc} %s,NULL,NULL,NULL,NULL,NULL,NULL,@Action='OUTBOX',@ClientScope=%s",
                (pipeline_id, scope),
            )
            return tuple(
                OutboxEvent(key, topic, _payload(raw, digest), _utc(at), actor)
                for key, topic, raw, digest, at, actor in tx.fetchall()
            )

    def outbox(self, scope: str, *, pending_only: bool = False) -> tuple[OutboxEvent, ...]:
        return self._outbox(scope, pending_only=pending_only, include_observations=True)

    def _outbox(self, scope, *, pending_only, include_observations):
        with self._read(scope) as tx:
            if isinstance(self.store, SqlStore):
                query = (
                    f"SELECT DedupeKey,Topic,Payload,ContentSha,DeliveredAtUtc,DeliveredBy "
                    f"FROM {self.store.resolve('focus.Outbox')} WHERE {_SCOPE}"
                )
                if pending_only:
                    query += " AND DeliveredAtUtc IS NULL"
                tx.execute(query + " ORDER BY OutboxId", (scope, scope))
                rows = tx.fetchall()
            else:
                pairs = sorted(tx.get("outbox", {}).items(), key=lambda kv: kv[1]["ordinal"])
                if include_observations:
                    # Observation receipts and their events commit under one HEAD.
                    events = self.store.get("observations:" + scope).get("outbox", {})
                    pairs.extend(sorted(events.items(), key=lambda kv: kv[1]["ordinal"]))
                rows = [
                    (k, v["topic"], v["payload"], v["sha"], v["delivered_at"], v["delivered_by"])
                    for k, v in pairs
                    if not pending_only or v["delivered_at"] is None
                ]
            return tuple(
                OutboxEvent(k, t, _payload(raw, digest), _utc(at), actor)
                for k, t, raw, digest, at, actor in rows
            )

    def mark_delivered(self, scope: str, key: str, dispatcher: str, at: datetime) -> bool:
        _text(key, 256)
        _text(dispatcher, 128)
        at = as_utc(at)
        if isinstance(self.store, FixtureStore) and key.startswith("observations:"):
            _text(scope, 128, unicode=True)
            transaction = self.store.transaction("observations:" + scope)
        else:
            transaction = self._transaction(scope)
        with transaction as tx:
            if isinstance(self.store, SqlStore):
                table = self.store.resolve("focus.Outbox")
                # The append-only trigger treats an UPDATE affecting zero rows
                # like a delete. Lock the pending event before issuing an UPDATE.
                tx.execute(
                    f"SELECT OutboxId, DedupeKey FROM {table} WITH (UPDLOCK,HOLDLOCK) "
                    f"WHERE {_SCOPE} AND DedupeKey=%s AND DeliveredAtUtc IS NULL",
                    (scope, scope, key),
                )
                pending = tx.fetchone()
                if pending is None or pending[1] != key:
                    return False
                tx.execute(
                    f"UPDATE {table} SET DeliveredAtUtc=%s, DeliveredBy=%s WHERE OutboxId=%s",
                    (_stamp(at), dispatcher, pending[0]),
                )
                return True
            event = tx.get("outbox", {}).get(key)
            if event is None or event["delivered_at"] is not None:
                return False
            event.update(delivered_at=at.isoformat(), delivered_by=dispatcher)
            return True
