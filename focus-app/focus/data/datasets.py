"""Capture complete, ordered datasets at an explicit cut. Never turn failure into absence."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import closing, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import MappingProxyType

from focus.clock import Clock, SystemClock
from focus.codec import canonical_bytes, content_sha256, strict_loads
from focus.data import capture_once
from focus.data.discovery_store import ObservedColumn
from focus.data.registry import (
    REGISTRY,
    DatasetSpec,
    observation_feeds,
    planning_datasets,
    required_datasets,
)
from focus.data.source_values import RowHasher, RowPacker, canonical_row, capture_converter
from focus.data.sourcetime import SourceTimeError, TimezonePolicy, parse_datetime, utc_column
from focus.data.sql import (
    SqlCatalog,
    SqlError,
    assert_read_only,
    describe_result,
    fetch_batches,
    landing_snapshot_transaction,
    open_source_query,
    reference_query,
    revision_sort_key,
    source_sort_key,
    sql_error,
)
from focus.timebase import as_utc

__all__ = [
    "REGISTRY",
    "CaptureResult",
    "DatasetSpec",
    "FixtureDatasetReader",
    "SqlDatasetReader",
    "observation_feeds",
    "planning_datasets",
    "reference_query",
    "required_datasets",
]

_ROOT = Path(__file__).resolve().parents[2]
_EMPTY = sha256(b"").hexdigest()


@dataclass(frozen=True, slots=True)
class CaptureResult:
    dataset: str
    status: str
    rows: tuple[Mapping, ...] = field(default=(), repr=False)
    columns: tuple[str, ...] = ()
    observed_schema: tuple[ObservedColumn, ...] = ()
    query_sha: str = _EMPTY
    schema_sha: str = _EMPTY
    content_sha: str = _EMPTY
    captured_at_utc: datetime | None = None
    receipt: Mapping = field(default_factory=dict)
    error_code: str | None = None
    error_detail: str | None = None
    conversions: Mapping = field(default_factory=dict)
    errors: tuple[Mapping, ...] = ()

    @property
    def captured(self) -> bool:
        return self.status in {"ROWS", "CERTIFIED_EMPTY"}


def _expected(spec):
    return tuple(ObservedColumn(key, spec.types[key], spec.nullable[key]) for key in spec.projection)


def _failure(spec, at, code, detail=None, *, query_sha=_EMPTY):
    return CaptureResult(
        spec.name,
        "FAILED",
        captured_at_utc=at,
        error_code=code,
        error_detail=detail,
        columns=spec.projection,
        query_sha=query_sha,
    )


def _drift(expected, observed):
    for left, right in zip(expected, observed):
        if left != right:
            return left.name
    if len(expected) != len(observed):
        return (expected if len(expected) > len(observed) else observed)[
            min(len(expected), len(observed))
        ].name
    return None


def _certified(receipt, spec, cutoff, *, fixture, all_future):
    if fixture:
        return all_future or receipt["certified_empty"]
    if spec.layer == "SOURCE":
        rows = receipt.get("rows")
        return receipt.get("status") == "PUBLISHED" and type(rows) is int and rows == 0
    if receipt["certified_empty"]:
        return True
    covered = receipt.get("covered_through_utc")
    return bool(spec.feed_kind == "EVENT" and covered and covered >= cutoff)


def _finish(spec, at, query_sha, receipt, result, observed, certified, conversions=None):
    status = "ROWS" if result.count else "CERTIFIED_EMPTY" if certified else "EMPTY_UNCERTIFIED"
    return CaptureResult(
        dataset=spec.name,
        status=status,
        rows=tuple(result.rows),
        columns=spec.projection,
        observed_schema=observed,
        captured_at_utc=at,
        schema_sha=content_sha256(observed),
        query_sha=query_sha,
        content_sha=result.hasher.hexdigest(),
        receipt=MappingProxyType(dict(receipt)),
        conversions=MappingProxyType(dict(conversions or {})),
        errors=tuple(result.errors),
    )


class _Rows:
    def __init__(self, spec):
        self.spec = spec
        self.packer = RowPacker(spec.projection)
        self.hasher = RowHasher(spec.projection)
        self.errors = []
        self.rows = []

    @property
    def count(self):
        return len(self.rows)

    def add(self, row, issues):
        _check_issues(self.spec, self.errors, issues, self.count)
        self.hasher.add(row)
        self.rows.append(self.packer.pack(row))


def _check_issues(spec, errors, issues, ordinal):
    for issue in issues:
        if issue.fatal:
            raise _Invalid("SOURCE_VALUE_INVALID", f"{ordinal}: {issue.column}")
        errors.append(
            MappingProxyType(
                {
                    "dataset": spec.name,
                    "ordinal": ordinal,
                    "column": issue.column,
                    "code": issue.code,
                    "reason": "SOURCE_ROW_INVALID",
                }
            )
        )


class _Invalid(ValueError):
    def __init__(self, code, column=None):
        self.code = code
        self.column = column
        super().__init__(code)


def fixture_path(directory: Path, spec: DatasetSpec) -> Path:
    if REGISTRY.get(spec.name) != spec or spec.layer == "DERIVED":
        raise _Invalid("DATASET_INVALID")
    folder = Path(directory)
    if spec.layer == "FEED":
        folder = folder / "observations"
    return folder / (spec.name + ".json")


def read_fixture(directory, spec):
    path = fixture_path(directory, spec)
    if path.is_symlink() or path.parent.is_symlink():
        raise _Invalid("DATASET_INVALID")
    data = strict_loads(path.read_bytes())
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise _Invalid("DATASET_INVALID")
    if data.get("columns") != list(spec.projection):
        raise _Invalid("SCHEMA_DRIFT", spec.name)
    receipt = data.get("receipt")
    if (
        not isinstance(receipt, dict)
        or receipt.get("dataset") != spec.name
        or type(receipt.get("certified_empty")) is not bool
        or (receipt["certified_empty"] and data["rows"])
        or receipt.get("row_clock_column", spec.row_clock_column) != spec.row_clock_column
    ):
        raise _Invalid("DATASET_INVALID")
    return receipt, data["rows"]


def _fixture_order(spec, records):
    # A complete anchor on an open line is evidence for its successors.
    if spec.name == "master_task_list":
        from focus.data.scope import wip_lines

        active = wip_lines(row for row, _ in records)
        records = [pair for pair in records if pair[0]["LINE_NUMBER"] in active]
    if spec.feed_kind == "EVENT" and spec.revision_key:
        latest = {}
        for pair in records:
            row = pair[0]
            key = tuple(row[k] for k in spec.key_columns)
            rev = revision_sort_key(row[spec.revision_key])
            if key not in latest or latest[key][0] < rev:
                latest[key] = (rev, pair)
            elif latest[key][0] == rev and latest[key][1][0] != row:
                raise _Invalid("REVISION_CONTENT_CONFLICT", spec.revision_key)
        records = [pair for rev, pair in latest.values()]
    if spec.order_by:
        # Do not let malformed optional fields turn into an empty capture.
        def order(pair, fields=spec):
            row, issues = pair
            if issues:
                return (1, canonical_bytes(row))
            return (0, source_sort_key(fields, row))

        # SQL breaks ties on every projected field. For dense fixtures avoid
        # allocating a full composite key for each row when most keys are unique.
        keys = spec.key_columns
        if (
            len(records) >= 1024
            and 0 < len(keys) < len(spec.order_by)
            and spec.order_by[: len(keys)] == keys
        ):
            prefix = replace(spec, order_by=keys)
            suffix = replace(spec, order_by=spec.order_by[len(keys) :])
            decorated = [(order(pair, prefix), pair) for pair in records]
            decorated.sort(key=lambda item: item[0])
            i = 0
            while i < len(decorated):
                key, records[i] = decorated[i]
                j = i + 1
                while j < len(decorated) and decorated[j][0] == key:
                    records[j] = decorated[j][1]
                    j += 1
                if j > i + 1:
                    records[i:j] = sorted(records[i:j], key=lambda pair: order(pair, suffix))
                i = j
        else:
            records.sort(key=order)
    return records


class FixtureDatasetReader:
    def __init__(
        self,
        *,
        clock: Clock | None = None,
        site_zone="America/New_York",
        timezone_map=None,
        scope_key="SITE=DEMO;PROGRAM=787",
    ):
        self.clock = clock or SystemClock()
        self.site_zone = site_zone
        self.timezone_map = timezone_map
        self.scope_key = scope_key

    def capture(self, spec: DatasetSpec, scenario_dir: Path, cutoff_utc: datetime) -> CaptureResult:
        cutoff = as_utc(cutoff_utc)
        at = self.clock.now()
        query_sha = _EMPTY
        try:
            receipt, source = read_fixture(scenario_dir, spec)
            at = as_utc(parse_datetime(receipt["captured_at_utc"]))
            zone = TimezonePolicy.from_settings(
                self.timezone_map, self.site_zone, receipt.get("source_timezone")
            )
            query_sha = sha256(reference_query(spec).encode()).hexdigest()
            records = []
            result = _Rows(spec)
            future = 0
            fields = frozenset(spec.projection)
            convert = capture_converter()
            # read_fixture returns a newly decoded, private list. Release each
            # input as soon as its canonical form can replace it in memory.
            for index, raw in enumerate(source):
                source[index] = None
                if type(raw) is not dict or raw.keys() != fields:
                    raise _Invalid("SCHEMA_DRIFT", spec.name)
                col = spec.cutoff_column
                if col:
                    stamp = parse_datetime(raw[col])
                    if utc_column(col) and stamp.tzinfo is None:
                        raise _Invalid("NAIVE_DATETIME", col)
                    if zone.instant(spec.name, col, stamp) > cutoff:
                        future += 1
                        continue
                row, issues = canonical_row(spec, raw, index, convert=convert)
                if any(issue.fatal for issue in issues):
                    column = next(i.column for i in issues if i.fatal)
                    raise _Invalid("SOURCE_VALUE_INVALID", f"{index}: {column}")
                if spec.name in ("cday_op_plan", "cs_windows") and row.get("IS_ACTIVE") is False:
                    continue
                if spec.filter_scope and row.get("ScopeKey", row.get("SCOPE_KEY")) != self.scope_key:
                    continue
                records.append((result.packer.pack(row), issues))
            ordered = _fixture_order(spec, records)
            trial = capture_once.current.get()
            if trial is None:
                for row, issues in ordered:
                    result.add(row, issues)
            else:
                prepared = trial.prepare(result, ordered)
            certified = _certified(
                receipt, spec, cutoff, fixture=True, all_future=bool(source) and future == len(source)
            )
            capture = _finish(
                spec,
                at,
                query_sha,
                receipt,
                result,
                _expected(spec),
                certified,
                zone.counter.snapshot(),
            )
            if trial is not None and prepared is not None:
                trial.pending = (capture, prepared)
            return capture
        except FileNotFoundError:
            return _failure(spec, at, "DATASET_MISSING")
        except _Invalid as exc:
            return _failure(spec, at, exc.code, exc.column, query_sha=query_sha)
        except SourceTimeError as exc:
            return _failure(spec, at, exc.code, exc.entry, query_sha=query_sha)
        except (KeyError, TypeError, ValueError, OSError, SqlError):
            return _failure(spec, at, "DATASET_INVALID", query_sha=query_sha)


def _producer(conn, catalog, spec):
    sql = (
        "SELECT Feed,FeedKind,Complete,CertifiedEmpty,CurrentBatchId,RowsPublished,"
        "CoveredThroughUtc,Producer,UpstreamRevision,MappingVersion,UpdatedAtUtc "
        f"FROM {catalog.resolve('focus_stage.ProducerReceipt')} WHERE Feed=%s"
    )
    assert_read_only(sql)
    with closing(conn.cursor()) as cur:
        cur.execute(sql, (spec.name,))
        row = cur.fetchone()
    if row is None or row[0] != spec.name:
        raise _Invalid("RECEIPT_MISSING")
    if row[1] != spec.feed_kind or row[2] != 1:
        raise _Invalid("RECEIPT_INCOMPLETE")
    return {
        "dataset": row[0],
        "feed_kind": row[1],
        "complete": True,
        "certified_empty": bool(row[3]),
        "current_batch_id": row[4],
        "rows_published": row[5],
        "covered_through_utc": parse_datetime(row[6]).replace(tzinfo=UTC) if row[6] else None,
        "producer": row[7],
        "upstream_revision": row[8],
        "mapping_version": row[9],
        "updated_at_utc": parse_datetime(row[10]).replace(tzinfo=UTC),
    }


class SqlDatasetReader:
    """Use a dedicated read connection. A landing receipt and its rows share a snapshot."""

    def __init__(self, *, catalog=None, scope_key="SITE=DEMO;PROGRAM=787", clock=None):
        self.catalog = catalog or SqlCatalog(_ROOT)
        self.scope_key = scope_key
        self.clock = clock or SystemClock()

    def capture(self, spec: DatasetSpec, conn, cutoff_utc: datetime, stage_entry=None) -> CaptureResult:
        return self._capture(spec, conn, cutoff_utc, stage_entry)

    def _capture(self, spec, conn, cutoff_utc, stage_entry, *, sink=None):
        cutoff = as_utc(cutoff_utc)
        at = self.clock.now()
        query_sha = _EMPTY
        try:
            self.catalog.resolve(spec.source_object)
            sql = reference_query(spec, self.catalog)
            assert_read_only(sql)
            query_sha = sha256(sql.encode()).hexdigest()
            if conn is None:
                raise SqlError("SQL_NOT_CONFIGURED")
            landing = spec.layer in ("LANDING", "FEED")
            with landing_snapshot_transaction(conn) if landing else nullcontext():
                receipt = _producer(conn, self.catalog, spec) if landing else dict(stage_entry or {})
                result = _Rows(spec) if sink is None else sink(spec, receipt)
                with open_source_query(conn, spec, cutoff, self.catalog, self.scope_key) as cur:
                    fields = tuple(
                        ObservedColumn(c.name, c.sql_type, c.nullable) for c in describe_result(cur)
                    )
                    drift = _drift(_expected(spec), fields)
                    if drift:
                        raise _Invalid("SCHEMA_DRIFT", drift)
                    convert = capture_converter()
                    for batch in fetch_batches(cur, batch_size=5000):
                        for raw in batch:
                            result.add(*canonical_row(spec, raw, result.count, convert=convert))
                if spec.feed_kind == "SNAPSHOT" and receipt["rows_published"] != result.count:
                    raise _Invalid("RECEIPT_ROWCOUNT_MISMATCH")
            certified = _certified(receipt, spec, cutoff, fixture=False, all_future=False)
            return _finish(spec, at, query_sha, receipt, result, fields, certified)
        except _Invalid as exc:
            return _failure(spec, at, exc.code, exc.column, query_sha=query_sha)
        except Exception as exc:
            if not isinstance(exc, (SqlError, OSError, ValueError)) and type(exc).__module__.split(".")[
                0
            ] not in ("pymssql", "_mssql", "pyodbc"):
                raise
            error = sql_error(exc)
            if error.code == "SCHEMA_DRIFT":
                return _failure(spec, at, error.code, getattr(exc, "column", None), query_sha=query_sha)
            return _failure(
                spec,
                at,
                "SOURCE_QUERY_FAILED",
                error.code if error.number is None else f"{error.code} ({error.number})",
                query_sha=query_sha,
            )
