"""Durable per-dataset evidence. Decode and verify it before any admission step."""

from __future__ import annotations

import gzip
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from types import MappingProxyType

from focus.codec import canonical_bytes, content_sha256, encode_plain, strict_loads
from focus.contracts.runs import SourceDataset, SourceRun
from focus.data import capture_once
from focus.data.datasets import REGISTRY, CaptureResult, planning_datasets
from focus.data.discovery_store import ObservedColumn
from focus.data.fixture_store import FixtureStore
from focus.data.freshness import _freshness, dataset_freshness, source_zone
from focus.data.source_store import Sources, StoredDataset
from focus.data.source_values import RowPacker, row_bytes
from focus.data.sql import SqlError
from focus.ids import digest_id


def _encode(capture):
    if not capture.rows:
        return None
    data = BytesIO()
    with gzip.GzipFile(fileobj=data, mode="wb", mtime=0, compresslevel=2) as compressed:
        for row in capture.rows:
            compressed.write(row_bytes(row) + b"\n")
    return data.getvalue()


def persist(repo, run, capture, policy, tz, *, streamed=None):
    spec = REGISTRY[capture.dataset]
    if streamed is None:
        count = len(capture.rows)
        fresh = dataset_freshness(spec, capture, run.cutoff, policy, tz)
    else:
        if (
            capture is not streamed.capture
            or capture.rows
            or capture.status != "ROWS"
            or type(streamed.count) is not int
            or streamed.count <= 0
            or not streamed.compressed
            or isinstance(repo.store, FixtureStore)
            or run.mode != "FIXTURE"
        ):
            raise SqlError("DATASET_READBACK_INVALID")
        count = streamed.count
        fresh = _freshness(spec, run.cutoff, policy, streamed.latest, True)
    zone = source_zone(capture, tz)
    ds = SourceDataset(
        digest_id("DS", (run.id, spec.name)),
        run.id,
        spec.name,
        spec.source_object,
        spec.required,
        capture.status,
        count,
        capture.query_sha,
        capture.schema_sha,
        capture.content_sha,
        capture.captured_at_utc,
        zone,
        fresh.hours,
    )
    receipt = {
        "schema_version": 1,
        "source_run_id": run.id,
        "dataset_id": ds.id,
        "columns": spec.projection,
        "observed_schema": capture.observed_schema,
        "receipt": capture.receipt,
        "conversions": capture.conversions,
        "errors": capture.errors,
        "error_code": capture.error_code,
        "error_detail": capture.error_detail,
    }
    trial = capture_once.current.get()
    prepared = streamed.compressed if streamed is not None else None
    if trial is not None and run.mode == "FIXTURE" and isinstance(repo.store, FixtureStore):
        prepared = trial.take(capture)
    repo.put_dataset(
        ds,
        prepared if prepared is not None else _encode(capture),
        receipt=canonical_bytes(receipt),
        source_max_load_utc=fresh.max_clock_utc,
    )
    return ds


def _decode(item: StoredDataset, run_id: str, data: bytes) -> CaptureResult:
    ds = item.dataset
    if ds.run_id != run_id:
        raise SqlError("DATASET_FOREIGN_RUN")
    spec = REGISTRY[ds.name]
    envelope = strict_loads(item.receipt)
    if envelope["source_run_id"] != run_id or envelope["dataset_id"] != ds.id:
        raise SqlError("DATASET_FOREIGN_RUN")
    if (
        envelope["schema_version"] != 1
        or tuple(envelope["columns"]) != spec.projection
        or spec.source_object != ds.source_object
        or spec.required != ds.mandatory
    ):
        raise SqlError("DATASET_READBACK_INVALID")
    fields = tuple(ObservedColumn(**col) for col in envelope["observed_schema"])
    if fields and (
        content_sha256(fields) != ds.schema_sha or tuple(c.name for c in fields) != spec.projection
    ):
        raise SqlError("DATASET_HASH_MISMATCH")
    if ds.receipt_status == "ROWS" and not fields:
        raise SqlError("DATASET_READBACK_INVALID")
    cols = frozenset(spec.projection)
    rows = []
    packer = RowPacker(spec.projection)
    for line in BytesIO(data):
        row = strict_loads(line)
        if not isinstance(row, dict) or line != encode_plain(row) + b"\n":
            raise SqlError("DATASET_READBACK_INVALID")
        if row.get("SourceRunId", run_id) != run_id or row.get("SOURCE_RUN_ID", run_id) != run_id:
            raise SqlError("DATASET_FOREIGN_RUN")
        if row.keys() != cols:
            raise SqlError("DATASET_READBACK_INVALID")
        rows.append(packer.pack(row))
    if len(rows) != ds.rows_captured or bool(rows) != (ds.receipt_status == "ROWS"):
        raise SqlError("DATASET_READBACK_INVALID")
    return CaptureResult(
        dataset=ds.name,
        status=ds.receipt_status,
        rows=tuple(rows),
        columns=spec.projection,
        observed_schema=fields,
        query_sha=ds.query_sha,
        schema_sha=ds.schema_sha,
        content_sha=ds.content_sha,
        captured_at_utc=ds.captured_at,
        receipt=MappingProxyType(envelope["receipt"]),
        conversions=MappingProxyType(envelope["conversions"]),
        error_code=envelope["error_code"],
        error_detail=envelope["error_detail"],
        errors=tuple(MappingProxyType(err) for err in envelope["errors"]),
    )


@dataclass(frozen=True)
class Journal:
    captures: dict[str, CaptureResult]
    entries: tuple[dict, ...]


def _read_verified(repo: Sources, run_id: str, names: frozenset[str] | None = None):
    """Couple decoded rows to their exact immutable repository record for this read only."""
    decoded = {}

    def consume(item: StoredDataset, raw: bytes):
        decoded[item.dataset.name] = item, _decode(item, run_id, raw)

    for item in repo.read_datasets(run_id, names=names, on_verified=consume):
        verified = decoded.pop(item.dataset.name, None)
        if verified is not None and verified[0] is item:
            yield item, verified[1]
        else:
            # A wrapper replacing a record cannot reuse another record's successful checks.
            yield item, _decode(item, run_id, item.verified_bytes(repo.max_dataset_bytes))


def read_journal(run: SourceRun, repo: Sources) -> Journal:
    captures = {}
    entries = []
    expected = {spec.name for spec in planning_datasets()}
    try:
        for item, capture in _read_verified(repo, run.id):
            ds = item.dataset
            if ds.name in captures or ds.name not in expected:
                raise SqlError("DATASET_READBACK_INVALID")
            captures[ds.name] = capture
            entries.append(
                {
                    "name": ds.name,
                    "object": ds.source_object,
                    "dataset_id": ds.id,
                    "status": ds.receipt_status,
                    "rows": ds.rows_captured,
                    "query_sha": ds.query_sha,
                    "schema_sha": ds.schema_sha,
                    "content_sha": ds.content_sha,
                    "captured_at_utc": ds.captured_at,
                    "source_max_load_utc": item.source_max_load_utc,
                    "timezone": ds.source_timezone,
                    "freshness_hours": str(ds.freshness_hours)
                    if ds.freshness_hours is not None
                    else None,
                    "receipt_sha": sha256(item.receipt).hexdigest(),
                }
            )
    except (ValueError, TypeError, KeyError, AttributeError):
        raise SqlError("DATASET_READBACK_INVALID") from None
    if captures.keys() != expected:
        raise SqlError("DATASET_READBACK_MISSING")
    return Journal(
        {spec.name: captures[spec.name] for spec in planning_datasets()},
        tuple(sorted(entries, key=lambda e: e["name"])),
    )


def read_inputs(run: SourceRun, repo: Sources, names: set[str]):
    """Read only registered producer dependencies before sealing the current run."""
    selected = frozenset(names)
    if not selected <= set(REGISTRY):
        raise SqlError("DATASET_READBACK_INVALID")
    found = {item.dataset.name: capture for item, capture in _read_verified(repo, run.id, selected)}
    if selected != found.keys():
        raise SqlError("DATASET_READBACK_MISSING")
    return found
