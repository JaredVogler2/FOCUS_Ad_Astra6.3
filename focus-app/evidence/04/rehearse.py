"""Synthetic-only stage 04 rehearsal. SQL mode requires the disposable smoke fixture."""

import argparse
import json
import os
import sys
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from hashlib import sha256
from time import perf_counter_ns

from focus.config import load_settings
from focus.data.sql import SqlCatalog, SqlConnectionFactory, bulk_insert

from .check_bulk import TimedCursor
from .check_roles import check_roles
from .projections import KEYS, POLICY, ROOT, RUN, Case


def settings(env):
    name = env.get("FOCUS_VERIFY_DB")
    if name not in {"FOCUS_VERIFY", "FOCUS_REVIEW_3B9E694"} or env.get("FOCUS_VERIFY_PORT") != "16393":
        raise ValueError("Only the disposable loopback fixture is supported")
    return load_settings(
        {
            "FOCUS_MODE": "fixture",
            "FOCUS_SQL_HOST": "127.0.0.1",
            "FOCUS_SQL_PORT": "16393",
            "FOCUS_SQL_USER": "sa",
            "FOCUS_SQL_DATABASE": name,
            "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
            "FOCUS_SQL_PASSWORD": env["FOCUS_VERIFY_PASSWORD"],
            # A single 50-line rollback took longer than the original 600s timeout.
            # This changes the test client only. Operational budgets stay fixed.
            "FOCUS_SQL_READ_TIMEOUT_SECONDS": "1800",
        }
    )


class Digest:
    """Hash framed JSON rows, preserving native text, nulls, booleans and UTC instants."""

    def __init__(self):
        self.hash = sha256()
        self.count = 0

    @staticmethod
    def _stamp(value):
        if type(value) is not datetime:
            raise TypeError("Unsupported fixture field")
        # SQL datetime2 has no offset. All instants in this experiment are UTC.
        if value.tzinfo is not None:
            value = value.astimezone(UTC).replace(tzinfo=None)
        return value.isoformat(timespec="microseconds")

    def add(self, values):
        self.hash.update(
            json.dumps(
                values, ensure_ascii=False, separators=(",", ":"), allow_nan=False, default=self._stamp
            ).encode("utf-8")
        )
        self.hash.update(b"\n")
        self.count += 1

    def receipt(self):
        return self.count, self.hash.hexdigest()


def verify_rows(table, observed, expected):
    if observed != expected:
        raise RuntimeError(f"Readback mismatch in {table}")


def _clock():
    return perf_counter_ns() // 1000


def _progress(message):
    print(message, file=sys.stderr, flush=True)


class StorageProfile:
    """Observe the restricted session through a separate disposable DBA connection.

    File counters cover the database, including background and deferred writes.
    Log occupancy is a gauge. Neither is the amount logged by a transaction.
    """

    def __init__(self, observer, worker):
        self.cur = observer
        worker.execute("SELECT @@SPID")
        self.worker_id = worker.fetchone()[0]
        self.cur.execute("SET LOCK_TIMEOUT 5000")
        self.previous = self._capture()
        self.phases = {}

    def _capture(self):
        cur = self.cur
        cur.execute(
            """
            SELECT cpu_time, logical_reads, reads, writes,
                   (SELECT COALESCE(SUM(t.database_transaction_log_bytes_used),0)
                    FROM sys.dm_tran_database_transactions t
                    JOIN sys.dm_tran_session_transactions s ON s.transaction_id=t.transaction_id
                    WHERE s.session_id=%s AND t.database_id=DB_ID()),
                   (SELECT used_log_space_in_bytes FROM sys.dm_db_log_space_usage)
            FROM sys.dm_exec_sessions WHERE session_id=%s AND session_id<>@@SPID
            """,
            (self.worker_id, self.worker_id),
        )
        cpu, logical, reads, writes, logged, used = cur.fetchone()
        cur.execute(
            "SELECT wait_type,wait_time_ms FROM sys.dm_exec_session_wait_stats "
            "WHERE session_id=%s AND wait_time_ms>0",
            (self.worker_id,),
        )
        waits = dict(cur.fetchall())
        cur.execute("""
            SELECT f.file_id, f.type_desc, CONVERT(bigint,f.size)*8192,
                   v.num_of_reads, v.num_of_bytes_read, v.io_stall_read_ms,
                   v.num_of_writes, v.num_of_bytes_written, v.io_stall_write_ms
            FROM sys.database_files f
            JOIN sys.dm_io_virtual_file_stats(DB_ID(),NULL) v ON f.file_id=v.file_id
        """)
        names = ("reads", "read_bytes", "read_stall_ms", "writes", "written_bytes", "write_stall_ms")
        files = {
            f"{kind}_{file_id}": {"size_bytes": size, **dict(zip(names, values, strict=True))}
            for file_id, kind, size, *values in cur.fetchall()
        }
        return {
            "worker": {"cpu_ms": cpu, "logical_reads": logical, "reads": reads, "writes": writes},
            "wait_ms": waits,
            "transaction_log_bytes": logged,
            "database_log_used_bytes": used,
            "files": files,
        }

    def finish(self, phase):
        before = self.previous
        after = self._capture()

        def delta(left, right):
            return {name: value - left.get(name, 0) for name, value in right.items()}

        if after["files"].keys() != before["files"].keys() or not after["files"]:
            raise RuntimeError("SQL file inventory changed during the rehearsal")
        files = {}
        for name, current in after["files"].items():
            changes = delta(before["files"][name], current)
            changes["growth_bytes"] = changes.pop("size_bytes")
            files[name] = {**changes, "size_bytes_after": current["size_bytes"]}
        self.phases[phase] = {
            "worker": delta(before["worker"], after["worker"]),
            "wait_ms": delta(before["wait_ms"], after["wait_ms"]),
            "transaction_log_bytes_before": before["transaction_log_bytes"],
            "transaction_log_bytes_after": after["transaction_log_bytes"],
            "database_log_used_bytes_before": before["database_log_used_bytes"],
            "database_log_used_bytes_after": after["database_log_used_bytes"],
            "files": files,
        }
        self.previous = after


def _inventory(case, catalog, batch, cursor=None, *, compact=False, profile=None):
    # Keep only one line in memory. SQL reads in primary-key order, so each
    # line's subsequence is in the same order as the sorted fixture rows.
    tables = {
        key: {"rows": 0, "batches": 0, "json_bytes": 0, "write_us": 0, "db_calls_us": 0} for key in KEYS
    }
    expected = {key: {} for key in KEYS}
    columns = {}
    generation = 0
    for line in case.lines:
        start = _clock()
        data = case.line(line)
        for name, rows in data.items():
            fields = columns.setdefault(name, tuple(rows[0]))
            digest = Digest()
            for row in rows:
                if tuple(row) != fields:
                    raise RuntimeError("Inconsistent row shape")
                digest.add(tuple(row.values()))
            expected[name][line] = digest.receipt()
            tables[name]["rows"] += len(rows)
        generation += _clock() - start
        if cursor is not None:
            for name, rows in data.items():
                timer = TimedCursor(cursor)
                # Keep the single aircraft row in the original representation.
                pack = compact and len(rows) > 1
                start = _clock()
                block = bulk_insert(
                    timer,
                    catalog,
                    "focus.Snapshot" + name,
                    rows,
                    columns=columns[name],
                    batch_rows=batch,
                    common_id=case.snapshot if pack else None,
                    compressed=pack,
                )
                metrics = tables[name]
                metrics["write_us"] += _clock() - start
                metrics["db_calls_us"] += timer.elapsed // 1000
                metrics["batches"] += block.batches
                metrics["json_bytes"] += block.json_bytes
                if compact or profile:
                    metrics["compact"] = pack
                    metrics["bound_content_bytes"] = (
                        metrics.get("bound_content_bytes", 0) + timer.bound_bytes
                    )
                if block.rows != len(rows):
                    raise RuntimeError("Wrong batch count")
        del data, rows
        if line == case.lines.start or line % 5 == 0:
            _progress(f"Prepared {line - case.lines.start + 1}/{len(case.lines)} synthetic aircraft")
    if profile:
        profile.finish("generate_and_write")
    for name, key in KEYS.items():
        table = "focus.Snapshot" + name
        fields = catalog.bulk_columns(table, columns[name])
        metrics = tables[name]
        metrics["columns"] = columns[name]
        metrics["digest"] = sha256(json.dumps(sorted(expected[name].items())).encode()).hexdigest()
        if cursor is None:
            continue
        index = columns[name].index("LineNumber")
        projection = ",".join(col.quoted for col in fields)
        order = catalog.bulk_columns(table, (key,))[0].quoted
        query = (
            f"SELECT {projection} FROM {catalog.resolve(table)} WHERE SnapshotId=%s ORDER BY {order}"
        )
        start = _clock()
        actual = {line: Digest() for line in case.lines}
        cursor.execute(query, (case.snapshot,))
        for record in cursor:
            actual[record[index]].add(record)
        verify_rows(name, {line: acc.receipt() for line, acc in actual.items()}, expected[name])
        metrics["read_verify_us"] = _clock() - start
        metrics["verified_rows"] = sum(acc.count for acc in actual.values())
        _progress(f"Verified {metrics['verified_rows']} rows of {table}")
    if cursor is None:
        for metrics in tables.values():
            for key in ("batches", "json_bytes", "write_us", "db_calls_us"):
                del metrics[key]
    return {"generate_and_hash_us": generation, "tables": tables}


def _empty(cur, catalog, case):
    for suffix in ("", *KEYS):
        target = catalog.resolve("focus.Snapshot" + suffix)
        cur.execute(f"SELECT COUNT_BIG(*) FROM {target} WHERE SnapshotId=%s", (case.snapshot,))
        if cur.fetchone() != (0,):
            raise RuntimeError(f"Unexpected fixture rows in {target}")
    cur.execute("SELECT DATABASE_PRINCIPAL_ID('focus_projection_probe')")
    if cur.fetchone() != (None,):
        raise RuntimeError("Unexpected projection user")


def _checkpoint(receipt):
    # Retain the measurements even if cleanup later fails. Never report a
    # successful comparison until rollback and independent row counts pass.
    _progress(
        json.dumps({**receipt, "cleanup": "pending", "rows_after_rollback": None}, sort_keys=True)
    )


def _exercise(conn, cfg, catalog, case, batch, *, compact=False, observer=None):
    with closing(conn.cursor()) as cur:
        cur.execute(
            "SELECT DB_NAME(), USER_NAME(), @@TRANCOUNT, XACT_STATE(), "
            "CONVERT(varchar(64),SERVERPROPERTY('ProductVersion'))"
        )
        name, user, depth, state, version = cur.fetchone()
        if (name, user, depth, state) != (cfg.sql_database, "dbo", 1, 1) or not version.startswith(
            "16."
        ):
            raise RuntimeError("Expected a disposable SQL Server 2022 smoke installation")
        cur.execute(
            f"SELECT Mode, Status, PolicyId FROM {catalog.resolve('focus.SourceRun')} "
            "WHERE SourceRunId=%s",
            (RUN,),
        )
        if cur.fetchone() != ("FIXTURE", "COMPLETE", POLICY):
            raise RuntimeError("Run check_bulk on the fresh smoke fixture first")
        _empty(cur, catalog, case)
        cur.execute(
            "SET XACT_ABORT ON; SET NOCOUNT ON; CREATE USER [focus_projection_probe] WITHOUT LOGIN; "
            "ALTER ROLE [focus_source_worker] ADD MEMBER [focus_projection_probe]"
        )
        try:
            cur.execute("EXECUTE AS USER = 'focus_projection_probe'")
            try:
                cur.execute("SELECT IS_MEMBER('db_owner'),IS_MEMBER('focus_source_worker')")
                if cur.fetchone() != (0, 1):
                    raise RuntimeError("Projection role check failed")
                profile = StorageProfile(observer, cur) if observer is not None else None
                start = _clock()
                header = case.header()
                bulk_insert(cur, catalog, "focus.Snapshot", [header], columns=header)
                target = catalog.resolve("focus.Snapshot")
                cur.execute(
                    f"SELECT ContentSha,DECOMPRESS(PayloadGzip),CensusAircraft,CensusJobs "
                    f"FROM {target} WHERE SnapshotId=%s AND Namespace='FIXTURE'",
                    (case.snapshot,),
                )
                if cur.fetchone() != (
                    case.payload.content_sha,
                    case.payload.raw,
                    len(case.lines),
                    header["CensusJobs"],
                ):
                    raise RuntimeError("Snapshot header readback mismatch")
                if profile:
                    profile.finish("header")
                receipt = _inventory(case, catalog, batch, cur, compact=compact, profile=profile)
                receipt["storage_trial_us"] = _clock() - start
                if compact or profile:
                    receipt["compact"] = compact
                if profile:
                    profile.finish("read_verify")
                    receipt["storage_profile"] = profile.phases
                _checkpoint(receipt)
            finally:
                cur.execute("REVERT")
        finally:
            start = _clock()
            conn.rollback()
        receipt["rollback_us"] = _clock() - start
        if profile:
            profile.finish("rollback")
        _empty(cur, catalog, case)
        receipt.update(
            sql_server=version, role="focus_source_worker", rows_after_rollback=0, batch_rows=batch
        )
        return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aircraft", type=int, choices=range(1, 51), default=1, metavar="1..50")
    parser.add_argument(
        "--sql", action="store_true", help="Use loopback SQL after check_bulk and roll back"
    )
    parser.add_argument(
        "--batch-rows", type=int, choices=range(1, 10001), default=10000, metavar="1..10000"
    )
    parser.add_argument(
        "--compact", action="store_true", help="Share SnapshotId and gzip multi-row SQL projections"
    )
    parser.add_argument(
        "--profile", action="store_true", help="Measure SQL worker, log and file I/O by phase"
    )
    args = parser.parse_args()
    if (args.compact or args.profile) and not args.sql:
        parser.error("--compact and --profile require --sql")
    case = Case(args.aircraft)
    catalog = SqlCatalog(ROOT)
    report = {
        "scope": "synthetic SQL projections" if args.sql else "synthetic generation only",
        "spec": case.spec,
        "snapshot_id": case.snapshot,
        "schema": catalog.spec_sha256,
        "python": sys.version.split()[0],
        "schedule_produced": False,
        "end_to_end_seconds": None,
    }
    if args.sql:
        import pymssql

        report["pymssql"] = pymssql.__version__
        cfg = settings(os.environ)
        factory = SqlConnectionFactory(cfg)
        with closing(factory.connect()) as conn:
            report["permissions"] = check_roles(conn, ROOT)
        with ExitStack() as stack:
            conn = stack.enter_context(closing(factory.connect()))
            observer = None
            if args.profile:
                monitor = stack.enter_context(closing(factory.connect()))
                monitor.autocommit(True)
                observer = stack.enter_context(closing(monitor.cursor()))
            report.update(
                _exercise(
                    conn, cfg, catalog, case, args.batch_rows, compact=args.compact, observer=observer
                )
            )
    else:
        report.update(_inventory(case, catalog, args.batch_rows))
    if sys.platform.startswith("linux"):
        import resource

        report["python_peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
