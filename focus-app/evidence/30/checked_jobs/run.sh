#!/usr/bin/env bash
# Private SQL Server 2022 Developer. No external database, volume or source.
set -euo pipefail
set +x
umask 077
out=${1:?new output directory}
mkdir "$out"
export FOCUS_CONTRACT_SQL=1
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1
python -m pytest -q --tb=short tests/integration/test_snapshot_projection_sql.py
for trial in compare recovery; do
    $SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
        RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" > "$out/restore-$trial.log"
    python -B -m "evidence.30.checked_jobs.$trial" >"$out/$trial.json" 2>"$out/$trial.log" || { tail -14 "$out/$trial.log"; exit 1; }
done
