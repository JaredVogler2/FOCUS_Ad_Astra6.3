"""Seed the eight synthetic EVENT feeds on the disposable SQL Server 2022 replica once."""

import json

from focus.config import load_settings
from focus.data.datasets import REGISTRY, read_fixture
from focus.data.sql import SqlConnectionFactory, SqlError
from focus.data.sql_store import SqlStore
from focus.performance.actuals import FEEDS
from tools.load_source_replica import _require_replica, _stamp


def load(settings):
    _require_replica(settings)
    scenario = "manufacturing_demo"
    directory = settings.app_root / "fixtures" / "inputs" / scenario
    if directory.resolve() != directory.absolute():
        raise ValueError("INVALID_SCENARIO")
    store = SqlStore(SqlConnectionFactory(settings))
    counts = {}
    with store.transaction() as cursor:
        cursor.execute(
            "SELECT DB_NAME(),USER_NAME(),CONVERT(int,SERVERPROPERTY('ProductMajorVersion')),@@TRANCOUNT"
        )
        if cursor.fetchone() != ("FOCUS_VERIFY", "dbo", 16, 1):
            raise ValueError("DISPOSABLE_REPLICA_REQUIRED")
        receipts = store.resolve("focus_stage.ProducerReceipt")
        for feed in FEEDS:
            spec = REGISTRY[feed.name]
            if spec.source_object not in store.catalog.landing_tables or spec.feed_kind != "EVENT":
                raise ValueError("OBJECT_NOT_ALLOWLISTED")
            table = store.resolve(spec.source_object)
            # Planning receipts may already be installed by load_source_replica.
            cursor.execute(
                f"SELECT 1 FROM {receipts} WITH (TABLOCKX,HOLDLOCK) WHERE Feed=%s", (spec.name,)
            )
            if cursor.fetchone():
                raise ValueError("REPLICA_ALREADY_LOADED")
            cursor.execute(f"SELECT TOP (1) 1 FROM {table} WITH (TABLOCKX,HOLDLOCK)")
            if cursor.fetchone():
                raise ValueError("REPLICA_ALREADY_LOADED")
            receipt, rows = read_fixture(directory, spec)
            if receipt.get("complete") is not True:
                raise ValueError("RECEIPT_INCOMPLETE")
            fields = {c.name: c.quoted for c in spec.columns}
            columns = ",".join(fields[spec.physical[key]] for key in spec.projection)
            placeholders = ",".join("%s" for _ in spec.projection)
            statement = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
            for ordinal, row in enumerate(rows):
                values = tuple(
                    _stamp(row[k]) if k.endswith("_UTC") else row[k] for k in spec.projection
                )
                try:
                    cursor.execute(statement, values)
                except Exception as exc:  # noqa: BLE001 - never surface driver messages or row data
                    number = exc.args[0] if exc.args and type(exc.args[0]) is int else None
                    raise ValueError("REPLICA_ROW_FAILED", spec.name, ordinal, number) from None
            cursor.execute(
                f"INSERT INTO {receipts} (Feed,FeedKind,Complete,CertifiedEmpty,CurrentBatchId,"
                "RowsPublished,CoveredThroughUtc,Producer,UpstreamRevision,MappingVersion,UpdatedAtUtc) "
                "VALUES (%s,'EVENT',1,%s,NULL,NULL,%s,'synthetic',%s,'v1',%s)",
                (
                    spec.name,
                    receipt["certified_empty"],
                    _stamp(receipt["covered_through_utc"]),
                    scenario,
                    _stamp(receipt["captured_at_utc"]),
                ),
            )
            counts[spec.name] = len(rows)
    return counts


def main():
    try:
        counts = load(load_settings())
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
    print(
        json.dumps({"status": "ok", "scenario": "manufacturing_demo", "feeds": counts}, sort_keys=True)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
