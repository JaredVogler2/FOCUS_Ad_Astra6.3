"""Loopback SQL Server only. Compare storage of identical local temporary tables.

Each copy has all original columns, clustered key, unique and secondary indexes.
The original schema is untouched. Foreign keys, triggers, defaults and business
checks are outside this isolated storage measurement. It is not a write SLA.
"""

import argparse
import json
import os
from collections import Counter
from contextlib import closing
from importlib import import_module
from time import perf_counter_ns

import yaml

from focus.data.sql import SqlCatalog, SqlConnectionFactory, bulk_insert

fixture = import_module("evidence.04.rehearse")
TABLES = ("focus.SnapshotJob", "focus.SnapshotPhase", "focus.SnapshotEdge")
MODES = ("NONE", "ROW", "PAGE")
TEMP = "[#focus_storage_measurement]"


def _us():
    return perf_counter_ns() // 1000


class TempCatalog:
    """Reuse the checked JSON writer with a single fixed session-local target."""

    def __init__(self, catalog, table):
        if table not in TABLES:
            raise ValueError("Not a benchmark table")
        self.catalog = catalog
        self.table = table

    def resolve(self, name):
        if name != self.table:
            raise ValueError("Unexpected benchmark target")
        return TEMP

    def bulk_columns(self, name, columns=None):
        self.resolve(name)
        return self.catalog.bulk_columns(name, columns)


def _create(cur, catalog, definition, mode):
    if mode not in MODES:
        raise ValueError("Unexpected compression mode")
    table = definition["name"]
    fields = catalog.bulk_columns(table)
    names = {c.name: c.quoted for c in fields}

    def quoted(columns):
        return ",".join(names[name] for name in columns)

    columns = ",".join(
        f"{c.quoted} {c.sql_type} {'NULL' if c.nullable else 'NOT NULL'}" for c in fields
    )
    setting = f" WITH (DATA_COMPRESSION = {mode})"
    cur.execute(f"CREATE TABLE {TEMP} ({columns})")
    cur.execute(f"CREATE UNIQUE CLUSTERED INDEX [pk] ON {TEMP} ({quoted(definition['pk'])}){setting}")
    for i, keys in enumerate(definition.get("unique", {}).values()):
        cur.execute(f"CREATE UNIQUE NONCLUSTERED INDEX [u{i}] ON {TEMP} ({quoted(keys)}){setting}")
    for i, index in enumerate(definition.get("indexes", {}).values()):
        include = f" INCLUDE ({quoted(index['include'])})" if index.get("include") else ""
        cur.execute(
            f"CREATE NONCLUSTERED INDEX [ix{i}] ON {TEMP} ({quoted(index['cols'])}){include}{setting}"
        )


def _storage(cur, mode, n):
    cur.execute("""
        SELECT i.index_id, p.data_compression_desc, s.row_count,
               s.used_page_count, s.reserved_page_count, s.in_row_data_page_count,
               s.lob_used_page_count, s.row_overflow_used_page_count
        FROM tempdb.sys.dm_db_partition_stats s
        JOIN tempdb.sys.partitions p ON p.partition_id=s.partition_id
        JOIN tempdb.sys.indexes i ON i.object_id=s.object_id AND i.index_id=s.index_id
        WHERE s.object_id=OBJECT_ID(N'tempdb..#focus_storage_measurement')
        ORDER BY i.index_id
    """)
    pages = []
    for index, compression, count, used, reserved, leaf, lob, overflow in cur.fetchall():
        if compression != mode or count != n:
            raise RuntimeError("Index compression or row count mismatch")
        pages.append(
            {
                "index_id": index,
                "used_pages": used,
                "reserved_pages": reserved,
                "leaf_pages": leaf,
                "lob_pages": lob,
                "overflow_pages": overflow,
            }
        )
    if not pages or pages[0]["index_id"] != 1:
        raise RuntimeError("Missing clustered storage accounting")
    used = sum(index["used_pages"] for index in pages)
    return {
        "indexes": pages,
        "used_pages": used,
        "used_kib": 8 * used,
        "clustered_kib": 8 * pages[0]["used_pages"],
        "secondary_kib": 8 * (used - pages[0]["used_pages"]),
    }


def _text_statistics(cur, columns, count):
    """Logical text bytes, excluding variable-field metadata and index copies."""
    text = [c for c in columns if "char(" in c.sql_type]
    metrics = ",".join(
        f"COUNT_BIG({c.quoted}),SUM(CONVERT(bigint,DATALENGTH({c.quoted}))),MAX(DATALENGTH({c.quoted}))"
        for c in text
    )
    cur.execute(f"SELECT {metrics} FROM {TEMP}")
    values = iter(cur.fetchone())
    details = []
    for col in text:
        present, size, maximum = next(values), next(values) or 0, next(values)
        width = col.sql_type.partition("(")[2][:-1]
        width = None if width == "max" else int(width) * (2 if col.sql_type.startswith("n") else 1)
        details.append(
            {
                "column": col.name,
                "sql_type": col.sql_type,
                "width_bytes": width,
                "nulls": count - present,
                "logical_bytes": size,
                "max_observed_bytes": maximum,
            }
        )
    return sorted(details, key=lambda item: (-item["logical_bytes"], item["column"]))


def _trial(cur, catalog, definition, records, mode):
    name = definition["name"]
    fields = catalog.bulk_columns(name)
    _create(cur, catalog, definition, mode)
    start = _us()
    report = bulk_insert(
        cur,
        catalog,
        name,
        records,
        columns=tuple(records[0]),
        batch_rows=10000,
        common_id=records[0]["SnapshotId"],
    )
    write_us = _us() - start
    before = _storage(cur, mode, report.rows)
    start = _us()
    cur.execute(f"ALTER INDEX ALL ON {TEMP} REBUILD WITH (DATA_COMPRESSION = {mode})")
    rebuild_us = _us() - start
    after = _storage(cur, mode, report.rows)
    projection = ",".join(c.quoted for c in fields)
    order = ",".join(c.quoted for c in catalog.bulk_columns(name, definition["pk"]))
    start = _us()
    digest = fixture.Digest()
    cur.execute(f"SELECT {projection} FROM {TEMP} ORDER BY {order}")
    for row in cur:
        digest.add(row)
    read_hash_us = _us() - start
    seen, sha = digest.receipt()
    if seen != len(records) or seen != report.rows:
        raise RuntimeError("Incomplete readback")
    return {
        "mode": mode,
        "rows": seen,
        "sha256": sha,
        "batches": report.batches,
        "write_us": write_us,
        "read_hash_us": read_hash_us,
        "rebuild_us": rebuild_us,
        "before_rebuild": before,
        "after_rebuild": after,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, choices=(1, 2, 3, 4), default=2)
    args = parser.parse_args()
    cfg = fixture.settings(os.environ)
    catalog = SqlCatalog(cfg.app_root)
    path = cfg.app_root / "schema/tables/05_focus_snapshot_work.yaml"
    tables = {t["name"]: t for t in yaml.safe_load(path.read_bytes())["tables"]}
    case = fixture.Case(1)
    data = case.line(case.lines.start)
    results = {}
    with closing(SqlConnectionFactory(cfg).connect()) as conn, closing(conn.cursor()) as cur:
        cur.execute(
            "SELECT DB_NAME(), CONVERT(varchar(64),SERVERPROPERTY('ProductVersion')), @@TRANCOUNT"
        )
        database, version, depth = cur.fetchone()
        if database != cfg.sql_database or not version.startswith("16.") or depth != 1:
            raise ValueError("Only the disposable SQL Server 2022 fixture is supported")
        cur.execute("SET NOCOUNT ON; SET XACT_ABORT ON")
        for table in TABLES:
            target = TempCatalog(catalog, table)
            records = data[table.removeprefix("focus.Snapshot")]
            columns = target.bulk_columns(table)
            digest = fixture.Digest()
            for record in records:
                digest.add(tuple(record.get(c.name) for c in columns))
            count, expected = digest.receipt()
            result = {
                "rows": count,
                "source_sha256": expected,
                "trials": [],
                "column_types": Counter(c.sql_type.split("(")[0] for c in columns),
            }
            for run in range(args.repeat):
                for mode in MODES if run % 2 == 0 else reversed(MODES):
                    try:
                        trial = _trial(cur, target, tables[table], records, mode)
                        if trial["sha256"] != expected:
                            raise RuntimeError(f"Projection readback failed for {table}")
                        if not result["trials"]:
                            result["text_columns"] = _text_statistics(cur, columns, count)
                        result["trials"].append({"pass_number": run + 1, **trial})
                    finally:
                        # The table itself was created inside this transaction.
                        conn.rollback()
                    cur.execute("SELECT OBJECT_ID(N'tempdb..#focus_storage_measurement')")
                    if cur.fetchone() != (None,):
                        raise RuntimeError("Benchmark table survived rollback")
            results[table] = result
    print(
        json.dumps(
            {
                "scope": __doc__,
                "sql_server": version,
                "synthetic": True,
                "rows_per_mode": sum(v["rows"] for v in results.values()),
                "schema": catalog.spec_sha256,
                "repeats": args.repeat,
                "complete_readback": True,
                "temporary_tables_remaining": 0,
                "tables": results,
            },
            sort_keys=True,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
