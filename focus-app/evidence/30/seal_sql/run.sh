#!/usr/bin/env bash
# Always start a new isolated server for a transaction overlap study.
set -euo pipefail
set +x
umask 077
out=${1:?new output directory}
mkdir "$out"
export FOCUS_CONTRACT_SQL=1
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
$SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
    RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" > "$out/restore.log"
python -B -m evidence.30.seal_sql.compare >"$out/receipt.json" 2>"$out/log" || { tail -14 "$out/log"; exit 1; }
echo "Source seal and recovery verified"
