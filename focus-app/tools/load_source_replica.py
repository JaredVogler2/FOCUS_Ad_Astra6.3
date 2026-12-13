"""Seed exclusively a freshly created, loopback SQL Server 2022 replica. Never replace rows."""

import argparse
import json
import re
from datetime import UTC

from focus.config import load_settings
from focus.data.datasets import planning_datasets, read_fixture
from focus.data.source_values import canonical_row
from focus.data.sourcetime import parse_datetime
from focus.data.sql import SqlConnectionFactory, SqlError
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


def load(settings, scenario):
    _require_replica(settings)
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
            receipt, rows = read_fixture(directory, spec)
            table = store.resolve(spec.source_object)
            cur.execute(f"SELECT TOP (1) 1 FROM {table} WITH (TABLOCKX,HOLDLOCK)")
            if cur.fetchone():
                raise ValueError("REPLICA_ALREADY_LOADED")
            batch_id = "fixture-" + spec.name if spec.feed_kind == "SNAPSHOT" else None
            fields = {c.name: c.quoted for c in spec.columns}
            columns = [spec.physical[key] for key in spec.projection]
            # Fixture-only actors and binary selector keys are mandatory in
            # the replica, intentionally absent from the planning reader.
            extra = {
                "econ_mapping_revision": ("ImportedByKey",),
                "econ_scenario": ("CreatedByKey",),
                "econ_term": ("CreatedByKey", "SelectorKey"),
            }.get(spec.name, ())
            columns.extend(extra)
            if batch_id:
                columns.append("BatchId")
            if spec.name == "scope_receipt":
                columns.append("RowOrdinal")
            identifiers = ",".join(fields[name] for name in columns)
            # pymssql quotes all-ASCII byte parameters as character data.
            # Convert these three replica-only binary keys explicitly.
            placeholders = ",".join(
                "CONVERT(varbinary(256), %s)" if col in extra else "%s" for col in columns
            )
            stmt = f"INSERT INTO {table} ({identifiers}) VALUES ({placeholders})"
            for ordinal, raw in enumerate(rows):
                row, issues = canonical_row(spec, raw, ordinal)
                if issues:
                    raise ValueError("SOURCE_ROW_INVALID", spec.name, ordinal, issues[0].column)
                values = [row[name] for name in spec.projection]
                if extra:
                    values.append("synthetic-planning-actor")
                if spec.name == "econ_term":
                    if row["SelectorType"] != "CUSTOMER_MODEL":
                        raise ValueError("UNSUPPORTED_REPLICA_SELECTOR")
                    selector = row["CustomerCode"].encode("ascii")
                    if len(selector) != row["SelectorLength"]:
                        raise ValueError("SELECTOR_LENGTH_MISMATCH")
                    values.append(selector.decode("ascii"))
                if batch_id:
                    values.append(batch_id)
                if spec.name == "scope_receipt":
                    values.append(ordinal)
                try:
                    cur.execute(stmt, tuple(values))
                except Exception as exc:  # noqa: BLE001 - redact driver text and row data
                    number = exc.args[0] if exc.args and type(exc.args[0]) is int else None
                    raise ValueError("REPLICA_ROW_FAILED", spec.name, ordinal, number) from None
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
                        len(rows) if batch_id else None,
                        _stamp(receipt.get("covered_through_utc")),
                        "synthetic",
                        scenario,
                        "v1",
                        _stamp(receipt["captured_at_utc"]),
                    ),
                )
            counts[spec.name] = len(rows)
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
