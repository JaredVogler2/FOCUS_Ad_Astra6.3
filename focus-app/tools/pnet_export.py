"""Offline PNET producer. Write and replay a complete, ordered local exchange.

The output is input to an authorized staging process. This tool has no stage
writer, approval key, scheduler hook or implicit database connection.
"""

from __future__ import annotations

import argparse
import heapq
import os
import re
import sys
from collections import Counter
from collections.abc import Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from operator import itemgetter
from pathlib import Path
from tempfile import TemporaryDirectory

from focus.codec import canonical_bytes, strict_loads
from focus.data.connection import SqlError
from focus.data.registry import REGISTRY
from focus.data.source_sql import assert_read_only, source_sort_key
from focus.data.source_values import RowHasher, canonical_row, row_bytes
from focus.data.sourcetime import TimezonePolicy, parse_datetime

SPEC = REGISTRY["pnet_dag"]
MODELS = ("8", "9", "10")
# Input vocabulary for pairs-v1. Only graph_template interprets the terms.
RELATIONS = frozenset(
    {
        "FINISH <= START",
        "START <= START",
        "FINISH <= FINISH",
        "START <= FINISH",
        "CONCURRENT",
        "NON-CONCURRENT",
    }
)
_REQUIRED = {"PREDECESSOR_SOI", "SUCCESSOR_SOI", "MINOR_MODEL", "RELATIONSHIP_TYPE", "LOAD_TIMESTAMP"}
_ORIGINALS = {"ORIGINAL_PRED_JOBNUMBER", "ORIGINAL_SUC_JOBNUMBER"}
_BATCH = 4096
_FAN_IN = 32
_MAX_LINE = 16_384
_RECEIPT = "PNET_PRODUCER_LOCAL_V1"


class ExportError(ValueError):
    """Use public codes and optional ordinals, never driver or raw row text."""


def _check(flag, code):
    if not flag:
        raise ExportError(code)


def _flag(flag):
    _check(type(flag) is str and flag in ("Y", "N"), "INVALID_IS_HARD")


def _lag(lag):
    _check(type(lag) is int and -(2**31) <= lag < 2**31, "INVALID_OFFSET_MINUTES")


@dataclass(frozen=True, slots=True)
class Profile:
    """A named declaration for *absent columns* on the simplified pair feed."""

    reference: str
    is_hard: str | None = None
    offset_minutes: int | None = None
    version: str = "pairs-profile-v1"

    def __post_init__(self):
        _check(self.version == "pairs-profile-v1", "INVALID_PROFILE_VERSION")
        _check(
            type(self.reference) is str and re.fullmatch(r"[\w./:-]{1,128}", self.reference),
            "INVALID_PROFILE_REFERENCE",
        )
        _check(bool(self.fields()), "EMPTY_PROFILE")
        if self.is_hard is not None:
            _flag(self.is_hard)
        if self.offset_minutes is not None:
            _lag(self.offset_minutes)

    def fields(self):
        return {
            k: v
            for k, v in (("IS_HARD", self.is_hard), ("OFFSET_MINUTES", self.offset_minutes))
            if v is not None
        }


def _profile(doc):
    if doc is None:
        return None
    _check(type(doc) is dict and "version" in doc, "INVALID_PROFILE")
    try:
        return Profile(**doc)
    except TypeError:
        raise ExportError("INVALID_PROFILE") from None


def _receipt(source_timezone, captured_at_utc):
    stamp = parse_datetime(captured_at_utc)
    _check(stamp.utcoffset() == timedelta(0), "CAPTURE_UTC_REQUIRED")
    _check(type(source_timezone) is str and 0 < len(source_timezone) <= 128, "TIMEZONE_REQUIRED")
    zone = TimezonePolicy.from_settings(None, "UTC", source_timezone)
    receipt = {
        "dataset": SPEC.name,
        "row_clock_column": SPEC.row_clock_column,
        "certified_empty": False,
        "captured_at_utc": stamp.isoformat().replace("+00:00", "Z"),
        "source_timezone": source_timezone,
    }
    return receipt, zone


def _shape(columns, profile):
    _check(len(columns) == len(set(columns)), "DUPLICATE_COLUMN")
    keys = set(columns)
    if keys == set(SPEC.projection):
        _check(profile is None, "RAW_PROFILE_FORBIDDEN")
        return "pnet-v1"
    declared = profile.fields() if profile else {}
    _check(not keys.intersection(declared), "PROFILE_CONFLICT")
    _check(
        keys - _ORIGINALS == _REQUIRED | ({"IS_HARD", "OFFSET_MINUTES"} - declared.keys()),
        "SCHEMA_DRIFT",
    )
    return "pairs-v1"


def _prepare(raw, profile, columns):
    _check(isinstance(raw, Mapping) and raw.keys() == columns, "SCHEMA_DRIFT")
    raw = dict(raw)
    if isinstance(raw["LOAD_TIMESTAMP"], datetime):
        raw["LOAD_TIMESTAMP"] = raw["LOAD_TIMESTAMP"].isoformat()
    if "MINOR_MODEL" in columns:
        model = raw["MINOR_MODEL"]
        _check(type(model) is str and model in MODELS, "INVALID_MINOR_MODEL")
        relation = raw["RELATIONSHIP_TYPE"]
        _check(type(relation) is str and relation in RELATIONS, "INVALID_RELATIONSHIP_TYPE")
        for key in SPEC.key_columns:
            _check(type(raw[key]) is str and raw[key].strip(), "INVALID_SOI")
        source = {k: raw.get(k) for k in SPEC.projection}
        source.update(PRED_MINOR_MODEL=model, SUC_MINOR_MODEL=model)
        if profile:
            source.update(profile.fields())
        _flag(source["IS_HARD"])
        _lag(source["OFFSET_MINUTES"])
    else:
        # Retain raw nullable effectivity, lag, hardness and unrecognized terms.
        # The downstream admission rules own quarantine and bridge semantics.
        source = raw
    row, issues = canonical_row(SPEC, source)
    if issues:
        raise ExportError(f"{issues[0].code}:{issues[0].column}")
    raw_bytes = canonical_bytes(raw)
    return (source_sort_key(SPEC, row), raw_bytes), row


def _lines(path):
    with path.open("rb") as stream:
        while line := stream.readline(_MAX_LINE + 1):
            _check(len(line) <= _MAX_LINE, "OVERSIZE_RECORD")
            yield strict_loads(line)


def _ordered(rows, profile, directory, batch_size):
    """Bound in-memory sorting and open file count. Retain exact duplicates."""
    _check(type(batch_size) is int and 1 <= batch_size <= 5000, "INVALID_BATCH_SIZE")
    columns = None
    runs, chunk = 0, []

    def spill(records, path):
        with path.open("xb") as out:
            for (_, raw), _row in records:
                out.write(raw + b"\n")

    def merge(paths):
        readers = ((_prepare(raw, profile, columns) for raw in _lines(p)) for p in paths)
        return heapq.merge(*readers, key=itemgetter(0))

    for i, raw in enumerate(rows):
        try:
            if columns is None:
                _check(isinstance(raw, Mapping), "SCHEMA_DRIFT")
                columns = frozenset(raw)
                _shape(columns, profile)
            chunk.append(_prepare(raw, profile, columns))
        except ExportError as exc:
            raise ExportError(f"{exc} at input ordinal {i}") from None
        if len(chunk) == batch_size:
            chunk.sort(key=itemgetter(0))
            spill(chunk, directory / f"0-{runs}")
            runs += 1
            chunk.clear()
    chunk.sort(key=itemgetter(0))
    if not runs:
        yield from chunk
        return
    if chunk:
        spill(chunk, directory / f"0-{runs}")
        runs += 1
        chunk.clear()
    generation = 0
    while runs > _FAN_IN:
        for i in range(0, runs, _FAN_IN):
            part = [directory / f"{generation}-{j}" for j in range(i, min(i + _FAN_IN, runs))]
            spill(merge(part), directory / f"{generation + 1}-{i // _FAN_IN}")
            for path in part:
                path.unlink()
        generation += 1
        runs = (runs + _FAN_IN - 1) // _FAN_IN
    yield from merge(directory / f"{generation}-{j}" for j in range(runs))


def _exchange(records, receipt, zone, profile, query_sha, expected_rows, *, dataset=None, audit=None):
    """One streaming encoder for generation and independent raw audit replay."""
    _check(
        query_sha is None or (type(query_sha) is str and re.fullmatch("[0-9a-f]{64}", query_sha)),
        "INVALID_QUERY_SHA",
    )
    _check(
        expected_rows is None or (type(expected_rows) is int and expected_rows > 0), "INVALID_ROW_COUNT"
    )
    raw_digest, audit_digest, payload = sha256(), sha256(), sha256()
    hasher = RowHasher(SPEC.projection)
    models = Counter()
    rows = 0
    latest = previous = None

    def emit(data):
        payload.update(data)
        if dataset is not None:
            dataset.write(data)

    emit(
        b'{"columns":'
        + canonical_bytes(SPEC.projection)
        + b',"receipt":'
        + canonical_bytes(receipt)
        + b',"rows":['
    )
    for key, row in records:
        _check(previous is None or previous <= key, "INVALID_ORDER")
        previous = key
        raw = key[1]
        if not rows:
            columns = sorted(strict_loads(raw))
            shape = _shape(columns, profile)
        stamp = zone.instant(SPEC.name, SPEC.row_clock_column, row["LOAD_TIMESTAMP"])
        latest = stamp if latest is None else max(stamp, latest)
        model = row["PRED_MINOR_MODEL"]
        models[model if model in MODELS and model == row["SUC_MINOR_MODEL"] else "other"] += 1
        encoded = row_bytes(hasher.add(row))
        raw_digest.update(raw + b"\n")
        entry = (
            canonical_bytes(
                {
                    "ordinal": rows,
                    "raw": strict_loads(raw),
                    "raw_sha": sha256(raw).hexdigest(),
                    "canonical_sha": sha256(encoded).hexdigest(),
                }
            )
            + b"\n"
        )
        audit_digest.update(entry)
        if audit is not None:
            audit.write(entry)
        emit((b"," if rows else b"") + encoded)
        rows += 1
    _check(rows, "UNCERTIFIED_EMPTY")
    _check(expected_rows is None or rows == expected_rows, "ROW_COUNT_MISMATCH")
    emit(b"]}\n")
    return {
        "receipt_type": _RECEIPT,
        "approved_stage_receipt": False,
        "receipt": receipt,
        "input_format": shape,
        "input_columns": columns,
        "order_by": list(SPEC.order_by),
        "profile": asdict(profile) if profile else None,
        "query_sha": query_sha,
        "rows": rows,
        "expected_rows": expected_rows,
        "model_counts": dict(models),
        "latest_load_utc": latest.isoformat().replace("+00:00", "Z"),
        "conversions": zone.counter.snapshot(),
        "raw_sha": raw_digest.hexdigest(),
        "content_sha": hasher.hexdigest(),
        "audit_sha": audit_digest.hexdigest(),
        "payload_sha": payload.hexdigest(),
    }


def _small(path, limit=_MAX_LINE):
    with path.open("rb") as f:
        data = f.read(limit + 1)
    _check(len(data) <= limit, "OVERSIZE_DOCUMENT")
    return data


def _digest(path):
    digest = sha256()
    with path.open("rb") as f:
        while chunk := f.read(256 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def validate_export(output: Path, *, manifest_sha: str | None = None) -> dict:
    """Replay the raw audit and verify every projected byte, digest and count."""
    output = Path(output)
    manifest, audit, dataset = (output / p for p in ("manifest.json", "audit.jsonl", "pnet_dag.json"))
    _check(
        not output.is_symlink()
        and all(p.is_file() and not p.is_symlink() for p in (manifest, audit, dataset)),
        "INCOMPLETE_EXPORT",
    )
    blob = _small(manifest)
    _check(manifest_sha is None or sha256(blob).hexdigest() == manifest_sha, "MANIFEST_SHA_MISMATCH")
    doc = strict_loads(blob)
    try:
        hdr = doc["receipt"]
        receipt, zone = _receipt(hdr["source_timezone"], hdr["captured_at_utc"])
        profile = _profile(doc["profile"])
        columns = frozenset(doc["input_columns"])
        _shape(columns, profile)
        records = (_prepare(entry["raw"], profile, columns) for entry in _lines(audit))
        expected = _exchange(records, receipt, zone, profile, doc["query_sha"], doc["expected_rows"])
    except (KeyError, TypeError, IndexError):
        raise ExportError("INVALID_EXPORT") from None
    _check(blob == canonical_bytes(expected) + b"\n", "MANIFEST_MISMATCH")
    _check(_digest(audit) == expected["audit_sha"], "AUDIT_SHA_MISMATCH")
    _check(_digest(dataset) == expected["payload_sha"], "PAYLOAD_SHA_MISMATCH")
    return expected


def export_rows(
    rows,
    output: Path,
    *,
    source_timezone: str,
    captured_at_utc: str,
    profile: Profile | None = None,
    batch_size: int = _BATCH,
    expected_rows: int | None = None,
    query_sha=None,
) -> dict:
    """Publish an immutable directory only after a complete local replay."""
    output = Path(output)
    _check(profile is None or type(profile) is Profile, "INVALID_PROFILE")
    _check(not output.exists() and not output.is_symlink(), "OUTPUT_EXISTS")
    receipt, zone = _receipt(source_timezone, captured_at_utc)
    with TemporaryDirectory(dir=output.parent, prefix=".pnet-") as tmp:
        stage = Path(tmp) / "exchange"
        stage.mkdir(mode=0o700)
        records = _ordered(rows, profile, Path(tmp), batch_size)
        with (stage / "pnet_dag.json").open("xb") as data, (stage / "audit.jsonl").open("xb") as audit:
            result = _exchange(
                records, receipt, zone, profile, query_sha, expected_rows, dataset=data, audit=audit
            )
        (stage / "manifest.json").write_bytes(canonical_bytes(result) + b"\n")
        validate_export(stage)
        _check(not output.exists() and not output.is_symlink(), "OUTPUT_EXISTS")
        stage.rename(output)
    return result


def _cursor_rows(cursor, batch_size, profile):
    try:
        names = tuple(field[0] for field in cursor.description)
        _shape(names, profile)
        while True:
            batch = cursor.fetchmany(batch_size)
            _check(isinstance(batch, (list, tuple)) and len(batch) <= batch_size, "INVALID_BATCH")
            if not batch:
                break
            for values in batch:
                _check(isinstance(values, (list, tuple)) and len(values) == len(names), "SCHEMA_DRIFT")
                yield dict(zip(names, values, strict=True))
        if hasattr(cursor, "nextset"):
            _check(not cursor.nextset(), "MULTIPLE_RESULTS")
    except ExportError:
        raise
    except Exception:  # noqa: BLE001 - redact driver text containing SQL, values or credentials
        raise ExportError("SOURCE_QUERY_FAILED") from None


def export_cursor(
    cursor, output: Path, *, batch_size: int = _BATCH, profile: Profile | None = None, **options
) -> dict:
    """Exhaust one caller-owned, already-executed DB-API cursor with bounded fetchmany."""
    return export_rows(
        _cursor_rows(cursor, batch_size, profile),
        output,
        batch_size=batch_size,
        profile=profile,
        **options,
    )


def _query_rows(query, batch_size, profile):
    try:
        import teradatasql
    except ImportError:
        raise ExportError("PRODUCER_DRIVER_UNAVAILABLE") from None
    try:
        options = {key: os.environ["PNET_TD_" + key.upper()] for key in ("host", "user", "password")}
        _check(all(options.values()), "PRODUCER_NOT_CONFIGURED")
        options["sslmode"] = "VERIFY-FULL"
        if ca := os.environ.get("PNET_TD_SSLCA"):
            options["sslca"] = ca
    except KeyError:
        raise ExportError("PRODUCER_NOT_CONFIGURED") from None
    try:
        with closing(teradatasql.connect(**options)) as conn, closing(conn.cursor()) as cursor:
            cursor.execute(query)
            yield from _cursor_rows(cursor, batch_size, profile)
    except ExportError:
        raise
    except Exception:  # noqa: BLE001 - redact driver text containing SQL, values or credentials
        raise ExportError("SOURCE_QUERY_FAILED") from None


def export_query(
    query: str, output: Path, *, batch_size: int = _BATCH, profile: Profile | None = None, **options
) -> dict:
    """One operator-reviewed, complete SELECT through a restricted read-only account."""
    try:
        assert_read_only(query)
    except SqlError:
        raise ExportError("READ_ONLY_QUERY_REQUIRED") from None
    _check(
        not re.search(
            r"\b(?:TOP|SAMPLE|LIMIT|OFFSET|FETCH|CALL|REPLACE|RENAME|COLLECT|LOCKING|DATABASE|MODIFY|ABORT)\b|\{",
            query,
            re.IGNORECASE,
        )
        and not re.search(r"\bSELECT\s+(?:\w+\.)?\*", query, re.IGNORECASE),
        "FULL_READ_REQUIRED",
    )
    rows = _query_rows(query, batch_size, profile)
    with closing(rows):
        return export_rows(
            rows,
            output,
            batch_size=batch_size,
            profile=profile,
            query_sha=sha256(query.encode()).hexdigest(),
            **options,
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    export = sub.add_parser("export")
    source = export.add_mutually_exclusive_group(required=True)
    source.add_argument("--input-jsonl", type=Path)
    source.add_argument("--query", type=Path)
    export.add_argument("--output", type=Path, required=True)
    export.add_argument("--source-timezone", required=True)
    export.add_argument("--captured-at-utc", required=True)
    export.add_argument("--profile", type=Path)
    export.add_argument("--batch-size", type=int, default=_BATCH)
    export.add_argument("--expected-rows", type=int)
    verify = sub.add_parser("verify")
    verify.add_argument("output", type=Path)
    verify.add_argument("--manifest-sha")
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            result = validate_export(args.output, manifest_sha=args.manifest_sha)
        else:
            options = {
                "source_timezone": args.source_timezone,
                "captured_at_utc": args.captured_at_utc,
                "profile": _profile(strict_loads(_small(args.profile))) if args.profile else None,
                "batch_size": args.batch_size,
                "expected_rows": args.expected_rows,
            }
            if args.query:
                result = export_query(_small(args.query, 65536).decode(), args.output, **options)
            else:
                result = export_rows(_lines(args.input_jsonl), args.output, **options)
        print(
            canonical_bytes(
                {
                    "rows": result["rows"],
                    "content_sha": result["content_sha"],
                    "manifest_sha": _digest(args.output / "manifest.json"),
                }
            ).decode()
        )
        return 0
    except ExportError as exc:
        print(str(exc), file=sys.stderr)
    except (OSError, ValueError, OverflowError):
        print("INVALID_INPUT_OR_EXPORT", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
