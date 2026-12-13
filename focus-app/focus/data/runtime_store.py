"""Durable command, pipeline and outbox repositories. No handlers or live wiring here."""

from __future__ import annotations

import re
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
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


def _exec(store, cur, name, *args):
    proc = store.resolve("focus.usp_" + name)
    cur.execute(f"EXEC {proc} " + ",".join(["%s"] * len(args)), args)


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


class WorkerRepository(WorkerRuns, Protocol):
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
        self, lease: Lease, status: str, receipt: bytes, *, error_code: str | None = None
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


def _lease(scope, identifier, row, step=None):
    return Lease(
        scope,
        identifier,
        row["Role"],
        row["LeaseOwner"],
        row["Version"],
        _utc(row["LeaseUntilUtc"]),
        row["Attempts"],
        step,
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
                return Lease(scope, run_id, role, owner, version, _utc(until), attempts)
            row = self._read(tx, scope, run_id)
            _require(row, "CONTENDED")
            _require(row["Role"] == role, "ROLE_MISMATCH")
            _run(row)
            _claim(
                row,
                as_utc(self.clock.now()),
                expected_version,
                owner,
                lease_seconds,
                row["MaxAttempts"],
            )
            return _lease(scope, run_id, row)

    def finish(
        self, lease: Lease, status: str, receipt: bytes, *, error_code: str | None = None
    ) -> None:
        _require(lease.step is None and status in ("completed", "failed", "cancelled"))
        _require((status == "failed") == (error_code is not None))
        if error_code is not None:
            _text(error_code, 64)
        _text(lease.owner, 128)
        digest = sha256(_payload(receipt)).hexdigest()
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
                    bytearray(receipt),
                    error_code,
                    lease.scope,
                    lease.role,
                )
                return
            row = self._read(tx, lease.scope, lease.identifier)
            _require(row, "CONTENDED")
            _require(row["Role"] == lease.role, "ROLE_MISMATCH")
            if row["Status"] in ("completed", "failed", "cancelled"):
                _require(
                    row["Status"] == status
                    and row["ResultSha"] == digest
                    and row["ResultReceipt"] == receipt.hex()
                    and row["ErrorCode"] == error_code,
                    "IDEMPOTENCY_CONFLICT",
                )
            else:
                _release(row, lease, as_utc(self.clock.now()), status, error_code)
                row.update(ResultSha=digest, ResultReceipt=receipt.hex())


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


@dataclass(frozen=True, slots=True)
class OutboxEvent:
    key: str
    topic: str
    payload: bytes = field(repr=False)
    delivered_at: datetime | None
    delivered_by: str | None


class PipelineRepository(Protocol):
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
        with self._transaction(r.scope) as tx:
            if isinstance(self.store, SqlStore):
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
                _require(runs[pid]["payload"] == r.payload.hex(), "IDEMPOTENCY_CONFLICT")
                return True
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
        with self._transaction(scope) as tx:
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
                _claim(
                    row, as_utc(self.clock.now()), expected_version, owner, lease_seconds, max_attempts
                )
                row["InputSha"] = digest
                tx["runs"][pipeline_id]["status"] = "running"
            return _lease(scope, pipeline_id, row, step.name)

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
                )
                return
            if row["Status"] == "completed":
                _require(
                    (row["OutputSha"], row["ReceiptPayload"]) == (output_sha, receipt.hex()),
                    "IDEMPOTENCY_CONFLICT",
                )
                return
            _release(row, lease, as_utc(self.clock.now()), "completed")
            row.update(OutputSha=output_sha, ReceiptPayload=receipt.hex(), DurationMs=duration_ms)
            events = tx.setdefault("outbox", {})
            key = f"pipeline:{lease.identifier}:{lease.step}"
            _require(key not in events, "IDEMPOTENCY_CONFLICT")
            raw = canonical_bytes(
                {"output_sha": output_sha, "pipeline_id": lease.identifier, "step": lease.step}
            )
            events[key] = {
                "topic": "step.completed",
                "payload": raw.hex(),
                "sha": sha256(raw).hexdigest(),
                "delivered_at": None,
                "delivered_by": None,
                "ordinal": len(events),
            }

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

    def outbox(self, scope: str, *, pending_only: bool = False) -> tuple[OutboxEvent, ...]:
        with self._transaction(scope) as tx:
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
        with self._transaction(scope) as tx:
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
