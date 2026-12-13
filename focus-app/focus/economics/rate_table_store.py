"""Immutable, replayable airline rate revisions and scope-local activation history.

Both stores persist the original files, plus the rows to independently check
against a fresh parse. No economics term is selected or evaluated here.
"""

from __future__ import annotations

from base64 import b64decode, b64encode
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256

from focus.codec import canonical_bytes, strict_loads
from focus.data.fixture_store import FixtureStore
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlError
from focus.data.sql_store import SqlStore
from focus.economics import rate_file
from focus.economics.model_rates import ESTIMATE, ModelRates
from focus.ids import require_id
from focus.timebase import as_utc

_FIXTURE = "economic-rate-tables"


@dataclass(frozen=True, slots=True)
class LoadResult:
    rate_table_id: str
    replayed: bool


@dataclass(frozen=True, slots=True)
class RateHead:
    scope: str
    rate_table_id: str
    version: int
    effective_from: datetime


@dataclass(frozen=True, slots=True)
class StoredBytes:
    scope: str
    key: str
    rate_column: str
    file_sha: str
    customer_file_sha: str
    canonical_sha: str
    rate_bytes: bytes = field(repr=False)
    customer_bytes: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class StoredRows:
    rates: tuple[dict, ...]
    customers: tuple[dict, ...]


def _text(value: str, width: int, *, unicode: bool = False):
    if (
        type(value) is not str
        or not value.strip()
        or "\x00" in value
        or (not unicode and not value.isascii())
        or len(value.encode("utf-16-le")) > width * 2
    ):
        raise SqlError("INVALID_RATE_METADATA")


def _document(state, ident):
    row = state.get("tables", {}).get(ident)
    if row is None:
        raise SqlError("RATE_TABLE_NOT_FOUND")
    return row


def _ordered(rates, customers):
    return StoredRows(
        tuple(
            sorted(
                rates,
                key=lambda row: (row["operator"].encode(), rate_file.MODELS[row["minor_model"]]),
            )
        ),
        tuple(sorted(customers, key=lambda row: row["customer_code"].encode())),
    )


def _base64(raw):
    return b64encode(raw).decode("ascii")


def _stamp(instant):
    return as_utc(instant).isoformat().replace("+00:00", "Z")


def _checked_parse(
    rate_bytes, customer_bytes, rate_table, customer_map, scope, canonical_sha, rate_column
):
    """Bind caller-supplied projections to the actual files before any mutation."""
    if rate_column != rate_file.RATE_COLUMN or rate_table.rate_column != rate_column:
        raise SqlError("RATE_FILE_COLUMN_MISSING")
    if sha256(rate_bytes).hexdigest() != rate_table.file_sha:
        raise SqlError("RATE_TABLE_FILE_SHA_MISMATCH")
    if sha256(customer_bytes).hexdigest() != customer_map.file_sha:
        raise SqlError("RATE_TABLE_CUSTOMER_FILE_SHA_MISMATCH")
    rates = rate_file.parse_rates(rate_bytes, rate_column)
    customers = rate_file.parse_customers(customer_bytes)
    if rates.rows != rate_table.rows or customers.rows != customer_map.rows:
        raise SqlError("RATE_TABLE_CONFLICT")
    if rate_file.canonical_sha(scope, rates, customers) != canonical_sha:
        raise SqlError("RATE_TABLE_ID_MISMATCH")
    return rates, customers


def _coverage_rows(rates, customers, *, customer=None, model=None, estimates=False):
    """Derive one planning projection from one active revision, without rewriting the source."""
    if not rates or (not customers and not estimates):
        return ()
    if estimates and not rate_file.revision_matches(rates, customers):
        raise SqlError("RATE_TABLE_MISMATCH")
    head = rates[0]
    digest = head["FileSha"]
    if any(
        row["RateTableId"] != head["RateTableId"] or row["ScopeKey"] != head["ScopeKey"]
        for row in (*rates, *customers)
    ) or any(row["FileSha"] != digest for row in rates):
        raise SqlError("RATE_TABLE_MISMATCH")
    operators = {row["CustomerCode"]: row["OperatorName"] for row in customers}
    lookup = {(r["OperatorName"], r["MinorModel"]): r for r in rates}
    means = (
        ModelRates((r["OperatorName"], r["MinorModel"], r["DailyRateText"]) for r in rates)
        if estimates
        else None
    )
    if customer is not None:
        if customer not in operators and not estimates:
            return ()
        operators = {customer: operators.get(customer)}
    result = []
    for code, operator in operators.items():
        for name, minor in rate_file.MODELS.items():
            if model is not None and name != model:
                continue
            exact = lookup.get((operator, minor))
            pair = {
                "ScopeKey": head["ScopeKey"],
                "RateTableId": head["RateTableId"],
                "CustomerCode": code,
                "OperatorName": operator,
                "MinorModel": minor,
                "MinorModelText": name,
                "DailyRateText": exact["DailyRateText"] if exact else None,
                "DailyRate": exact["DailyRate"] if exact else None,
                "PriceStatus": "PRICED"
                if exact
                else ("UNPRICED_OPERATOR_MODEL" if operator else "CUSTOMER_CODE_NOT_MAPPED"),
            }
            if not exact and means and (estimate := means.estimate(minor)) is not None:
                # DailyRateText is reserved for the owner's original spelling.
                # DailyRate is for display. Preserve the exact rational separately.
                pair.update(
                    PriceStatus=ESTIMATE,
                    DailyRate=estimate.usd4,
                    DailyRateCentsNumerator=estimate.cents.numerator,
                    DailyRateCentsDenominator=estimate.cents.denominator,
                    ObservationCount=estimate.count,
                    Methodology=estimate.methodology,
                    SourceReference=estimate.reference(digest),
                    FileSha=digest,
                    Provenance="ASSUMED",
                )
            result.append(pair)
    return tuple(result)


class RateTableStore:
    def __init__(self, store: FixtureStore | SqlStore):
        self.store = store

    def load(
        self,
        rate_bytes: bytes,
        customer_bytes: bytes,
        rate_table: rate_file.RateTable,
        customer_map: rate_file.CustomerOperatorMap,
        scope: str,
        key: str,
        decision: str,
        effective_from: datetime,
        owner: str,
        canonical_sha: str,
        source_file_name: str,
        customer_file_name: str,
        rate_column: str,
    ) -> LoadResult:
        _text(scope, 128, unicode=True)
        _text(key, 64)
        _text(decision, 64)
        _text(owner, 128, unicode=True)
        _text(source_file_name, 260, unicode=True)
        _text(customer_file_name, 260, unicode=True)
        effective = as_utc(effective_from)
        rates, customers = _checked_parse(
            rate_bytes, customer_bytes, rate_table, customer_map, scope, canonical_sha, rate_column
        )
        ident = "RTB-" + canonical_sha
        original = (scope, key, rates.file_sha, customers.file_sha)
        if isinstance(self.store, FixtureStore):
            with self.store.transaction(_FIXTURE) as state:
                tables = state.setdefault("tables", {})
                if ident in tables:
                    old = tables[ident]
                    if (
                        old["scope"],
                        old["key"],
                        old["file_sha"],
                        old["customer_file_sha"],
                    ) != original:
                        raise SqlError("RATE_TABLE_CONFLICT")
                    return LoadResult(ident, True)
                if any((t["scope"], t["key"]) == (scope, key) for t in tables.values()):
                    raise SqlError("RATE_TABLE_CONFLICT")
                tables[ident] = {
                    "scope": scope,
                    "key": key,
                    "decision": decision,
                    "owner": owner,
                    "source_file_name": source_file_name,
                    "customer_file_name": customer_file_name,
                    "rate_column": rate_column,
                    "effective_from": _stamp(effective),
                    "file_sha": rates.file_sha,
                    "customer_file_sha": customers.file_sha,
                    "canonical_sha": canonical_sha,
                    "rate_bytes": _base64(rate_bytes),
                    "customer_bytes": _base64(customer_bytes),
                    "rates": list(rates.rows),
                    "customers": list(customers.rows),
                }
            return LoadResult(ident, False)

        store = self.store
        with store.transaction() as cur:
            # Serialize concurrent loads of either the same canonical revision
            # or the same human key. Compare the original spelling in Python.
            cur.execute(
                f"SELECT RateTableId,ScopeKey,RateTableKey,FileSha,CustomerFileSha "
                f"FROM {store.resolve('focus.EconomicRateTable')} WITH (UPDLOCK,HOLDLOCK) "
                "WHERE RateTableId=%s OR (ScopeKey=%s AND RateTableKey=%s)",
                (ident, scope, key),
            )
            if any(row != (ident, *original) for row in cur.fetchall()):
                raise SqlError("RATE_TABLE_CONFLICT")
            proc = store.resolve("focus.usp_LoadEconomicRateTable")
            cur.execute(
                f"DECLARE @r bit; EXEC {proc} %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,@r OUTPUT; SELECT @r",
                (
                    ident,
                    scope,
                    key,
                    source_file_name,
                    customer_file_name,
                    rate_column,
                    decision,
                    owner,
                    effective.replace(tzinfo=None).isoformat(timespec="microseconds"),
                    rates.file_sha,
                    customers.file_sha,
                    canonical_sha,
                    _base64(rate_bytes),
                    _base64(customer_bytes),
                    canonical_bytes(rates.rows).decode(),
                    canonical_bytes(customers.rows).decode(),
                ),
            )
            replayed = bool(cur.fetchone()[0])
            # In particular, CustomerCode is varchar(7). Roll back any character
            # substitution or truncation caused by the server's code page.
            if self._sql_rows(cur, ident) != _ordered(rates.rows, customers.rows):
                raise SqlError("RATE_TABLE_CONFLICT")
            return LoadResult(ident, replayed)

    def activate(
        self,
        scope: str,
        rate_table_id: str,
        expected_version: int,
        decision: str,
        *,
        actor: str = "rates",
    ) -> int:
        require_id(rate_table_id, "RTB")
        _text(scope, 128, unicode=True)
        _text(actor, 128, unicode=True)
        if not decision or not decision.strip():
            raise SqlError("RATE_TABLE_DECISION_REQUIRED")
        _text(decision, 64)
        if type(expected_version) is not int or not 0 <= expected_version < 2**63 - 1:
            raise SqlError("RATE_TABLE_HEAD_MOVED")
        if isinstance(self.store, FixtureStore):
            with self.store.transaction(_FIXTURE) as state:
                revision = _document(state, rate_table_id)
                if revision["scope"] != scope:
                    raise SqlError("RATE_TABLE_SCOPE_MISMATCH")
                history = state.setdefault("activations", {}).setdefault(scope, [])
                prior = history[-1]["id"] if history else None
                if prior == rate_table_id:
                    return len(history)
                if expected_version != len(history):
                    raise SqlError("RATE_TABLE_HEAD_MOVED")
                if prior and parse_datetime(revision["effective_from"]) < parse_datetime(
                    _document(state, prior)["effective_from"]
                ):
                    raise SqlError("RATE_TABLE_HEAD_ONLY_MOVES_FORWARD_IN_EFFECTIVE_TIME")
                history.append(
                    {"id": rate_table_id, "previous": prior, "decision": decision, "actor": actor}
                )
                return len(history)
        store = self.store
        with store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey FROM {store.resolve('focus.EconomicRateTable')} WHERE RateTableId=%s",
                (rate_table_id,),
            )
            row = cur.fetchone()
            if not row:
                raise SqlError("RATE_TABLE_NOT_FOUND")
            if row[0] != scope:
                raise SqlError("RATE_TABLE_SCOPE_MISMATCH")
            cur.execute(
                f"SELECT ScopeKey FROM {store.resolve('focus.EconomicRateTableHead')} WITH (UPDLOCK,HOLDLOCK) WHERE ScopeKey=%s",
                (scope,),
            )
            if (head := cur.fetchone()) and head[0] != scope:
                raise SqlError("RATE_TABLE_SCOPE_MISMATCH")
            proc = store.resolve("focus.usp_ActivateEconomicRateTable")
            cur.execute(
                f"DECLARE @v bigint; EXEC {proc} %s,%s,%s,%s,%s,@v OUTPUT; SELECT @v",
                (scope, rate_table_id, expected_version, decision, actor),
            )
            return cur.fetchone()[0]

    def active(self, scope: str) -> RateHead | None:
        _text(scope, 128, unicode=True)
        if isinstance(self.store, FixtureStore):
            state = self.store.get(_FIXTURE)
            history = state.get("activations", {}).get(scope, [])
            if not history:
                return None
            ident = history[-1]["id"]
            rev = _document(state, ident)
            if rev["scope"] != scope:
                raise SqlError("RATE_TABLE_SCOPE_MISMATCH")
            return RateHead(scope, ident, len(history), parse_datetime(rev["effective_from"]))
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT ScopeKey,RateTableId,Version,EffectiveFromUtc FROM {self.store.resolve('focus.EconomicRateTableHead')} WHERE ScopeKey=%s",
                (scope,),
            )
            row = cur.fetchone()
            if not row or row[0] != scope:
                return None
            return RateHead(scope, row[1], row[2], parse_datetime(row[3]).replace(tzinfo=UTC))

    def stored_bytes(self, rate_table_id: str) -> StoredBytes:
        require_id(rate_table_id, "RTB")
        if isinstance(self.store, FixtureStore):
            table = _document(self.store.get(_FIXTURE), rate_table_id)
            return StoredBytes(
                table["scope"],
                table["key"],
                table["rate_column"],
                table["file_sha"],
                table["customer_file_sha"],
                table["canonical_sha"],
                b64decode(table["rate_bytes"], validate=True),
                b64decode(table["customer_bytes"], validate=True),
            )
        with self.store.transaction() as cur:
            cur.execute(
                "SELECT ScopeKey,RateTableKey,RateColumn,FileSha,CustomerFileSha,CanonicalSha,"
                f"DECOMPRESS(PayloadGzip),DECOMPRESS(CustomerPayloadGzip) FROM {self.store.resolve('focus.EconomicRateTable')} "
                "WHERE RateTableId=%s",
                (rate_table_id,),
            )
            row = cur.fetchone()
            if not row:
                raise SqlError("RATE_TABLE_NOT_FOUND")
            return StoredBytes(*row)

    def _sql_rows(self, cur, ident):
        cur.execute(
            f"SELECT OperatorName,MinorModelText,DailyRateText,SourceRowOrdinal "
            f"FROM {self.store.resolve('focus.EconomicRate')} WHERE RateTableId=%s",
            (ident,),
        )
        rates = [
            {"operator": op, "minor_model": model, "daily_rate": rate, "ordinal": ordinal}
            for op, model, rate, ordinal in cur.fetchall()
        ]
        cur.execute(
            f"SELECT CustomerCode,OperatorName,SourceRowOrdinal FROM {self.store.resolve('focus.EconomicCustomerOperator')} WHERE RateTableId=%s",
            (ident,),
        )
        customers = [
            {"customer_code": code, "operator": op, "ordinal": ordinal}
            for code, op, ordinal in cur.fetchall()
        ]
        return _ordered(rates, customers)

    def rows(self, rate_table_id: str) -> StoredRows:
        require_id(rate_table_id, "RTB")
        if isinstance(self.store, FixtureStore):
            table = _document(self.store.get(_FIXTURE), rate_table_id)
            return _ordered(table["rates"], table["customers"])
        with self.store.transaction() as cur:
            return self._sql_rows(cur, rate_table_id)

    def verify(self, rate_table_id: str) -> bool:
        try:
            original = self.stored_bytes(rate_table_id)
            if (
                sha256(original.rate_bytes).hexdigest() != original.file_sha
                or sha256(original.customer_bytes).hexdigest() != original.customer_file_sha
                or original.rate_column != rate_file.RATE_COLUMN
            ):
                return False
            rates = rate_file.parse_rates(original.rate_bytes, original.rate_column)
            customers = rate_file.parse_customers(original.customer_bytes)
            digest = rate_file.canonical_sha(original.scope, rates, customers)
            return (
                digest == original.canonical_sha
                and "RTB-" + digest == rate_table_id
                and self.rows(rate_table_id) == _ordered(rates.rows, customers.rows)
            )
        except (ValueError, KeyError):
            return False

    def active_rows(self, scope: str) -> tuple[list[dict], list[dict]]:
        """Pin both source datasets to one immutable revision, even during activation."""
        head = self.active(scope)
        if not head:
            return [], []
        stored = self.stored_bytes(head.rate_table_id)
        if stored.scope != scope:
            raise SqlError("RATE_TABLE_SCOPE_MISMATCH")
        rows = self.rows(head.rate_table_id)
        rates = [
            {
                "ScopeKey": scope,
                "RateTableId": head.rate_table_id,
                "HeadVersion": head.version,
                "RateTableKey": stored.key,
                "FileSha": stored.file_sha,
                "EffectiveFromUtc": _stamp(head.effective_from),
                "OperatorName": r["operator"],
                "MinorModel": rate_file.MODELS[r["minor_model"]],
                "MinorModelText": r["minor_model"],
                "DailyRateText": r["daily_rate"],
                "DailyRate": format(Decimal(r["daily_rate"]), ".4f"),
                "SourceRowOrdinal": r["ordinal"],
            }
            for r in rows.rates
        ]
        customers = [
            {
                "ScopeKey": scope,
                "RateTableId": head.rate_table_id,
                "CustomerCode": c["customer_code"],
                "OperatorName": c["operator"],
                "SourceRowOrdinal": c["ordinal"],
            }
            for c in rows.customers
        ]
        return rates, customers

    def coverage(
        self,
        scope: str,
        *,
        customer: str | None = None,
        model: str | None = None,
        include_estimates: bool = True,
    ) -> tuple[dict, ...]:
        """Planning coverage with explicit same-model estimates for gaps (D-36)."""
        if customer is not None:
            _text(customer, 7, unicode=True)
        if not include_estimates:
            return tuple(
                row
                for row in self.source_coverage(scope)
                if (customer is None or row["CustomerCode"] == customer)
                and (model is None or row["MinorModelText"] == model)
            )
        rates, customers = self.active_rows(scope)
        return _coverage_rows(rates, customers, customer=customer, model=model, estimates=True)

    def source_coverage(self, scope: str) -> tuple[dict, ...]:
        """Audit the exact source view. Never add estimates or unknown customer codes."""
        _text(scope, 128, unicode=True)
        if isinstance(self.store, FixtureStore):
            return _coverage_rows(*self.active_rows(scope))
        fields = (
            "ScopeKey",
            "RateTableId",
            "CustomerCode",
            "OperatorName",
            "MinorModel",
            "MinorModelText",
            "DailyRateText",
            "DailyRate",
            "PriceStatus",
        )
        with self.store.transaction() as cur:
            cur.execute(
                f"SELECT {','.join(fields)} FROM {self.store.resolve('focus.vActiveCustomerModelRate')} "
                "WHERE ScopeKey=%s AND CONVERT(varbinary(256),ScopeKey)=%s ORDER BY CONVERT(varbinary(7),CustomerCode),MinorModel",
                (scope, bytearray(scope.encode("utf-16-le"))),
            )
            return tuple(
                strict_loads(canonical_bytes(dict(zip(fields, row, strict=True))))
                for row in cur.fetchall()
            )
