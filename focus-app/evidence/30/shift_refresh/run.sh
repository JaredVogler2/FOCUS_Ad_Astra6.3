#!/usr/bin/env bash
# Only a fresh Docker-owned SQL Server. Private receipts must stay outside the checkout.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../../.."
test -z "$(git status --porcelain)"
out=${1:?new private folder}
case "${2-}" in 389|135000) jobs=$2 ;; *) exit 2 ;; esac
mkdir "$out"
out=$(realpath "$out")
case "$out/" in "$(git rev-parse --show-toplevel)/"*) exit 2 ;; esac
export FOCUS_CONTRACT_SQL=1 REHEARSAL_SQL_MB=4096 PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=42
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
$SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
    RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" > "$out/restore.log"
python -B -m evidence.30.shift_refresh.run "$out/cycles" "$jobs" 2>"$out/log"
