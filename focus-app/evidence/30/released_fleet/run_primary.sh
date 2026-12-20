#!/usr/bin/env bash
# From a clean focus-app checkout with the optional native wheel installed.
set -euo pipefail
set +x
umask 077
out=${1:?new output directory}
mkdir "$out"
export PYTHONHASHSEED=42 FOCUS_CONTRACT_SQL=1 REHEARSAL_SQL_MB=4096
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
$SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
    RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" > "$out/restore.log"
python tools/benchmark.py --suite pipeline --workload released-135000 --sizes 50 \
    --observe-board --engine native --runtime-limit 900 --out "$out"
