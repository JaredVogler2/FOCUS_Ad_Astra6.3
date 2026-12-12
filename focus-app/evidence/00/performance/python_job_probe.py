"""Stage 00, loopback-only JSON transport test. No FOCUS application or company objects."""
import importlib.util
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pymssql

DB = "FOCUS_REVIEW_PYTHON_ONLY"
LOGIN = "review_batch_writer"


def connect(database, user, password):
    return pymssql.connect(server="127.0.0.1", port="16393", database=database,
                           user=user, password=password, login_timeout=5, timeout=30,
                           charset="UTF-8", encryption="require", autocommit=True)


def bootstrap():
    # Only on a separate disposable, fresh container. The worker never receives the admin password.
    password = secrets.token_hex(24) + "W7!"
    with connect("master", "sa", os.environ["FOCUS_VERIFY_PASSWORD"]) as server:
        c = server.cursor()
        c.execute("SELECT DB_ID(%s), SUSER_ID(%s)", (DB, LOGIN))
        if c.fetchone() != (None, None):
            raise RuntimeError("Use a fresh disposable instance")
        c.execute("CREATE DATABASE [FOCUS_REVIEW_PYTHON_ONLY]")
        c.execute("CREATE LOGIN [review_batch_writer] WITH PASSWORD=%s", (password,))
        c.execute("""USE [FOCUS_REVIEW_PYTHON_ONLY];
          CREATE TABLE dbo.ReviewOnly (
            RowId int PRIMARY KEY, Note nvarchar(120) NOT NULL, Units decimal(12,2) NULL);
          CREATE USER [review_batch_writer] FOR LOGIN [review_batch_writer];
          GRANT SELECT,INSERT ON dbo.ReviewOnly TO [review_batch_writer]""")
    env = dict(REVIEW_JOB_PASSWORD=password)
    subprocess.run([sys.executable, "-I", str(Path(__file__).resolve()), "worker"],
                   check=True, env=env)


def worker():
    import teradatasql  # Import only. There is no upstream connection in this experiment.

    assert importlib.util.find_spec("pyodbc") is None
    assert "FOCUS_VERIFY_PASSWORD" not in os.environ
    rows = [{"id": i, "note": "Vérifié — O'Brien #野 " + str(i),
             "units": "104.25" if i % 2 else None} for i in range(5000)]
    # ASCII JSON with Unicode escapes also exercises quote handling on the DB-API path.
    payload = json.dumps(rows, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    statement = """INSERT dbo.ReviewOnly (RowId,Note,Units)
        SELECT RowId,Note,Units FROM OPENJSON(%s) WITH
        (RowId int '$.id', Note nvarchar(120) '$.note', Units decimal(12,2) '$.units')"""
    with connect(DB, LOGIN, os.environ["REVIEW_JOB_PASSWORD"]) as conn:
        c = conn.cursor()
        c.execute("""SELECT IS_SRVROLEMEMBER('sysadmin'), IS_MEMBER('db_owner'),
                  HAS_PERMS_BY_NAME('dbo.ReviewOnly','OBJECT','UPDATE'),
                  HAS_PERMS_BY_NAME('dbo.ReviewOnly','OBJECT','DELETE'),
                  HAS_PERMS_BY_NAME('dbo.ReviewOnly','OBJECT','INSERT'),
                  HAS_PERMS_BY_NAME('dbo.ReviewOnly','OBJECT','SELECT')""")
        assert c.fetchone() == (0, 0, 0, 0, 1, 1)
        c.execute("SET XACT_ABORT ON; BEGIN TRANSACTION")
        try:
            c.execute(statement, (payload,))
            c.execute("SELECT RowId,Note,Units FROM dbo.ReviewOnly ORDER BY RowId")
            actual = [(i, t, str(v) if v is not None else None) for i, t, v in c]
            assert actual == [(r["id"], r["note"], r["units"]) for r in rows]
        finally:
            c.execute("ROLLBACK TRANSACTION")
        c.execute("SELECT COUNT(*) FROM dbo.ReviewOnly")
        remaining = c.fetchone()[0]
        assert remaining == 0
    print(json.dumps(dict(synthetic=True, python=sys.version.split()[0],
                          pymssql=pymssql.__version__, driver=pymssql.get_dbversion(),
                          teradatasql_import_only=teradatasql.__version__, pyodbc_installed=False,
                          object_permissions_checked=["SELECT", "INSERT"], admin=False,
                          rows_verified=len(actual), after_rollback=remaining)))


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    elif sys.argv[1:] == ["disposable-setup"]:
        bootstrap()
    else:
        raise SystemExit("For a fresh disposable loopback instance only. See README.md.")
