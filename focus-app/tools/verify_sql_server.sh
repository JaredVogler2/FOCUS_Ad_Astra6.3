#!/usr/bin/env bash
# Apply every generated DDL file and every programmability script to a FRESH database on a disposable
# SQL Server 2022 instance, then run the smoke tests in sql/tests/ (each against a fresh restore of the installed
# database). Fails on the first error.
#
# Requirements: a reachable SQL Server 2022 (e.g. `docker run -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD=... -p 14333:1433
# mcr.microsoft.com/mssql/server:2022-latest`) and sqlcmd (mssql-tools18). Defaults match that container.
#
#   SQLCMD="docker exec -i focus-mssql /opt/mssql-tools18/bin/sqlcmd" tools/verify_sql_server.sh
#
# Never point this at a shared or production server: it DROPS and recreates the target database.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SQLCMD="${SQLCMD:-sqlcmd}"
SERVER="${FOCUS_VERIFY_SERVER:-localhost}"
USER_NAME="${FOCUS_VERIFY_USER:-sa}"
PASSWORD="${FOCUS_VERIFY_PASSWORD:?set FOCUS_VERIFY_PASSWORD (disposable instance only)}"
DB="${FOCUS_VERIFY_DB:-FOCUS_VERIFY}"

run() {  # reads SQL on stdin; prints sqlcmd output only when it fails (sqlcmd reports errors on stdout)
  local out
  if ! out="$($SQLCMD -S "$SERVER" -U "$USER_NAME" -P "$PASSWORD" -C -b -I -d "$DB" "$@" 2>&1)"; then
    printf '%s\n' "$out" >&2
    return 1
  fi
  if [ "${VERBOSE:-0}" = "1" ]; then printf '%s\n' "$out"; fi
}
run_show() {  # like run, but always prints output (tests, inventory)
  $SQLCMD -S "$SERVER" -U "$USER_NAME" -P "$PASSWORD" -C -b -I -d "$DB" "$@"
}

echo "== recreate database $DB"
$SQLCMD -S "$SERVER" -U "$USER_NAME" -P "$PASSWORD" -C -b -I -d master -Q "
IF DB_ID(N'$DB') IS NOT NULL BEGIN ALTER DATABASE [$DB] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [$DB]; END;
CREATE DATABASE [$DB]; ALTER DATABASE [$DB] SET COMPATIBILITY_LEVEL = 160;
ALTER DATABASE [$DB] SET ALLOW_SNAPSHOT_ISOLATION ON;
ALTER DATABASE [$DB] SET READ_COMMITTED_SNAPSHOT ON;
ALTER DATABASE [$DB] SET QUERY_STORE = ON;"

shopt -s nullglob
for f in "$ROOT"/sql/ddl/[0-9][0-9]_*.sql; do  # 01..14 then 99 (deferred FKs) by glob order
  echo "== ddl $(basename "$f")"
  run < "$f"
done
for f in "$ROOT"/sql/programmability/[0-9][0-9]_*.sql; do
  echo "== programmability $(basename "$f")"
  run < "$f"
done
# Reference data generated from repository files (e.g. the owner's airline rate table, tools/economics_seed.py): loaded
# through the same procedures production uses, so every verification stores and re-hashes the real file.
for f in "$ROOT"/sql/seed/[0-9][0-9]_*.sql; do
  echo "== seed $(basename "$f")"
  run_show < "$f"
done
# Every test file runs against a fresh copy of the installed database, so no test depends on another's rows.
# The backup is written by the SQL Server process (path on the server), COPY_ONLY so it never disturbs a backup chain.
BACKUP_FILE="${FOCUS_VERIFY_BACKUP_FILE:-/var/opt/mssql/data/${DB}_installed.bak}"
master() { $SQLCMD -S "$SERVER" -U "$USER_NAME" -P "$PASSWORD" -C -b -I -d master -Q "$1" > /dev/null; }
echo "== back up the installed database (test isolation)"
master "BACKUP DATABASE [$DB] TO DISK = N'$BACKUP_FILE' WITH INIT, COPY_ONLY, FORMAT;"
# A test that builds on another declares it in a header line `-- requires: 01_x_test.sql 02_y_test.sql` (listed in
# order, transitive requirements included); those files are replayed quietly on the fresh copy first. An undeclared
# dependency fails, which is the point.
for f in "$ROOT"/sql/tests/[0-9][0-9]_*.sql; do
  master "ALTER DATABASE [$DB] SET SINGLE_USER WITH ROLLBACK IMMEDIATE;
RESTORE DATABASE [$DB] FROM DISK = N'$BACKUP_FILE' WITH REPLACE;
ALTER DATABASE [$DB] SET MULTI_USER;"
  for req in $(sed -n 's/^-- requires:[[:space:]]*//p' "$f"); do
    echo "   (replaying prerequisite $req)"
    run < "$ROOT/sql/tests/$req"
  done
  echo "== test $(basename "$f")"
  run_show < "$f"
done
echo "== object inventory"
run_show -h -1 -W -Q "SET NOCOUNT ON;
SELECT CONCAT(s.name, ': ', SUM(CASE WHEN o.type = 'U' THEN 1 ELSE 0 END), ' tables, ',
              SUM(CASE WHEN o.type = 'V' THEN 1 ELSE 0 END), ' views, ',
              SUM(CASE WHEN o.type = 'P' THEN 1 ELSE 0 END), ' procedures, ',
              SUM(CASE WHEN o.type = 'TR' THEN 1 ELSE 0 END), ' triggers')
FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
WHERE s.name IN ('WEB_APP','IE787','focus_stage','focus','gridiron') GROUP BY s.name ORDER BY s.name;"
echo "OK"
