"""Seed exclusively a freshly created, loopback SQL Server 2022 replica. Never replace rows."""

import argparse
import json
import re
from datetime import UTC

from focus.config import load_settings
from focus.data.datasets import planning_datasets, read_fixture
from focus.data.source_values import canonical_row, capture_converter
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlConnectionFactory, SqlError, _insert_statement
from focus.data.sql_store import SqlStore


def _stamp(value):
    if value is None:
        return None
    stamp = parse_datetime(value)
    if stamp.tzinfo is None:
        raise ValueError("NAIVE_DATETIME")
    return stamp.astimezone(UTC).replace(tzinfo=None).isoformat(timespec="microseconds")


def _require_replica(settings):
    if not (
        settings.env in ("ci", "test")
        and settings.mode == "fixture"
        and settings.sql_driver == "pymssql"
        and settings.sql_host == "127.0.0.1"
        and settings.sql_port == 16393
        and settings.sql_database == "FOCUS_VERIFY"
        and settings.sql_user == "sa"
        and settings.sql_placement == "schemas"
    ):
        raise ValueError("DISPOSABLE_REPLICA_REQUIRED")


_MAX_ROWS = 10_000
_MAX_BYTES = 4 * 1024 * 1024
_ACTOR_HEX = b"synthetic-planning-actor".hex()
_EXTRA = {
    "econ_mapping_revision": ("ImportedByKey",),
    "econ_scenario": ("CreatedByKey",),
    "econ_term": ("CreatedByKey", "SelectorKey"),
}


def _dated_shortages(rows, expected):
    # Only this benchmark scenario promises a date on every active shortage.
    # The existing typed binder checks each supplied date before SQL ingestion.
    count = 0
    for count, row in enumerate(rows, 1):
        if row.get("ETRAC_ECD") is None:
            raise ValueError("ETRAC_DATE_REQUIRED")
        yield row
    if count != expected:
        raise ValueError("RELEASE_ETRAC_MISMATCH")


def _source(fixture, directory, spec):
    if fixture is None:
        return read_fixture(directory, spec)
    if fixture.columns(spec.name) != list(spec.projection):
        raise ValueError("SCHEMA_DRIFT", spec.name)
    receipt = fixture.receipt(spec.name)
    if (
        type(receipt) is not dict
        or receipt.get("dataset") != spec.name
        or type(receipt.get("certified_empty")) is not bool
        or receipt.get("row_clock_column", spec.row_clock_column) != spec.row_clock_column
    ):
        raise ValueError("DATASET_INVALID", spec.name)
    rows = fixture.iter_rows(spec.name)
    if (
        spec.name == "etracs_active"
        and getattr(getattr(fixture, "spec", None), "etrac_dates", None) == "complete"
    ):
        rows = _dated_shortages(rows, sum(fixture.affected.values()))
    return receipt, rows


def _insert_rows(cur, table, spec, rows, batch_id):
    # Never add source or landing objects to the application's bulk allowlist.
    # Only this guarded installer writes the synthetic inputs. Use the same
    # typed, parameterized OPENJSON renderer as the application bulk path.
    fields = {c.name: c for c in spec.columns}
    columns = [spec.physical[key] for key in spec.projection]
    extra = _EXTRA.get(spec.name, ())
    columns.extend(extra)
    if batch_id:
        columns.append("BatchId")
    if spec.name == "scope_receipt":
        columns.append("RowOrdinal")
    stmt = _insert_statement(table, tuple(fields[name] for name in columns))
    encode = json.JSONEncoder(ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode
    convert = capture_converter()
    pending = []
    used = 2
    inserted = 0

    def flush():
        nonlocal inserted, used
        try:
            cur.execute(stmt, ("[" + ",".join(pending) + "]",))
            result = cur.fetchone()
        except Exception as exc:  # noqa: BLE001 - redact driver text and row data
            number = exc.args[0] if exc.args and type(exc.args[0]) is int else None
            raise ValueError("REPLICA_BATCH_FAILED", spec.name, inserted, number) from None
        if result != (len(pending),):
            raise ValueError("INSERT_COUNT_MISMATCH", spec.name, inserted)
        inserted += len(pending)
        pending.clear()
        used = 2

    # Reject values SQL Server could silently change during import.
    ansi = [
        (key, int(kind[5:-1]) if kind.startswith("char(") else None)
        for key, kind in spec.types.items()
        if kind.startswith(("char(", "varchar("))
    ]
    legacy = [key for key, kind in spec.types.items() if kind == "datetime"]
    for ordinal, raw in enumerate(rows):
        row, issues = canonical_row(spec, raw, ordinal, convert=convert)
        if issues:
            raise ValueError("SOURCE_ROW_INVALID", spec.name, ordinal, issues[0].column)
        for key, width in ansi:
            text = row[key]
            if text is not None and (not text.isascii() or (width and len(text) != width)):
                raise ValueError("SOURCE_ROW_INVALID", spec.name, ordinal, key)
        for key in legacy:
            if row[key] is not None and parse_datetime(row[key]).microsecond % 10000 not in (
                0,
                3000,
                7000,
            ):
                raise ValueError("SOURCE_ROW_INVALID", spec.name, ordinal, key)
        values = list(row.values())
        # The binder expects style 2 hex for binary fields. No change to the
        # exact actor or customer bytes stored by the previous row loader.
        if extra:
            values.append(_ACTOR_HEX)
        if spec.name == "econ_term":
            if row["SelectorType"] != "CUSTOMER_MODEL":
                raise ValueError("UNSUPPORTED_REPLICA_SELECTOR")
            selector = row["CustomerCode"].encode("ascii")
            if len(selector) != row["SelectorLength"]:
                raise ValueError("SELECTOR_LENGTH_MISMATCH")
            values.append(selector.hex())
        if batch_id:
            values.append(batch_id)
        if spec.name == "scope_receipt":
            values.append(ordinal)
        encoded = encode(values)
        if len(encoded) + 2 > _MAX_BYTES:
            raise ValueError("ROW_TOO_LARGE", spec.name, ordinal)
        if pending and used + 1 + len(encoded) > _MAX_BYTES:
            flush()
        used += len(encoded) + bool(pending)
        pending.append(encoded)
        if len(pending) == _MAX_ROWS:
            flush()
    if pending:
        flush()
    return inserted


def load(settings, scenario, *, fixture=None):
    _require_replica(settings)
    if fixture is not None and getattr(fixture, "synthetic", False) is not True:
        raise ValueError("SYNTHETIC_REQUIRED")
    if not re.fullmatch("[a-zA-Z0-9_-]+", scenario):
        raise ValueError("INVALID_SCENARIO")
    directory = settings.app_root / "fixtures" / "inputs" / scenario
    if directory.resolve() != directory.absolute():
        raise ValueError("INVALID_SCENARIO")
    store = SqlStore(SqlConnectionFactory(settings))
    counts = {}
    with store.transaction() as cur:
        cur.execute(
            "SELECT DB_NAME(),USER_NAME(),CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),@@TRANCOUNT"
        )
        if cur.fetchone() != ("FOCUS_VERIFY", "dbo", 16, 1):
            raise ValueError("DISPOSABLE_REPLICA_REQUIRED")
        receipts = store.resolve("focus_stage.ProducerReceipt")
        cur.execute(f"SELECT TOP (1) 1 FROM {receipts} WITH (TABLOCKX,HOLDLOCK)")
        if cur.fetchone():
            raise ValueError("REPLICA_ALREADY_LOADED")
        for spec in planning_datasets():
            # The active economics views were seeded by the approved SQL installer.
            if spec.layer == "DERIVED" or spec.source_object in store.catalog.programmability:
                continue
            if spec.source_object not in store.catalog.source_tables | store.catalog.landing_tables:
                raise ValueError("OBJECT_NOT_ALLOWLISTED")
            receipt, rows = _source(fixture, directory, spec)
            table = store.resolve(spec.source_object)
            cur.execute(f"SELECT TOP (1) 1 FROM {table} WITH (TABLOCKX,HOLDLOCK)")
            if cur.fetchone():
                raise ValueError("REPLICA_ALREADY_LOADED")
            batch_id = "fixture-" + spec.name if spec.feed_kind == "SNAPSHOT" else None
            count = _insert_rows(cur, table, spec, rows, batch_id)
            if receipt["certified_empty"] and count:
                raise ValueError("DATASET_INVALID", spec.name)
            cur.execute(f"SELECT COUNT_BIG(*) FROM {table}")
            if cur.fetchone() != (count,):
                raise ValueError("INSERT_COUNT_MISMATCH", spec.name)
            if spec.feed_kind:
                cur.execute(
                    f"INSERT INTO {receipts} (Feed,FeedKind,Complete,CertifiedEmpty,CurrentBatchId,"
                    "RowsPublished,CoveredThroughUtc,Producer,UpstreamRevision,MappingVersion,UpdatedAtUtc) "
                    "VALUES (%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        spec.name,
                        spec.feed_kind,
                        receipt["certified_empty"],
                        batch_id,
                        count if batch_id else None,
                        _stamp(receipt.get("covered_through_utc")),
                        "synthetic",
                        scenario,
                        "v1",
                        _stamp(receipt["captured_at_utc"]),
                    ),
                )
            counts[spec.name] = count
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True)
    args = parser.parse_args()
    try:
        counts = load(load_settings(), args.scenario)
    except (ValueError, SqlError, OSError) as exc:
        print(
            json.dumps(
                {
                    "status": "blocked",
                    "code": getattr(exc, "code", exc.args[0]),
                    "detail": list(exc.args[1:]) if isinstance(exc, ValueError) else [],
                }
            )
        )
        return 1
    print(json.dumps({"status": "ok", "scenario": args.scenario, "datasets": counts}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
