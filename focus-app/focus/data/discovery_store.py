"""Atomic persistence of immutable source-catalog receipts. Never probes a source."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from focus.codec import Record, canonical_bytes, decode_canonical, require_hashes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sql import SqlError, bulk_insert
from focus.data.sql_store import SqlStore
from focus.ids import digest_id, require_id


def _text(value: str, width: int) -> None:
    if not value.strip() or "\0" in value or len(value.encode("utf-16-le")) > 2 * width:
        raise ValueError("INVALID_DISCOVERY_TEXT")


@dataclass(frozen=True, slots=True)
class ObservedColumn(Record):
    """One column in catalog order. SQL type includes any length, precision and scale."""

    name: str
    sql_type: str
    nullable: bool

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.name, 128)
        _text(self.sql_type, 256)


type CatalogExcerpt = Mapping[str, tuple[ObservedColumn, ...]]


@dataclass(frozen=True, slots=True)
class Finding(Record):
    code: Literal[
        "SCHEMA_DRIFT", "COLUMN_MISSING", "COLUMN_UNEXPECTED", "OBJECT_MISSING", "NAME_COLLISION"
    ]
    object_name: str
    column_name: str | None = None
    expected: str | None = None
    observed: str | None = None

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.object_name, 256)
        if self.column_name is not None:
            _text(self.column_name, 128)
        for description in (self.expected, self.observed):
            if description is not None:
                _text(description, 256)


@dataclass(frozen=True, slots=True)
class DiscoveryResult(Record):
    scope: str
    mode: Literal["LIVE", "FIXTURE"]
    outcome: Literal["MATCH", "DRIFT", "NOT_PROBED", "FAILED"]
    contracts_sha: str
    started_at_utc: datetime
    finished_at_utc: datetime
    payload: CatalogExcerpt
    findings: tuple[Finding, ...] = ()

    def __post_init__(self):
        Record.__post_init__(self)
        _text(self.scope, 128)
        require_hashes(self.contracts_sha)
        for name in self.payload:
            _text(name, 256)
        if self.finished_at_utc < self.started_at_utc:
            raise ValueError("INVALID_DISCOVERY_WINDOW")
        if (
            (self.outcome == "MATCH" and self.findings)
            or (self.outcome == "DRIFT" and not self.findings)
            or (self.outcome == "NOT_PROBED" and (self.findings or self.payload))
        ):
            raise ValueError("INVALID_DISCOVERY_OUTCOME")

    @property
    def id(self) -> str:
        return digest_id("DSC", (self.scope, self.started_at_utc))


class DiscoveryRepository(Protocol):
    def record(self, result: DiscoveryResult) -> str: ...
    def read(self, run_id: str) -> DiscoveryResult: ...


def _fetch(cur, store: SqlStore, run_id: str, *, writing: bool = False) -> DiscoveryResult | None:
    # A range update lock also serializes two first writers when the key is absent.
    hints = "UPDLOCK,HOLDLOCK" if writing else "HOLDLOCK"
    cur.execute(
        "SELECT DiscoveryRunId,ScopeKey,Mode,Outcome,ContractsSha,FindingCount,StartedAtUtc,FinishedAtUtc,Payload "
        f"FROM {store.resolve('focus.DiscoveryRun')} WITH ({hints}) WHERE DiscoveryRunId=%s",
        (run_id,),
    )
    header = cur.fetchone()
    if header is None:
        return None
    stored_id, scope, mode, outcome, sha, count, start, end, raw = header
    cur.execute(
        "SELECT DiscoveryRunId,Seq,Code,ObjectName,ColumnName,Expected,Observed "
        f"FROM {store.resolve('focus.DiscoveryFinding')} WITH (HOLDLOCK) WHERE DiscoveryRunId=%s ORDER BY Seq",
        (run_id,),
    )
    rows = cur.fetchall()
    if (
        stored_id != run_id
        or count != len(rows)
        or any(key != run_id or seq != ordinal for ordinal, (key, seq, *_) in enumerate(rows, 1))
    ):
        raise SqlError("DISCOVERY_RECEIPT_CORRUPT")
    try:
        payload = decode_canonical(raw, CatalogExcerpt)
        receipt = DiscoveryResult(
            scope,
            mode,
            outcome,
            sha,
            start.replace(tzinfo=UTC),
            end.replace(tzinfo=UTC),
            payload,
            tuple(Finding(*row[2:]) for row in rows),
        )
    except ValueError:
        raise SqlError("DISCOVERY_RECEIPT_CORRUPT") from None
    if canonical_bytes(payload) != raw or receipt.id != run_id:
        raise SqlError("DISCOVERY_RECEIPT_CORRUPT")
    return receipt


def _insert(cur, store: SqlStore, result: DiscoveryResult) -> None:
    run_id = result.id
    cur.execute(
        f"INSERT INTO {store.resolve('focus.DiscoveryRun')} "
        "(DiscoveryRunId,ScopeKey,Mode,Outcome,ContractsSha,FindingCount,StartedAtUtc,FinishedAtUtc,Payload) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            run_id,
            result.scope,
            result.mode,
            result.outcome,
            result.contracts_sha,
            len(result.findings),
            result.started_at_utc.replace(tzinfo=None).isoformat(timespec="microseconds"),
            result.finished_at_utc.replace(tzinfo=None).isoformat(timespec="microseconds"),
            bytearray(canonical_bytes(result.payload)),
        ),
    )
    if result.findings:
        bulk_insert(
            cur,
            store.catalog,
            "focus.DiscoveryFinding",
            (
                {
                    "DiscoveryRunId": run_id,
                    "Seq": seq,
                    "Code": finding.code,
                    "ObjectName": finding.object_name,
                    "ColumnName": finding.column_name,
                    "Expected": finding.expected,
                    "Observed": finding.observed,
                }
                for seq, finding in enumerate(result.findings, 1)
            ),
        )


def _fixture_receipt(state: dict, run_id: str) -> DiscoveryResult | None:
    if not state:
        return None
    try:
        result = decode_canonical(canonical_bytes(state), DiscoveryResult)
    except ValueError:
        raise SqlError("DISCOVERY_RECEIPT_CORRUPT") from None
    if result.id != run_id:
        raise SqlError("DISCOVERY_RECEIPT_CORRUPT")
    return result


class Discoveries:
    def __init__(self, store: FixtureStore | SqlStore):
        self.store = store

    def record(self, result: DiscoveryResult) -> str:
        run_id = result.id
        if isinstance(self.store, FixtureStore):
            with self.store.transaction("discovery:" + run_id) as state:
                existing = _fixture_receipt(state, run_id)
                if existing is None:
                    state.update(strict_loads(canonical_bytes(result)))
                elif existing != result:
                    raise SqlError("DISCOVERY_ID_CONFLICT")
        else:
            with self.store.transaction() as cur:
                existing = _fetch(cur, self.store, run_id, writing=True)
                if existing is None:
                    _insert(cur, self.store, result)
                    if _fetch(cur, self.store, run_id) != result:
                        raise SqlError("DISCOVERY_RECEIPT_CORRUPT")
                elif existing != result:
                    raise SqlError("DISCOVERY_ID_CONFLICT")
        return run_id

    def read(self, run_id: str) -> DiscoveryResult:
        require_id(run_id, "DSC")
        if isinstance(self.store, FixtureStore):
            result = _fixture_receipt(self.store.get("discovery:" + run_id), run_id)
        else:
            with self.store.transaction() as cur:
                result = _fetch(cur, self.store, run_id)
        if result is None:
            raise SqlError("DISCOVERY_RUN_NOT_FOUND")
        return result
