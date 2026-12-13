"""Loopback-only transfer check for a disposable FOCUS test database.

Run after tools/verify_sql_server.sh. No application credentials. All transient
test privileges and bulk rows disappear on rollback. The disposable SQL smoke
fixtures supply the parent plan and remain until container teardown.
"""

import argparse
import json
import os
import sys
from contextlib import closing
from datetime import UTC, datetime
from hashlib import sha256
from time import perf_counter_ns

from focus.config import load_settings
from focus.data.sql import SqlCatalog, SqlConnectionFactory, bulk_insert, encode_payload

TABLE = "focus.PlanJobDisposition"
PLAN = "PLN-" + "1" * 64  # Synthetic parent in sql/tests/02_publication_test.sql
COUNT = 100_000
WHEN = datetime(2026, 10, 26, 10, 10, 34, 567890, tzinfo=UTC)


def row(i):
    held = i % 3 == 0
    return {
        "PlanId": PLAN,
        "JobId": f"JOB-{i:064x}",
        "LineNumber": 1301 + i % 50,
        "Soi": f"JOB-{i:06d} ",
        "Team": None if held else "PROD-A",
        "Disposition": "BLOCKED" if held else "SCHEDULED",
        "ReasonCode": "TEST" if held else None,
        "ReasonDetail": "Vérifié — O'Brien #野 100%" if held else None,
        "ReleaseUtc": None if held else WHEN,
    }


class TimedCursor:
    """Track time inside DB-API calls independently of producer and JSON encoding."""

    def __init__(self, cursor):
        self.cursor = cursor
        self.elapsed = 0
        self.bound_bytes = 0

    def execute(self, *args):
        if len(args) == 2:
            self.bound_bytes += sum(len(value) for value in args[1])
        start = perf_counter_ns()
        self.cursor.execute(*args)
        self.elapsed += perf_counter_ns() - start

    def fetchone(self):
        start = perf_counter_ns()
        row = self.cursor.fetchone()
        self.elapsed += perf_counter_ns() - start
        return row


def trial(batch_rows, *, shared=False, compressed=False, profile=None):
    import pymssql

    name = os.environ["FOCUS_VERIFY_DB"]
    if (
        name not in {"FOCUS_VERIFY", "FOCUS_REVIEW_3B9E694"}
        or os.environ["FOCUS_VERIFY_PORT"] != "16393"
    ):
        raise SystemExit("Only an isolated disposable database on 127.0.0.1:16393 is supported")
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    cfg = load_settings(
        {
            "FOCUS_SQL_HOST": "127.0.0.1",
            "FOCUS_SQL_PORT": "16393",
            "FOCUS_SQL_USER": "sa",
            "FOCUS_SQL_PASSWORD": os.environ["FOCUS_VERIFY_PASSWORD"],
            "FOCUS_SQL_TRUST_SERVER_CERTIFICATE": "true",
            "FOCUS_SQL_DATABASE": name,
        }
    )
    catalog = SqlCatalog(cfg.app_root)
    target = catalog.resolve(TABLE)
    fields = catalog.bulk_columns(TABLE)
    assert tuple(row(0)) == tuple(c.name for c in fields)
    projection = ",".join(c.quoted for c in fields if c.name != "ReleaseUtc")
    select = (
        f"SELECT {projection},CONVERT(varchar(27),[ReleaseUtc],126) "
        f"FROM {target} WHERE [PlanId]=%s AND [JobId] BETWEEN %s AND %s ORDER BY [JobId]"
    )
    check = f"SELECT COUNT_BIG(*) FROM {target} WHERE [PlanId]=%s AND [JobId] BETWEEN %s AND %s"
    with closing(SqlConnectionFactory(cfg).connect()) as conn, closing(conn.cursor()) as cur:
        # The last smoke test restored a clean installation. Prepare the same
        # parent records as the SQL protocol suite, keeping all FKs enabled.
        cur.execute("SELECT COUNT_BIG(*) FROM [focus].[PublishedPlan] WHERE [PlanId]=%s", (PLAN,))
        if not cur.fetchone()[0]:
            conn.autocommit(True)
            for filename in ("01_source_runs_test.sql", "02_publication_test.sql"):
                cur.execute((cfg.app_root / "sql/tests" / filename).read_text(encoding="utf-8"))
                while cur.nextset():
                    pass
            conn.autocommit(False)
        cur.execute("SET NOCOUNT ON; SET XACT_ABORT ON")
        cur.execute(
            "SELECT DB_NAME(),CONVERT(varchar(64),SERVERPROPERTY('ProductVersion')), @@TRANCOUNT"
        )
        database, version, transactions = cur.fetchone()
        assert database == name and transactions == 1
        cur.execute(check, (PLAN, row(0)["JobId"], row(COUNT - 1)["JobId"]))
        assert cur.fetchone() == (0,)
        payload = encode_payload({"job": "Vérifié #野", "release": WHEN})
        cur.execute(
            """SELECT DECOMPRESS(%s), CAST(N'' as xml).value(
            'xs:base64Binary(sql:column("b.val"))','varbinary(max)')
            FROM (SELECT CAST(%s AS varchar(max)) AS val) b""",
            (payload.payload_gzip, payload.payload_b64),
        )
        assert cur.fetchone() == (payload.raw, payload.raw)
        # Setup and readback are separate from the restricted INSERT timing.
        cur.execute(
            "CREATE USER [focus_json_probe] WITHOUT LOGIN; ALTER ROLE [focus_signer] ADD MEMBER [focus_json_probe]"
        )
        if profile:
            before = profile.capture(cur, target)
        cur.execute("EXECUTE AS USER = 'focus_json_probe'")
        try:
            cur.execute("SELECT IS_MEMBER('db_owner'),IS_MEMBER('focus_signer')")
            assert cur.fetchone() == (0, 1)
            timer = TimedCursor(profile.wrap(cur, target, fields) if profile else cur)
            start = perf_counter_ns()
            report = bulk_insert(
                timer,
                catalog,
                TABLE,
                (row(i) for i in range(COUNT)),
                batch_rows=batch_rows,
                common_id=PLAN if shared else None,
                compressed=compressed,
            )
            elapsed = perf_counter_ns() - start
            assert report.rows == COUNT
        finally:
            cur.execute("REVERT")
        diagnostics = profile.measure(cur, target, before) if profile else {}
        read_start = perf_counter_ns()
        cur.execute(select, (PLAN, row(0)["JobId"], row(COUNT - 1)["JobId"]))
        seen = 0
        fingerprint = sha256()
        for i, actual in enumerate(cur):
            expected = row(i)
            if expected["ReleaseUtc"]:
                expected["ReleaseUtc"] = WHEN.replace(tzinfo=None).isoformat()
            assert actual == tuple(expected.values()), ("Readback mismatch", i)
            fingerprint.update(actual[1].encode("ascii"))
            seen += 1
        assert seen == COUNT
        read_time = perf_counter_ns() - read_start
        conn.rollback()
        cur.execute(check, (PLAN, row(0)["JobId"], row(COUNT - 1)["JobId"]))
        assert cur.fetchone() == (0,)
    return {
        **diagnostics,
        "synthetic": True,
        "bound_content_bytes": timer.bound_bytes,
        "shared_plan_id": shared,
        "compressed": compressed,
        "scope": "fixture insert only, transaction rolled back",
        "python": sys.version.split()[0],
        "pymssql": pymssql.__version__,
        "sql_server": version,
        "role_during_insert": "focus_signer",
        "table": TABLE,
        "source": "synthetic generator",
        "rows": report.rows,
        "batches": report.batches,
        "json_bytes": report.json_bytes,
        "generate_encode_insert_us": elapsed // 1000,
        "batch_rows": batch_rows,
        "db_api_calls_us": timer.elapsed // 1000,
        "generation_validation_and_json_us": (elapsed - timer.elapsed) // 1000,
        "rows_per_second": COUNT * 1_000_000_000 // elapsed,
        "read_verify_us": read_time // 1000,
        "verified": seen,
        "ordered_job_ids_sha256": fingerprint.hexdigest(),
        "after_rollback": 0,
        "base64_and_gzip_bytes_verified": True,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch-rows", type=int, default=5000)
    args = parser.parse_args()
    print(json.dumps(trial(args.batch_rows), sort_keys=True))


if __name__ == "__main__":
    main()
