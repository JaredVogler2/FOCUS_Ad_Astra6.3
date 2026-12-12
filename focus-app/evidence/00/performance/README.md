# Stage 00 performance evidence · 2026-12-12

Synthetic review experiments on the installed SQL Server 2022 schema at repository base `3b9e694`. These scripts are outside the application. No live data, scheduling engine, product adapter, company loader, approved grade or end-to-end performance claim. See [findings and priorities](../../../docs/execution/END_TO_END_PERFORMANCE.md) and [shift comparisons](../../../docs/execution/PERFORMANCE_GRADING.md).

## Review the saved results without a database

From the repository root with Python 3.12 and assertions enabled, run

```bash
python3 -I focus-app/evidence/00/performance/check_windows.py
python3 -I focus-app/evidence/00/performance/check_grading.py
python3 -I focus-app/evidence/00/performance/summarize.py
```

The first two checks enumerate tiny qualification cases and reproduce grading examples. The third checks the structure and timing sums of the JSON lines, common digests, probe file hashes, retention receipts two-session inference and collection outcomes. It summarizes saved measurements without re-running the database. [SQL test extract](sql-checks.log) contains the test names, selected success markers and final inventory from `tools/verify_sql_server.sh`. [Test 09](../../../../sql/tests/09_observations_scoring_test.sql) includes duplicate event delivery, claim and amendment guards, review, receipt coverage, evaluation immutability, job totals and no extra revision on replay.

## Repeat on a disposable test machine

**The repository verifier drops and recreates its target database.** Use only a fresh local SQL Server container on loopback port 16393. The probes also seed test users and records, adjust the disposable database's recovery and snapshot settings, and clear the synthetic edge rows after each trial. Do not run against shared data. Use a dedicated test host with free space for the image, data, log, temporary work and growth. This run had a 32 GB filesystem. The first unbounded attempt exhausted it. Keep checkpoints and monitor space.

Use Docker, OpenSSL, Python 3.12, unixODBC and Microsoft ODBC Driver 18 installed on the host. The saved run used driver 18.07.0002 from the SQL image via `REVIEW_DRIVER`, which can be a full driver library path. An installed driver named `ODBC Driver 18 for SQL Server` is the default. Use a fresh shell and run these commands from the repository root, accepting the SQL Server licensing terms only if authorized.

```bash
set -eu
umask 077
work="$(mktemp -d)"
python3 -m venv "$work/env"
. "$work/env/bin/activate"
python3 -m pip install pymssql==2.3.13 pyodbc==5.3.0
export PYTHONDONTWRITEBYTECODE=1
export MSSQL_SA_PASSWORD="$(openssl rand -hex 18)Zz4!"
export FOCUS_VERIFY_PASSWORD="$MSSQL_SA_PASSWORD"
export FOCUS_VERIFY_DB=FOCUS_REVIEW_3B9E694
export FOCUS_VERIFY_SERVER=localhost FOCUS_VERIFY_USER=sa
export FOCUS_VERIFY_BACKUP_FILE=/var/opt/mssql/data/FOCUS_REVIEW_3B9E694_installed.bak
image=mcr.microsoft.com/mssql/server@sha256:aa8b3d8c1fcfbc2613c30c9f47df4cdb83cca7d1af3793809be23d9268dc8aff
cid="$(docker run --rm -d --name focus-review-sql-3b9e694 -p 127.0.0.1:16393:1433 \
  -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e MSSQL_MEMORY_LIMIT_MB=4096 \
  -e MSSQL_SA_PASSWORD "$image")"
trap 'docker stop "$cid" >/dev/null' EXIT
export SQLCMD="docker exec -i $cid /opt/mssql-tools18/bin/sqlcmd"
for attempt in {1..60}; do
  if $SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -Q 'SELECT 1' >/dev/null 2>&1; then break; fi
  sleep 2
done
bash tools/verify_sql_server.sh > "$work/verification.log"
e=focus-app/evidence/00/performance
python3 "$e/sql_probe.py" > "$work/openjson.jsonl"
python3 "$e/odbc_probe.py" > "$work/odbc.jsonl"
python3 "$e/inference_probe.py" > "$work/inference.jsonl"
python3 "$e/collection_probe.py" > "$work/collection.jsonl"
cp "$e/sql_probe.py" "$e/odbc_probe.py" "$e/summarize.py" "$work/"
python3 -I "$work/summarize.py"
docker stop "$cid"
trap - EXIT
unset MSSQL_SA_PASSWORD FOCUS_VERIFY_PASSWORD
```

The saved timings were collected before the two short evidence tests. After fixing a client conversion error in the inference probe, the verifier recreated the disposable database and `sql_probe.setup` restored the same initial seed for those two tests. The corrected commands above can run consecutively because the timing probes leave the edge table empty and never write landing data. To repeat just the evidence probes after the verifier, replace both timing calls with `PYTHONPATH="$e" python3 -c "from sql_probe import connect, setup; c=connect(); setup(c.cursor()); c.close()"`.

## What the trials include

- [JSON](openjson.jsonl) starts with environment and [retention](../../../docs/execution/spec_conflicts/detail/ST.md#st-01) records. [ODBC](odbc.jsonl) starts with its client metadata. The host cgroup allowed four CPUs and 16 GiB, shared with the 4,096 MB Developer container. `EXECUTE AS USER` exercised the mapped database roles for measured operations. The test administrator installed fixtures and performed teardown. No separate role processes or live authentication benchmark.
- Timing uses a monotonic client clock from sort through single commit, count and full ordered readback with SHA-256. It excludes synthetic generation, expected digest, fixture seeding and teardown. Each trial uses the same 16 fields, single snapshot and one line. The JSON byte figure is the size of compact UTF-8 JSON before transport. It is not a network counter. `submit_s` includes client and driver work, loopback and SQL execution. `encode_s` is the separately timed JSON construction only. For ODBC, driver binding is part of submission. The 128-character ODBC binding fits only this short synthetic evidence. Production must handle the declared column width.
- [Installed indexes](../../../../sql/ddl/05_focus_snapshot_work.sql#L172) and constraints stay enabled. Row IDs are deterministic opaque digests. Generation order scatters edge IDs. Ordered input sorts by edge ID. All three 100,000-row passes vary ordering across batches. The 1,258,325-row trial runs once per driver, sorted with batches of 5,000. SQL cache, files and indexes warm over the series. The JSON path ran first. Digest input is a compact JSON array of all column values plus LF per row ordered by edge key. This transport check uses a simpler encoding than the production projection manifest.
- [Inference](inference.jsonl) exercises one test key per case, a two-field capture of the latest visible revision, a 09:30 coverage watermark and a 10:00 UTC cutoff. The producer commits a revision observed at 09:45 between capture and inference. The source worker calls the installed procedure after committing the capture read or while still in the same SNAPSHOT transaction. New keys isolate the two trials. This isolates visibility, without exercising full capture or promotion.
- [Collection](collection.jsonl) exercises two producer deliveries with a lagging watermark and a replacement inspection batch between two empty states. These synthetic cases show what data a client could miss. An actual change journal, overlap policy and poll frequency require producer agreement and benchmark evidence.

## Python-only test on a separate disposable instance

[Recorded result](python-only.jsonl) · [test script](python_job_probe.py) · [workplace design](../../../docs/execution/GITLAB_DATA_PIPELINE.md)

Use a **second fresh, local, disposable container** on port 16393 with the first stopped. Use the same container start and readiness commands above, a new temporary password and a new Python 3.12 virtual environment. Skip the SQL verifier and both timing probes for this test. It creates its own empty database and synthetic login and refuses a preexisting one. The environment for the job child process contains only the restricted test password. For this separate experiment run

```bash
python3 -m pip install --only-binary=:all: pymssql==2.3.13 teradatasql==20.0.0.76
python3 -I focus-app/evidence/00/performance/python_job_probe.py disposable-setup
```

Stop the container after the test to discard its login and database. The parent requires a local admin solely for fixture setup. Never give a pipeline job those rights. The local test uses `encryption="require"`. Server identity verification, service authentication and enterprise certificate trust require separate testing on the approved runner. The SQL job does not import the ODBC adapter. The Teradata driver was imported only. The GitLab example was parsed as YAML and its import command run locally. No GitLab service or upstream was contacted.
