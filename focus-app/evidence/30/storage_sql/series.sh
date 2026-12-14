#!/usr/bin/env bash
# Create our own isolated target. Never use a previously configured database.
set -euo pipefail
set +x
out=${1:?output directory required}
[[ $# == 1 || ( $# == 2 && $2 == --capacity ) ]]
umask 077
test -d "$out"
test ! -e "$out/verify.log"
export FOCUS_CONTRACT_SQL=1
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh > "$out/verify.log" 2>&1
[[ $FOCUS_CONTRACT_SQL == 1 && $FOCUS_VERIFY_DB == FOCUS_VERIFY && $FOCUS_VERIFY_PORT == 16393 ]]
[[ $SQLCMD =~ ^docker\ --host=unix:///var/run/docker.sock\ exec\ -i\ [a-f0-9]{64}\ /opt/mssql-tools18/bin/sqlcmd$ ]]
trial() {
    local n=$1 mode=$2 name=$3
    test ! -e "$out/$name.json"
    # verify_sql_server.sh leaves the last test's records in the database.
    # Use its pre-test baseline. A held connection fails the restore.
    $SQLCMD -S localhost -U sa -P "$FOCUS_VERIFY_PASSWORD" -C -b -I -d master -Q "
    RESTORE DATABASE [FOCUS_VERIFY] FROM DISK = N'/var/opt/mssql/data/FOCUS_VERIFY_installed.bak' WITH REPLACE;" > "$out/$name.restore"
    local args=(compare --size "$n" --compression "$mode")
    if [[ $name == capacity* ]]; then
        args=(capacity "$n")
    fi
    python -B -m "evidence.30.storage_sql.${args[0]}" "${args[@]:1}" \
        > "$out/$name.json" 2> "$out/$name.log" || { tail -15 "$out/$name.log"; return 1; }
    echo "$name verified"
}
if [[ ${2:-} == --capacity ]]; then
    unset FOCUS_ROLE
    trial 1 PAGE capacity_pilot
    trial 50 PAGE capacity
else
    trial 1 PAGE small
    trial 5 NONE plain
    trial 5 PAGE compressed
fi
