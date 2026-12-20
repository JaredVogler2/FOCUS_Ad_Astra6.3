#!/usr/bin/env bash
# Single cold sample on a new fixture-only SQL installation with dedicated logins.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../../.."
out=${1:?New private directory outside the checkout required}
test -z "$(git status --porcelain)"
out=$(realpath -m "$out")
case "$out/" in "$(git rev-parse --show-toplevel)/"*) exit 2 ;; esac
mkdir "$out"
export PYTHONHASHSEED=42 FOCUS_CONTRACT_SQL=1 REHEARSAL_SQL_MB=4096
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
$SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
  RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;
  SELECT SERVERPROPERTY('ProductMajorVersion'), recovery_model_desc FROM sys.databases WHERE name = 'FOCUS_VERIFY';" >"$out/restore.log"
python -B -m evidence.30.released_fleet.extended "$out/cold" >"$out/observe.log" 2>&1
test -z "$(git status --porcelain)"
