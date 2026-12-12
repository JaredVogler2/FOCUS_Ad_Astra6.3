"""Stage 00 SQL experiment only. Run on local disposable SQL after verify_sql_server.sh."""
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from time import perf_counter

import pymssql

ROOT = Path(__file__).resolve().parents[4]
DB = "FOCUS_REVIEW_3B9E694"
SNAP = "SNP-" + "c" * 64
POLICY = "POL-" + "a" * 64
TABLE = "focus.SnapshotEdge"
COLUMNS = ("SnapshotId,EdgeId,FromNodeId,ToNodeId,FromJobId,ToJobId,LineNumber,EdgeType,"
           "LagMinutes,IsHard,Basis,RawRelationshipType,RawIsHard,ConcurrencyMode,"
           "BridgedTaskCount,EvidenceRefsJson")
TYPES = ["varchar(80)"] * 6 + ["int", "varchar(16)", "int", "bit", "varchar(32)",
                             "varchar(30)", "char(1)", "varchar(20)", "int", "nvarchar(max)"]
SCHEMA = ",".join(f"{name} {typ} '$[{i}]'" for i, (name, typ) in enumerate(zip(COLUMNS.split(","), TYPES)))
WRITE = f"INSERT {TABLE} ({COLUMNS}) SELECT {COLUMNS} FROM OPENJSON(%s) WITH ({SCHEMA})"


def connect():
    # No remote server or arbitrary target. An empty, dedicated local database is mandatory.
    return pymssql.connect(server="127.0.0.1", port="16393", database=DB, user="sa",
                           password=os.environ["FOCUS_VERIFY_PASSWORD"], autocommit=True,
                           login_timeout=5, timeout=180, charset="UTF-8")


def scalar(cursor, sql):
    cursor.execute(sql)
    return cursor.fetchone()[0]


def setup(cursor):
    if scalar(cursor, "SELECT DB_NAME()") != DB or scalar(cursor, "SELECT COUNT(*) FROM focus.Snapshot"):
        raise RuntimeError("Requires a fresh, disposable FOCUS_REVIEW_3B9E694 after SQL tests")
    # This disposable fixture takes no log backups. Reclaim space BETWEEN samples only.
    cursor.execute("ALTER DATABASE [FOCUS_REVIEW_3B9E694] SET RECOVERY SIMPLE")
    cursor.execute("CHECKPOINT")
    # Reuse only the positive inserts from the installed-spec smoke fixture. Age this row 21 days.
    lines = (ROOT / "sql/tests/05_snapshot_work_test.sql").read_text().splitlines()
    seed = "\n".join(lines[:11] + lines[17:19] + lines[30:32])
    seed = seed.replace("ContentSha,PayloadGzip)", "ContentSha,PayloadGzip,CreatedAtUtc)")
    seed = seed.replace("0x1F8B);", "0x1F8B,DATEADD(day,-21,SYSUTCDATETIME()));")
    cursor.execute(seed)
    cursor.execute("""CREATE USER bench_src WITHOUT LOGIN;
        ALTER ROLE focus_source_worker ADD MEMBER bench_src;
        CREATE USER bench_keep WITHOUT LOGIN;
        ALTER ROLE focus_retention ADD MEMBER bench_keep;""")


def retention(cursor):
    # Reproduce behavior before filling the projection with timing samples.
    receipts = []
    for user, apply in (("bench_keep", 0), ("bench_keep", 1), ("dbo", 0), ("dbo", 1)):
        key = f"review-{user}-{apply}"
        with connect() as conn:
            c = conn.cursor()
            if user != "dbo":
                c.execute("EXECUTE AS USER='bench_keep'")
            try:
                c.execute("""DECLARE @n bigint; EXEC focus.usp_PurgeSnapshotProjections
                          %s, %s, 14, %s, 'synthetic', @n OUTPUT""", (key, POLICY, apply))
            except pymssql.Error as exc:
                if exc.args[0] != 547 or "FK_SnapshotJob_Aircraft" not in str(exc):
                    raise
                result = {"error": 547, "constraint": "FK_SnapshotJob_Aircraft"}
            else:
                cursor.execute("""SELECT RowsEligible,RowsDeleted,ReceiptPayload
                               FROM focus.RetentionRun WHERE RetentionRunId=%s""", (key,))
                eligible, deleted, data = cursor.fetchone()
                result = dict(eligible=eligible, deleted=deleted, **json.loads(data))
            receipts.append(dict(user=user, apply=apply, **result))
    return receipts


def row(i):
    # Projection only. Synthetic IDs model transport width and key distribution, not real jobs or plans.
    def digest(v):
        return sha256(str(v).encode()).hexdigest()

    pred = digest(i // 4)
    succ = digest(i // 4 + 1 + i % 4)
    return (SNAP, "EDG-" + digest(i), "PHS-" + pred, "PHS-" + succ, "JOB-" + pred,
            "JOB-" + succ, 1301, "FS", i % 17, True, "SOURCE_PNET", "FS", "Y", None,
            None, f'["DS-{digest("pn")}#{i}"]')


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def fingerprint(rows):
    h = sha256()
    count = 0
    for values in rows:
        h.update(encode(values).encode() + b"\n")
        count += 1
    return count, h.hexdigest()


def cleanup(cursor):
    # Never commit in parts during measurement. Only the untimed teardown is chunked.
    cursor.execute("CHECKPOINT")
    while scalar(cursor, f"SELECT COUNT_BIG(*) FROM {TABLE} WHERE SnapshotId='{SNAP}'"):
        cursor.execute(f"DELETE TOP (100000) FROM {TABLE} WHERE SnapshotId='{SNAP}'")
        cursor.execute("CHECKPOINT")


def trial(cursor, data, expected, batch, sorted_input):
    # Each committed test starts with zero edges. Only this disposable fixture is removed.
    if scalar(cursor, f"SELECT COUNT(*) FROM {TABLE}"):
        raise RuntimeError("Unexpected existing edges")
    cursor.execute("EXECUTE AS USER='bench_src'; SET NOCOUNT ON; SET XACT_ABORT ON")
    t = perf_counter()
    inputs = sorted(data, key=lambda x: x[1]) if sorted_input else data
    t1 = perf_counter()
    encoded = 0.0
    payload_bytes = 0
    cursor.execute("BEGIN TRANSACTION")
    for i in range(0, len(inputs), batch):
        begin = perf_counter()
        payload = encode(inputs[i:i+batch])
        payload_bytes += len(payload.encode())
        encoded += perf_counter() - begin
        cursor.execute(WRITE, (payload,))
    t2 = perf_counter()
    cursor.execute("COMMIT TRANSACTION")
    t3 = perf_counter()
    n = scalar(cursor, f"SELECT COUNT_BIG(*) FROM {TABLE} WHERE SnapshotId='{SNAP}'")
    cursor.execute(f"SELECT {COLUMNS} FROM {TABLE} WHERE SnapshotId=%s ORDER BY EdgeId", (SNAP,))
    actual = fingerprint(cursor)
    t4 = perf_counter()
    if n != len(inputs) or expected != actual:
        raise AssertionError((n, expected, actual))
    cursor.execute("REVERT")
    cleanup(cursor)
    return dict(rows=n, batch=batch, ordered=sorted_input, json_bytes=payload_bytes,
                sort_s=t1-t, encode_s=encoded, submit_s=t2-t1-encoded, commit_s=t3-t2,
                read_and_verify_s=t4-t3, total_s=t4-t, sha256=actual[1])


def main():
    with connect() as conn:
        c = conn.cursor()
        setup(c)
        meta = dict(synthetic=True, recovery="SIMPLE", base="3b9e694", python=platform.python_version(),
                    client=pymssql.__version__, sql=scalar(c, "SELECT CAST(SERVERPROPERTY('ProductVersion') AS varchar)"),
                    cpu=next(x.split(":")[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                             if x.startswith("model name")), kernel=platform.release(),
                    probe=sha256(Path(__file__).read_bytes()).hexdigest(), sql_memory_limit_mb=4096,
                    image="mcr.microsoft.com/mssql/server@sha256:aa8b3d8c1fcfbc2613c30c9f47df4cdb83cca7d1af3793809be23d9268dc8aff",
                    cpu_max=Path("/sys/fs/cgroup/cpu.max").read_text().strip(),
                    memory_max=Path("/sys/fs/cgroup/memory.max").read_text().strip())
        print(json.dumps(meta), flush=True)
        print(json.dumps(dict(retention=retention(c))), flush=True)
        for size in (100_000, 1_258_325):
            data = [row(i) for i in range(size)]
            expected = fingerprint(sorted(data, key=lambda x: x[1]))
            if size == 100_000:
                orders = [[(n, order) for n in (1000, 5000, 10000) for order in (False, True)]]
                orders += [list(reversed(orders[0])), orders[0][3:] + orders[0][:3]]
            else:
                orders = [[(5000, True)]]
            for iteration, order in enumerate(orders, 1):
                for batch, sorted_input in order:
                    result = trial(c, data, expected, batch, sorted_input)
                    print(json.dumps(dict(iteration=iteration, **result)), flush=True)
            del data


if __name__ == "__main__":
    main()
