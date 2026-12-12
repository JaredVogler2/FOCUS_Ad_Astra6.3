"""Paired ODBC test. Use the same local SQL fixture after sql_probe.py finishes."""
from hashlib import sha256
import json
import os
from pathlib import Path
from time import perf_counter

import pyodbc

from sql_probe import COLUMNS, DB, SNAP, TABLE, cleanup, fingerprint, row, scalar


def trial(cursor, data, expected, batch_size, ordered):
    if scalar(cursor, f"SELECT COUNT_BIG(*) FROM {TABLE}"):
        raise RuntimeError("Run only on the empty synthetic projection")
    cursor.execute("EXECUTE AS USER='bench_src'; SET NOCOUNT ON; SET XACT_ABORT ON")
    start = perf_counter()
    inputs = sorted(data, key=lambda x: x[1]) if ordered else data
    begin = perf_counter()
    cursor.execute("BEGIN TRANSACTION")
    cursor.fast_executemany = True
    # Width 128 applies only to the short synthetic JSON column in this test.
    # The database's actual column remains nvarchar(max).
    cursor.setinputsizes([(pyodbc.SQL_VARCHAR, 80, 0)] * 6 + [
        (pyodbc.SQL_INTEGER, 0, 0), (pyodbc.SQL_VARCHAR, 16, 0),
        (pyodbc.SQL_INTEGER, 0, 0), (pyodbc.SQL_BIT, 0, 0),
        (pyodbc.SQL_VARCHAR, 32, 0), (pyodbc.SQL_VARCHAR, 30, 0),
        (pyodbc.SQL_CHAR, 1, 0), (pyodbc.SQL_VARCHAR, 20, 0),
        (pyodbc.SQL_INTEGER, 0, 0), (pyodbc.SQL_WVARCHAR, 128, 0)])
    insert = f"INSERT {TABLE} ({COLUMNS}) VALUES ({','.join(['?'] * 16)})"
    for i in range(0, len(inputs), batch_size):
        cursor.executemany(insert, inputs[i:i+batch_size])
    cursor.setinputsizes([])
    submitted = perf_counter()
    cursor.execute("COMMIT TRANSACTION")
    committed = perf_counter()
    n = scalar(cursor, f"SELECT COUNT_BIG(*) FROM {TABLE} WHERE SnapshotId='{SNAP}'")
    cursor.execute(f"SELECT {COLUMNS} FROM {TABLE} WHERE SnapshotId=? ORDER BY EdgeId", SNAP)
    actual = fingerprint(tuple(r) for r in cursor)
    end = perf_counter()
    if n != len(inputs) or expected != actual:
        raise AssertionError((n, expected, actual))
    cursor.execute("REVERT")
    cleanup(cursor)
    return dict(rows=n, batch=batch_size, ordered=ordered, sort_s=begin-start,
                submit_s=submitted-begin, commit_s=committed-submitted,
                read_and_verify_s=end-committed, total_s=end-start, sha256=actual[1])


def main():
    driver = os.getenv("REVIEW_DRIVER", "ODBC Driver 18 for SQL Server")
    password = os.environ["FOCUS_VERIFY_PASSWORD"].replace("}", "}}")
    with pyodbc.connect(f"DRIVER={{{driver}}};SERVER=127.0.0.1,16393;DATABASE={DB};"
                        f"UID=sa;PWD={{{password}}};Encrypt=yes;TrustServerCertificate=yes;",
                        autocommit=True, timeout=10) as cn:
        c = cn.cursor()
        if scalar(c, "SELECT DB_NAME()") != DB or scalar(c, "SELECT COUNT_BIG(*) FROM focus.Snapshot") != 1:
            raise RuntimeError("Expected the dedicated disposable sql_probe.py fixture")
        print(json.dumps(dict(synthetic=True, recovery="SIMPLE", driver=cn.getinfo(pyodbc.SQL_DRIVER_VER),
                              pyodbc=pyodbc.version, sql=cn.getinfo(pyodbc.SQL_DBMS_VER),
                              probe=sha256(Path(__file__).read_bytes()).hexdigest())), flush=True)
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
