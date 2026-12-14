"""Can the previous cut still be read under an explicitly locked SQL Server insert?"""

import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from focus.codec import canonical_bytes, strict_loads
from focus.data import projections, sql
from focus.data.phase_projection import EDGE, PHASE
from focus.data.sql_store import SqlStore
from focus.simulation.benchmark import _child
from focus.simulation.benchmark_failures import error_code
from tools import benchmark_cycle as cycle
from tools.benchmark_cycle import _require

from ..reuse_sql import compare as base
from ..typed_sql.compare import transaction

MODES = ("direct", "table", "table", "direct")
TABLES = frozenset((EDGE, PHASE))
BASE = sql._insert_statement


def statement(table, target):
    """Only modify the two generated statements for this isolated source experiment."""
    _require(table in TABLES)

    def emit(name, columns, *, shared=False, compressed=False):
        _require(name == target and columns == projections._fields(table) and shared and not compressed)
        command = BASE(target, columns, shared=True)
        prefix = "INSERT INTO " + target
        _require(command.startswith(prefix + " ("))
        return command.replace(prefix, prefix + " WITH (TABLOCK)", 1)

    return emit


def previous_index(path, source, entry):
    _require(entry.table in TABLES and entry.rows == len(source))
    return {"table": entry.table, "rows": entry.rows, "sha256": entry.sha256}


def read_previous(reader, table, previous, current, writer):
    """Read the entire prior digest, reject visibility of the uncommitted second cut."""
    start = perf_counter_ns()
    prior = previous["index"][table]
    entry = projections.TableDigest(**prior)
    with reader.transaction() as cursor:
        cursor.execute(
            "SET LOCK_TIMEOUT 3000; SELECT @@SPID,is_read_committed_snapshot_on, "
            "IS_ROLEMEMBER('focus_source_worker'),IS_SRVROLEMEMBER('sysadmin') "
            "FROM sys.databases WHERE database_id=DB_ID()"
        )
        session, rcsi, role, admin = cursor.fetchone()
        _require(session != writer and rcsi and role and not admin)
        cursor.execute(
            f"SELECT COUNT_BIG(*) FROM {reader.resolve(table)} WHERE SnapshotId=%s", (current,)
        )
        _require(cursor.fetchone() == (0,), "PARTIAL_ROWS_VISIBLE")
        indexed = projections._verify_projection_table(cursor, reader.catalog, previous["sid"], entry)
        _require(indexed, "INDEX_ORDER_REQUIRED")
    return perf_counter_ns() - start


def worker(params):
    reader = None
    build = cycle._services

    def services(arg):
        nonlocal reader
        svc = build(arg)
        store = svc.repositories.plans.store
        _require(isinstance(store, SqlStore))
        reader = SqlStore(store.factory, store.catalog)
        return svc

    def sample(cur, catalog, entry, records, sid, mode, owner, previous, path):
        table = entry.table
        target = catalog.resolve(table)
        _require(table in TABLES and mode in MODES and reader is not None)
        _require(reader.resolve(table) == target and previous["sid"] != sid)
        identity = transaction(cur)
        _require(identity[0] == owner)

        def count():
            cur.execute(f"SELECT COUNT_BIG(*) FROM {target} WHERE SnapshotId=%s", (sid,))
            return cur.fetchone()[0]

        _require(count() == 0)
        cur.execute("SAVE TRANSACTION WriteTrial")
        chosen = BASE if mode == "direct" else statement(table, target)
        with patch.object(sql, "_insert_statement", chosen), sql.observe_bulk_inserts():
            start = perf_counter_ns()
            check = projections._CheckedStream(records, entry)
            values = sql._ScalarRows(table, catalog.bulk_columns(table), check.rows())
            from focus.data import snapshot_progress

            with snapshot_progress.observe(None), sql.binary_insert_trial() as rpc:
                sent = sql.bulk_insert(cur, catalog, table, values, common_id=sid, batch_rows=10000)
            elapsed = perf_counter_ns() - start
            _require(check.verified and rpc["rows"] == sent.rows == entry.rows == count())
            _require(sent.json_bytes == rpc["batch_bytes"] and sent.batches == rpc["inserts"])
        read_ns = read_previous(reader, table, previous, sid, owner[0])
        start = perf_counter_ns()
        _require(projections._verify_projection_table(cur, catalog, sid, entry))
        verify_ns = perf_counter_ns() - start
        start = perf_counter_ns()
        cur.execute("ROLLBACK TRANSACTION WriteTrial")
        rollback_ns = perf_counter_ns() - start
        _require(count() == 0 and transaction(cur) == identity)
        return {
            "mode": mode,
            "rows": entry.rows,
            "sha256": entry.sha256,
            "transferred_bytes": rpc["batch_bytes"],
            "sent": sent.rows,
            "delta": None,
            "batches": sent.batches,
            "wall_ns": elapsed,
            "prior_read_ns": read_ns,
            "verify_ns": verify_ns,
            "rollback_ns": rollback_ns,
            "remaining": 0,
            "prior_rows": previous["index"][table]["rows"],
            "visible_new_rows": 0,
        }

    with (
        patch.object(cycle, "_services", services),
        patch.object(base, "index", previous_index),
        patch.object(base, "sample", sample),
        patch.object(base, "TABLES", TABLES),
        patch.object(base, "MODES", MODES),
    ):
        return base.worker(params)


def isolated(request, home, timeout, observe, *, module, env):
    _require(module == "tools.benchmark_cycle")
    return _child(request, home, timeout, observe, module="evidence.30.write_sql.compare", env=env)


def run():
    with patch.object(base, "isolated", isolated), patch.object(base, "TABLES", TABLES):
        result = base.run()
    return dict(result, driver_sha=sha256(Path(__file__).read_bytes()).hexdigest(), synthetic=True)


if __name__ == "__main__":
    if os.environ.get("FOCUS_ROLE") == "source":
        try:
            result = worker(strict_loads(sys.stdin.buffer.read()))
        except Exception as exc:  # noqa: BLE001 - no worker inputs or SQL text
            result = {"error": error_code(exc)}
        sys.stdout.buffer.write(canonical_bytes(result) + b"\n")
    else:
        print(json.dumps(run(), indent=2, sort_keys=True))
