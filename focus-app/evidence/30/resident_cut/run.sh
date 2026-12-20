#!/usr/bin/env bash
# Isolated controls, prior app session and bounded source experiment on the same restored cut.
set -euo pipefail
set +x
umask 077
out=${1:?new directory}
mkdir "$out"
export FOCUS_CONTRACT_SQL=1 PYTHONHASHSEED=42 REHEARSAL_SQL_MB=4096
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
i=0
for arm in isolated resident templates templates resident isolated; do
    i=$((i+1))
    $SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
        RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" >"$out/$i-restore.log"
    python -B -m evidence.30.resident_cut.runner "$arm" "$out/$i-$arm" >"$out/$i.log" 2>&1
done
