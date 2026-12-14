"""Append-only source captures, immutable policy revisions and scoped source heads.

The acquisition worker owns admission decisions and manifest construction. The
repository owns write ordering, idempotency, byte integrity and publication of
the source head. Reading a run header never transfers the compressed captures.
"""

from __future__ import annotations

from base64 import b64decode, b64encode
from collections.abc import Callable, Sequence
from copy import copy
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal, Protocol

from focus.clock import Clock, SystemClock
from focus.codec import Record, canonical_bytes, decode_canonical, strict_loads
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data.fixture_store import FixtureStore
from focus.data.payloads import PayloadError, decode_gzip
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError, bulk_insert
from focus.data.sql_store import SqlStore, require_exact_scope
from focus.ids import require_id
from focus.policy import Policy, load_policy, policy_hashes
from focus.runtime import SourceHead
from focus.timebase import as_utc


@dataclass(frozen=True, slots=True)
class BeginResult:
    run_id: str
    replayed: bool
    status: str


@dataclass(frozen=True, slots=True)
class StoredDataset:
    dataset: SourceDataset
    rows_gz: bytes | None
    receipt: bytes
    source_max_load_utc: datetime | None

    def verified_bytes(self, max_bytes: int) -> bytes:
        return _verify(self.dataset, self.rows_gz, max_bytes)


@dataclass(frozen=True, slots=True)
class RunEvidence:
    policy_id: str
    code_ref: str
    actor: str
    skew_minutes: Decimal | None
    manifest: bytes | None
    reject_code: str | None
    reject_detail: bytes | None


@dataclass(frozen=True, slots=True)
class ReadinessGap(Record):
    code: str
    scope: Literal["RUN", "DATASET", "POLICY", "LINE", "JOB", "PERSON", "TEAM", "AIRCRAFT"]
    effect: Literal["BLOCKS_RUN", "BLOCKS_EXECUTABLE", "BLOCKS_ALL_PLANS", "CONDITIONAL", "INFO"]
    detail: str
    dataset: str | None = None
    decision_ref: str | None = None
    line: int | None = None
    entity_key: str | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.code, 64)
        _text(self.detail, 400, unicode=True)
        if self.dataset is not None:
            _text(self.dataset, 64)
        if self.decision_ref is not None:
            _text(self.decision_ref, 16)
        if self.entity_key is not None:
            _text(self.entity_key, 256, unicode=True)
        if self.line is not None and not -(2**31) <= self.line < 2**31:
            raise SqlError("INVALID_INTEGER")


class PolicyRepository(Protocol):
    def register(self, policy: Policy) -> None: ...


class SourceRunRepository(Protocol):
    def begin(self, run: SourceRun, *, policy_id: str, code_ref: str, actor: str) -> BeginResult: ...
    def put_dataset(
        self,
        ds: SourceDataset,
        rows_gz: bytes | None,
        *,
        receipt: bytes,
        source_max_load_utc: datetime | None = None,
    ) -> None: ...
    def put_gaps(self, run_id: str, gaps: Sequence[ReadinessGap]) -> None: ...
    def complete(self, run_id: str, manifest: bytes, skew_minutes: Decimal) -> None: ...
    def reject(self, run_id: str, code: str, detail: bytes) -> None: ...
    def promote(
        self, scope: str, run_id: str, expected_version: int, *, actor: str = "source"
    ) -> int: ...
    def head(self, scope: str) -> SourceHead | None: ...
    def read_run(self, run_id: str) -> SourceRun: ...
    def read_evidence(self, run_id: str) -> RunEvidence: ...
    def read_datasets(
        self,
        run_id: str,
        *,
        names: frozenset[str] | None = None,
        on_verified: Callable[[StoredDataset, bytes], None] | None = None,
    ) -> list[StoredDataset]: ...
    def read_gaps(self, run_id: str) -> list[ReadinessGap]: ...


def _text(value: str, length: int, *, unicode: bool = False) -> None:
    # Stored procedure parameters can otherwise truncate a key before checking it.
    if type(value) is not str or not value.strip() or "\0" in value:
        raise SqlError("INVALID_TEXT")
    if value.isascii():
        units = len(value)
    elif not unicode:
        raise SqlError("UNVERIFIED_CODEPAGE")
    else:
        units = len(value.encode("utf-16-le")) // 2
    if units > length:
        raise SqlError("INVALID_LENGTH")


def _decimal(value: Decimal) -> None:
    if (
        type(value) is not Decimal
        or not value.is_finite()
        or abs(value) >= 10_000_000
        or value != round(value, 2)
    ):
        raise SqlError("INVALID_DECIMAL")


def _sql_stamp(value: datetime) -> str:
    # Passing a datetime to pymssql can round through SQL Server's DATETIME.
    return as_utc(value).replace(tzinfo=None).isoformat(timespec="microseconds")


def _instant(value: datetime) -> datetime:
    return parse_datetime(value).replace(tzinfo=UTC)


def _json(value: object) -> Any:
    return strict_loads(canonical_bytes(value))


def _fixture_gaps(items: list[ReadinessGap]) -> list[dict]:
    """Detach validated scalar rows without a second fleet-sized JSON buffer."""
    names = sorted(f.name for f in fields(ReadinessGap) if f.init)
    rows = []
    for gap in items:
        if type(gap) is not ReadinessGap:
            return _json(items)
        row = {}
        for name in names:
            value = getattr(gap, name)
            if type(value) is str and not value.isascii():
                # Keep the codec's strict Unicode checks for non-ASCII text.
                row = _json(gap)
                break
            if value is not None and type(value) not in (str, int):
                return _json(items)
            row[name] = value
        rows.append(row)
    return rows


def _read[T](value: object, schema: type[T]) -> T:
    return decode_canonical(canonical_bytes(value), schema)


def _document(data: bytes) -> dict[str, Any]:
    if type(data) is not bytes:
        raise SqlError("INVALID_BINARY")
    try:
        doc = strict_loads(data)
    except ValueError:
        raise SqlError("NONCANONICAL_PAYLOAD") from None
    if type(doc) is not dict or canonical_bytes(doc) != data:
        raise SqlError("NONCANONICAL_PAYLOAD")
    return doc


def _verify(ds: SourceDataset, rows_gz: bytes | None, max_bytes: int) -> bytes:
    if ds.rows_captured == 0:
        if rows_gz is not None:
            raise SqlError("DATASET_READBACK_INVALID")
        if ds.content_sha != sha256(b"").hexdigest():
            raise SqlError("DATASET_HASH_MISMATCH")
        return b""
    if not rows_gz:
        raise SqlError("DATASET_READBACK_INVALID")
    try:
        data = decode_gzip(rows_gz, ds.content_sha, max_bytes=max_bytes)
    except PayloadError as exc:
        if exc.code == "PAYLOAD_SHA_MISMATCH":
            raise SqlError("DATASET_HASH_MISMATCH") from None
        raise SqlError("DATASET_READBACK_INVALID") from None
    if data.count(b"\n") != ds.rows_captured or not data.endswith(b"\n"):
        raise SqlError("DATASET_READBACK_INVALID")
    return data


def _check_resume(prior: SourceDataset, current: SourceDataset) -> None:
    # Capture time may advance on a restart. Retain the first receipt and clock.
    if replace(prior, captured_at=current.captured_at) != current:
        raise SqlError("CAPTURE_RESUME_MISMATCH")


def _check_capturing(status: str | None) -> None:
    if status is None:
        raise SqlError("SOURCE_RUN_NOT_FOUND")
    if status != "CAPTURING":
        raise SqlError("SOURCE_RUN_SEALED")


def _lock_capture(store: SqlStore, cursor: Any, run_id: str) -> None:
    # Use the same lock order as usp_CompleteSourceRun. A concurrent seal waits
    # for the entire insert (including a multi-batch gap list) to commit.
    cursor.execute(
        f"SELECT Status FROM {store.resolve('focus.SourceRun')} WITH (UPDLOCK,HOLDLOCK) WHERE SourceRunId=%s",
        (run_id,),
    )
    row = cursor.fetchone()
    _check_capturing(row[0] if row else None)


_DS_FIELDS = (
    "SourceDatasetId,SourceRunId,DatasetName,SourceObject,Mandatory,ReceiptStatus,"
    "RowsCaptured,QuerySha,SchemaSha,ContentSha,CapturedAtUtc,SourceTimezone,FreshnessHours"
)
_GAP_FIELDS = (
    "GapCode",
    "Scope",
    "Effect",
    "Detail",
    "DatasetName",
    "DecisionRef",
    "LineNumber",
    "EntityKey",
)


def _dataset(row: tuple) -> SourceDataset:
    return SourceDataset(*row[:4], bool(row[4]), *row[5:10], _instant(row[10]), *row[11:13])


def _sql_gaps(store: SqlStore, cursor: Any, run_id: str) -> list[ReadinessGap]:
    cursor.execute(
        f"SELECT {','.join(_GAP_FIELDS)} FROM {store.resolve('focus.ReadinessGap')} WHERE SourceRunId=%s ORDER BY GapSeq",
        (run_id,),
    )
    return [ReadinessGap(*row) for row in cursor.fetchall()]


def _policy_key(doc: dict) -> tuple:
    return (doc["policy_key"], doc["scope"], doc["purpose"], doc["revision"])


def _fixture_run(state: dict, run_id: str) -> SourceRun:
    if not state:
        raise SqlError("SOURCE_RUN_NOT_FOUND")
    datasets = tuple(
        _read(entry["dataset"], SourceDataset) for _, entry in sorted(state["datasets"].items())
    )
    run = replace(_read(state["run"], SourceRun), datasets=datasets)
    if run.id != run_id:
        raise SqlError("SOURCE_RUN_NOT_FOUND")
    return run


def _fixture_evidence(state: dict) -> RunEvidence:
    if not state:
        raise SqlError("SOURCE_RUN_NOT_FOUND")
    evidence = RunEvidence(
        state["policy_id"],
        state["code_ref"],
        state["actor"],
        Decimal(state["skew_minutes"]) if state["skew_minutes"] is not None else None,
        canonical_bytes(state["manifest"]) if state["manifest"] is not None else None,
        state["reject_code"],
        canonical_bytes(state["reject_detail"]) if state["reject_detail"] is not None else None,
    )
    digest = state["run"]["manifest_sha"]
    return _checked_evidence(evidence, digest)


def _checked_evidence(evidence: RunEvidence, digest: str | None) -> RunEvidence:
    if evidence.manifest is not None and sha256(evidence.manifest).hexdigest() != digest:
        raise SqlError("MANIFEST_HASH_MISMATCH")
    return evidence


def _rebuild_reader(repo: SourceRunRepository, run_id: str) -> SourceRunRepository:
    """Bind just one source reconstruction to a fresh, detached fixture revision."""
    if type(repo) is not Sources or not isinstance(repo.store, FixtureStore):
        return repo
    require_id(run_id, "RUN")
    # get() verifies the entire revision, including readiness gaps. Keep
    # only metadata while decompressing captures. Admission independently
    # reconstructs all gaps from those captures.
    state = {k: v for k, v in repo.store.get("source:" + run_id).items() if k != "gaps"}
    reader = copy(repo)
    reader._revision = run_id, state
    return reader


def _check_seal(manifest, skew_minutes):
    _decimal(skew_minutes)
    if skew_minutes < 0:
        raise SqlError("INVALID_CAPTURE_SKEW")
    return _document(manifest), sha256(manifest).hexdigest()


class Sources:
    """Repository bound to a single store. There is no SQL-to-file fallback."""

    def __init__(
        self,
        store: FixtureStore | SqlStore,
        *,
        clock: Clock | None = None,
        max_dataset_bytes: int = 2**31 - 1,
    ):
        self.store = store
        self.clock = clock if clock is not None else SystemClock()
        self.max_dataset_bytes = max_dataset_bytes
        self._revision: tuple[str, dict] | None = None

    def _fixture_metadata(self, run_id: str) -> dict:
        if self._revision is not None and self._revision[0] == run_id:
            return self._revision[1]
        return self.store.get("source:" + run_id)

    def register(self, policy: Policy) -> None:
        """P01-07, A-04. Register an exact merged demonstration revision once."""
        raw = canonical_bytes(policy.content_document)
        doc = strict_loads(raw)
        key = (policy.policy_key, policy.scope, policy.purpose, policy.revision)
        if (
            policy.mode != "fixture"
            or doc["mode"] != policy.mode
            or _policy_key(doc) != key
            or policy_hashes(doc) != (policy.semantic_sha, policy.content_sha)
        ):
            raise SqlError("INVALID_POLICY")
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("policies") as state:
                policies = state.setdefault("policies", {})
                if policy.policy_id in policies:
                    if policies[policy.policy_id] != doc:
                        raise SqlError("POLICY_REVISION_CONFLICT")
                    return
                if any(_policy_key(p) == key for p in policies.values()):
                    raise SqlError("POLICY_REVISION_CONFLICT")
                policies[policy.policy_id] = doc
            return

        table = self.store.resolve("focus.Policy")
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT PolicyId,ContentSha,SemanticSha,Payload FROM {table} WITH (UPDLOCK,HOLDLOCK) "
                "WHERE (PolicyKey=%s AND ScopeKey=%s AND Purpose=%s AND Revision=%s) OR PolicyId=%s",
                (*key, policy.policy_id),
            )
            rows = cur.fetchall()
            if rows:
                if rows != [(policy.policy_id, policy.content_sha, policy.semantic_sha, raw)]:
                    raise SqlError("POLICY_REVISION_CONFLICT")
                return
            end = doc["effective_to_utc"]
            cur.execute(
                f"INSERT INTO {table} (PolicyId,PolicyKey,ScopeKey,Purpose,Revision,Status,"
                "EffectiveFromUtc,EffectiveToUtc,ContentSha,SemanticSha,Payload) "
                "VALUES (%s,%s,%s,%s,%s,'DEMONSTRATION',%s,%s,%s,%s,%s)",
                (
                    policy.policy_id,
                    *key,
                    _sql_stamp(datetime.fromisoformat(doc["effective_from_utc"])),
                    _sql_stamp(datetime.fromisoformat(end)) if end else None,
                    policy.content_sha,
                    policy.semantic_sha,
                    bytearray(raw),
                ),
            )

    def begin(self, run: SourceRun, *, policy_id: str, code_ref: str, actor: str) -> BeginResult:
        require_id(policy_id, "POL")
        _text(run.scope, 128, unicode=True)
        _text(run.idempotency_key, 128)
        _text(code_ref, 80)
        _text(actor, 128, unicode=True)
        if run.status != "CAPTURING" or run.capture_end or run.datasets or run.manifest_sha:
            raise SqlError("INVALID_SOURCE_RUN")
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("source:" + run.id) as state:
                if state:
                    stored = _read(state["run"], SourceRun)
                    if (stored.mode, stored.cutoff, state["policy_id"]) != (
                        run.mode,
                        run.cutoff,
                        policy_id,
                    ):
                        raise SqlError("IDEMPOTENCY_CONFLICT")
                    return BeginResult(run.id, True, stored.status)
                if run.mode != "FIXTURE":
                    raise SqlError("FIXTURE_MODE_REQUIRED")
                if policy_id not in self.store.get("policies").get("policies", {}):
                    raise SqlError("POLICY_NOT_REGISTERED")
                state.update(
                    run=_json(replace(run, capture_start=self.clock.now())),
                    policy_id=policy_id,
                    code_ref=code_ref,
                    actor=actor,
                    datasets={},
                    gaps=[],
                    skew_minutes=None,
                    manifest=None,
                    reject_code=None,
                    reject_detail=None,
                )
                return BeginResult(run.id, False, run.status)
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT 1 FROM {self.store.resolve('focus.Policy')} WHERE PolicyId=%s", (policy_id,)
            )
            if not cur.fetchone():
                # A replay must report changed inputs even when the newly
                # supplied revision has not been registered on this server.
                cur.execute(
                    f"SELECT 1 FROM {self.store.resolve('focus.SourceRun')} WHERE SourceRunId=%s",
                    (run.id,),
                )
                if cur.fetchone():
                    raise SqlError("IDEMPOTENCY_CONFLICT")
                raise SqlError("POLICY_NOT_REGISTERED")
            proc = self.store.resolve("focus.usp_BeginSourceRun")
            cur.execute(
                f"DECLARE @r bit; EXEC {proc} %s,%s,%s,%s,%s,%s,%s,%s,@r OUTPUT; "
                f"SELECT @r,Status,Mode,CutoffUtc,PolicyId FROM {self.store.resolve('focus.SourceRun')} WHERE SourceRunId=%s",
                (
                    run.id,
                    run.scope,
                    run.idempotency_key,
                    run.mode,
                    _sql_stamp(run.cutoff),
                    policy_id,
                    code_ref,
                    actor,
                    run.id,
                ),
            )
            replayed, status, mode, cutoff, policy = cur.fetchone()
            if (mode, _instant(cutoff), policy) != (run.mode, run.cutoff, policy_id):
                raise SqlError("IDEMPOTENCY_CONFLICT")
            # Check after the replay contract. A new wrong-mode insertion
            # remains inside this transaction and rolls back with the error.
            if self.store.factory.settings.mode == "fixture" and mode != "FIXTURE":
                raise SqlError("FIXTURE_MODE_REQUIRED")
            return BeginResult(run.id, bool(replayed), status)

    def put_dataset(
        self,
        ds: SourceDataset,
        rows_gz: bytes | None,
        *,
        receipt: bytes,
        source_max_load_utc: datetime | None = None,
    ) -> None:
        _text(ds.name, 64)
        _text(ds.source_object, 256, unicode=True)
        if ds.source_timezone is not None:
            _text(ds.source_timezone, 64)
        if ds.freshness_hours is not None:
            _decimal(ds.freshness_hours)
        if source_max_load_utc is not None:
            source_max_load_utc = as_utc(source_max_load_utc)
        receipt_doc = _document(receipt)
        _verify(ds, rows_gz, self.max_dataset_bytes)
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("source:" + ds.run_id) as state:
                _check_capturing(state.get("run", {}).get("status"))
                datasets = state["datasets"]
                if ds.name in datasets:
                    _check_resume(_read(datasets[ds.name]["dataset"], SourceDataset), ds)
                    return
                # A revision of run metadata never rewrites all earlier large
                # gzip blobs. A crash before the run commit leaves no reference.
                if rows_gz:
                    with self.store.transaction(
                        "capture:" + ds.id + ":" + sha256(rows_gz).hexdigest()
                    ) as blob:
                        blob["gzip"] = b64encode(rows_gz).decode("ascii")
                datasets[ds.name] = {
                    "dataset": _json(ds),
                    "receipt": receipt_doc,
                    "gzip_sha": sha256(rows_gz).hexdigest() if rows_gz else None,
                    "source_max_load_utc": _json(source_max_load_utc),
                }
            return

        table = self.store.resolve("focus.SourceDataset")
        with self.store.transaction() as cur:
            _lock_capture(self.store, cur, ds.run_id)
            cur.execute(
                f"SELECT {_DS_FIELDS} FROM {table} WHERE SourceRunId=%s AND DatasetName=%s",
                (ds.run_id, ds.name),
            )
            prior = cur.fetchone()
            if prior:
                _check_resume(_dataset(prior), ds)
                return
            cur.execute(
                f"INSERT INTO {table} ({_DS_FIELDS},SourceMaxLoadUtc,CompleteReceipt,PayloadGzip) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (
                    ds.id,
                    ds.run_id,
                    ds.name,
                    ds.source_object,
                    ds.mandatory,
                    ds.receipt_status,
                    ds.rows_captured,
                    ds.query_sha,
                    ds.schema_sha,
                    ds.content_sha,
                    _sql_stamp(ds.captured_at),
                    ds.source_timezone,
                    ds.freshness_hours,
                    _sql_stamp(source_max_load_utc) if source_max_load_utc else None,
                    bytearray(receipt),
                    bytearray(rows_gz) if rows_gz else None,
                ),
            )

    def put_gaps(self, run_id: str, gaps: Sequence[ReadinessGap]) -> None:
        require_id(run_id, "RUN")
        items = list(gaps)
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("source:" + run_id) as state:
                _check_capturing(state.get("run", {}).get("status"))
                incoming = _fixture_gaps(items)
                if state["gaps"] and state["gaps"] != incoming:
                    raise SqlError("CAPTURE_RESUME_MISMATCH")
                state["gaps"] = incoming
            return
        with self.store.transaction() as cur:
            self._store_gaps(cur, run_id, items)

    def _store_gaps(self, cur, run_id, items):
        _lock_capture(self.store, cur, run_id)
        prior = _sql_gaps(self.store, cur, run_id)
        if prior:
            if prior != items:
                raise SqlError("CAPTURE_RESUME_MISMATCH")
            return
        columns = ("SourceRunId", "GapSeq", *_GAP_FIELDS)
        rows = (
            dict(
                zip(
                    columns,
                    (
                        run_id,
                        i,
                        g.code,
                        g.scope,
                        g.effect,
                        g.detail,
                        g.dataset,
                        g.decision_ref,
                        g.line,
                        g.entity_key,
                    ),
                    strict=True,
                )
            )
            for i, g in enumerate(items, 1)
        )
        bulk_insert(
            cur, self.store.catalog, "focus.ReadinessGap", rows, columns=columns, common_id=run_id
        )

    def complete(self, run_id: str, manifest: bytes, skew_minutes: Decimal) -> None:
        require_id(run_id, "RUN")
        doc, digest = _check_seal(manifest, skew_minutes)
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("source:" + run_id) as state:
                if not state:
                    raise SqlError("SOURCE_RUN_NOT_FOUND")
                run = _read(state["run"], SourceRun)
                if run.status == "COMPLETE":
                    if digest != run.manifest_sha:
                        raise SqlError("SOURCE_RUN_ALREADY_COMPLETE_WITH_DIFFERENT_MANIFEST")
                    return
                if run.status != "CAPTURING":
                    raise SqlError("ONLY_A_CAPTURING_RUN_CAN_COMPLETE")
                admitted = {"ROWS", "CERTIFIED_EMPTY"}
                found_cs = False
                for entry in state["datasets"].values():
                    ds = entry["dataset"]
                    if ds["receipt_status"] in admitted:
                        found_cs |= ds["name"] == "cs_windows"
                    elif ds["mandatory"]:
                        raise SqlError("MANDATORY_DATASET_NOT_CAPTURED")
                if not found_cs:
                    raise SqlError("CS_WINDOWS_NOT_IN_RUN")
                state.update(
                    run=_json(
                        replace(
                            run, status="COMPLETE", capture_end=self.clock.now(), manifest_sha=digest
                        )
                    ),
                    manifest=doc,
                    skew_minutes=str(skew_minutes),
                )
            return
        with self.store.transaction() as cur:
            self._seal(cur, run_id, digest, manifest, skew_minutes)

    def _seal(self, cur, run_id, digest, manifest, skew_minutes):
        cur.execute(
            f"EXEC {self.store.resolve('focus.usp_CompleteSourceRun')} %s,%s,%s,%s",
            (run_id, digest, bytearray(manifest), skew_minutes),
        )

    def write_and_seal(self, run_id, gaps, wait):
        """Fixture-only. Either gaps and the source seal commit together, or neither does."""
        require_id(run_id, "RUN")
        if (
            not isinstance(self.store, SqlStore)
            or self.store.factory.settings.mode != "fixture"
            or self.store.factory.settings.role != "source"
            or type(gaps) is not tuple
        ):
            raise SqlError("DISPOSABLE_REPLICA_REQUIRED")
        with self.store.transaction() as cur:
            self._store_gaps(cur, run_id, list(gaps))
            manifest, skew = wait()
            doc, digest = _check_seal(manifest, skew)
            if (
                doc.get("run_id") != run_id
                or doc.get("mode") != "FIXTURE"
                or doc.get("scope_key") != self.store.factory.settings.scope_key
            ):
                raise SqlError("SOURCE_MANIFEST_MISMATCH")
            self._seal(cur, run_id, digest, manifest, skew)

    def reject(self, run_id: str, code: str, detail: bytes) -> None:
        require_id(run_id, "RUN")
        _text(code, 64)
        doc = _document(detail)
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("source:" + run_id) as state:
                if not state or state["run"]["status"] == "COMPLETE":
                    raise SqlError("ONLY_A_CAPTURING_RUN_CAN_BE_REJECTED")
                run = _read(state["run"], SourceRun)
                if run.status == "CAPTURING":
                    state.update(
                        run=_json(replace(run, status="REJECTED", capture_end=self.clock.now())),
                        reject_code=code,
                        reject_detail=doc,
                    )
            return
        with self.store.transaction() as cur:
            cur.execute(
                f"EXEC {self.store.resolve('focus.usp_RejectSourceRun')} %s,%s,%s",
                (run_id, code, bytearray(detail)),
            )

    def promote(self, scope: str, run_id: str, expected_version: int, *, actor: str = "source") -> int:
        require_id(run_id, "RUN")
        _text(scope, 128, unicode=True)
        _text(actor, 128, unicode=True)
        if type(expected_version) is not int or not 0 <= expected_version < 2**63 - 1:
            raise SqlError("INVALID_INTEGER")
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("source-head:" + scope) as state:
                row = self.store.get("source:" + run_id).get("run")
                if not row or row["status"] != "COMPLETE" or row["scope"] != scope:
                    raise SqlError("HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE")
                if row["mode"] != "FIXTURE":
                    raise SqlError("FIXTURE_MODE_REQUIRED")
                current = _read(state["head"], SourceHead) if state else None
                if current and current.run_id == run_id:
                    return current.version
                if (current.version if current else 0) != expected_version:
                    raise SqlError("SOURCE_HEAD_VERSION_CONFLICT")
                cutoff = _read(row["cutoff"], datetime)
                if current and cutoff < current.cutoff_utc:
                    raise SqlError("SOURCE_HEAD_ONLY_MOVES_FORWARD_IN_CUTOFF_TIME")
                head = SourceHead(run_id, expected_version + 1, cutoff, self.clock.now())
                state.update(head=_json(head), actor=actor)
                return head.version
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey,Mode FROM {self.store.resolve('focus.SourceRun')} WHERE SourceRunId=%s AND Status='COMPLETE'",
                (run_id,),
            )
            row = cur.fetchone()
            if row is None or row[0] != scope:
                raise SqlError("HEAD_REQUIRES_COMPLETE_RUN_OF_THIS_SCOPE", 51111)
            if self.store.factory.settings.mode == "fixture" and row[1] != "FIXTURE":
                raise SqlError("FIXTURE_MODE_REQUIRED")
            require_exact_scope(cur, self.store, "focus.SourceHead", scope)
            proc = self.store.resolve("focus.usp_PromoteSourceHead")
            cur.execute(
                f"DECLARE @v bigint; EXEC {proc} %s,%s,%s,%s,@v OUTPUT; SELECT @v",
                (scope, run_id, expected_version, actor),
            )
            return cur.fetchone()[0]

    def head(self, scope: str) -> SourceHead | None:
        _text(scope, 128, unicode=True)
        if isinstance(self.store, FixtureStore):
            state = self.store.get("source-head:" + scope)
            return _read(state["head"], SourceHead) if state else None
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT h.SourceRunId,h.HeadVersion,h.CutoffUtc,h.PromotedAtUtc,h.ScopeKey,r.ScopeKey "
                f"FROM {self.store.resolve('focus.vSourceHead')} h "
                f"JOIN {self.store.resolve('focus.SourceRun')} r ON r.SourceRunId=h.SourceRunId "
                "WHERE h.ScopeKey=%s",
                (scope,),
            )
            row = cur.fetchone()
            if row is None or row[4] != scope:
                return None
            if row[5] != scope:
                raise SqlError("SCOPE_MISMATCH")
            return SourceHead(row[0], row[1], _instant(row[2]), _instant(row[3]))

    def read_run(self, run_id: str) -> SourceRun:
        require_id(run_id, "RUN")
        if isinstance(self.store, FixtureStore):
            state = self._fixture_metadata(run_id)
            return _fixture_run(state, run_id)
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT SourceRunId,ScopeKey,IdempotencyKey,Mode,Status,CutoffUtc,CaptureStartUtc,"
                f"CaptureEndUtc,ManifestSha FROM {self.store.resolve('focus.SourceRun')} WITH (HOLDLOCK) WHERE SourceRunId=%s",
                (run_id,),
            )
            row = cur.fetchone()
            if not row:
                raise SqlError("SOURCE_RUN_NOT_FOUND")
            cur.execute(
                f"SELECT {_DS_FIELDS} FROM {self.store.resolve('focus.SourceDataset')} WHERE SourceRunId=%s ORDER BY DatasetName",
                (run_id,),
            )
            datasets = tuple(_dataset(ds) for ds in cur.fetchall())
            return SourceRun(
                *row[:5],
                _instant(row[5]),
                _instant(row[6]),
                _instant(row[7]) if row[7] else None,
                datasets,
                row[8],
            )

    def read_evidence(self, run_id: str) -> RunEvidence:
        require_id(run_id, "RUN")
        if isinstance(self.store, FixtureStore):
            state = self._fixture_metadata(run_id)
            return _fixture_evidence(state)
        with self.store.transaction() as cur:
            cur.execute(
                "SELECT PolicyId,CodeRef,CreatedBy,MaxCaptureSkewMinutes,ManifestPayload,RejectReasonCode,"
                f"RejectPayload,ManifestSha FROM {self.store.resolve('focus.SourceRun')} WHERE SourceRunId=%s",
                (run_id,),
            )
            row = cur.fetchone()
            if not row:
                raise SqlError("SOURCE_RUN_NOT_FOUND")
            evidence = RunEvidence(*row[:-1])
            digest = row[-1]
        return _checked_evidence(evidence, digest)

    def read_for_seal(
        self, run_id: str, *, complete_only: bool = False, scope: str | None = None
    ) -> tuple[SourceRun, RunEvidence] | None:
        """Read one fresh fixture revision for both headers. Always re-read on replay."""
        if isinstance(self.store, FixtureStore):
            require_id(run_id, "RUN")
            state = self.store.get("source:" + run_id)
            run = _fixture_run(state, run_id)
        else:
            state = None
            run = self.read_run(run_id)
        if (complete_only and run.status != "COMPLETE") or (scope is not None and run.scope != scope):
            return None
        evidence = _fixture_evidence(state) if state is not None else self.read_evidence(run.id)
        return run, evidence

    def read_datasets(
        self,
        run_id: str,
        *,
        names: frozenset[str] | None = None,
        on_verified: Callable[[StoredDataset, bytes], None] | None = None,
    ) -> list[StoredDataset]:
        """Verify all stored captures, optionally parsing each while its bytes are available.

        The callback runs outside the SQL transaction. It must not retain the inflated
        bytes or publish a partial result if a later capture fails verification.
        """
        require_id(run_id, "RUN")
        result = []
        if names is not None:
            if not names:
                return []
            for name in names:
                _text(name, 64)
        if isinstance(self.store, FixtureStore):
            state = self._fixture_metadata(run_id)
            for name, entry in sorted(state.get("datasets", {}).items()):
                if names is not None and name not in names:
                    continue
                ds = _read(entry["dataset"], SourceDataset)
                rows_gz = None
                if digest := entry["gzip_sha"]:
                    blob = self.store.get("capture:" + ds.id + ":" + digest)
                    if not blob:
                        raise SqlError("DATASET_READBACK_MISSING")
                    rows_gz = b64decode(blob["gzip"], validate=True)
                    if sha256(rows_gz).hexdigest() != digest:
                        raise SqlError("DATASET_HASH_MISMATCH")
                clock = entry["source_max_load_utc"]
                result.append(
                    StoredDataset(
                        ds,
                        rows_gz,
                        canonical_bytes(entry["receipt"]),
                        _read(clock, datetime) if clock else None,
                    )
                )
        else:
            with self.store.transaction() as cur:
                selected = tuple(sorted(names or ()))
                condition = (
                    " AND DatasetName IN (" + ",".join("%s" for _ in selected) + ")" if selected else ""
                )
                cur.execute(
                    f"SELECT {_DS_FIELDS},PayloadGzip,CompleteReceipt,SourceMaxLoadUtc "
                    f"FROM {self.store.resolve('focus.SourceDataset')} WHERE SourceRunId=%s{condition} ORDER BY DatasetName",
                    (run_id, *selected),
                )
                for row in cur:
                    result.append(
                        StoredDataset(
                            _dataset(row), row[13], row[14], _instant(row[15]) if row[15] else None
                        )
                    )
        for item in result:
            if item.dataset.run_id != run_id:
                raise SqlError("DATASET_FOREIGN_RUN")
            raw = item.verified_bytes(self.max_dataset_bytes)
            if on_verified is not None:
                on_verified(item, raw)
            del raw
        return result

    def read_gaps(self, run_id: str) -> list[ReadinessGap]:
        require_id(run_id, "RUN")
        if isinstance(self.store, FixtureStore):
            return [_read(g, ReadinessGap) for g in self.store.get("source:" + run_id).get("gaps", [])]
        with self.store.transaction() as cur:
            return _sql_gaps(self.store, cur, run_id)


def seed_policies(store: FixtureStore | SqlStore, app_root: Path) -> tuple[str, ...]:
    """Register all three packaged bundles after installation. Safe to rerun."""
    policies = tuple(
        load_policy(app_root, key) for key in ("rebuild-v1", "grading-demo-v2", "gridiron-v1")
    )
    repo = Sources(store)
    for policy in policies:
        repo.register(policy)
    return tuple(p.policy_id for p in policies)
