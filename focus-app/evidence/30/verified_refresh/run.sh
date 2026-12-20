#!/usr/bin/env bash
# Synthetic only. The built-in guards check loopback, the test replica and source role.
set -euo pipefail
set +x
umask 077
out=${1:?new output directory}
module=evidence.30.verified_refresh.study
if [[ ${2:-random} == fixed ]]; then
    module=evidence.30.verified_refresh.fixed
elif [[ ${2:-random} != random ]]; then
    exit 2
fi
mkdir "$out"
export FOCUS_CONTRACT_SQL=1 PYTHONHASHSEED=42
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
bash tools/verify_source_replica.sh >"$out/replica.log" 2>&1
i=0
for arm in full changes stream both both stream changes full; do
    i=$((i+1))
    $SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
        RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" > "$out/$i-restore.log"
    python -B -m "$module" "$arm" >"$out/$i-$arm.json" 2>"$out/$i.log"
done
