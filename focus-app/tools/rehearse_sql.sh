#!/usr/bin/env bash
# A new container is mandatory. No database URL, host, credentials or volume are accepted.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/.."
if [[ $# -gt 1 || ! ${1-1} =~ ^([1-9]|[1-4][0-9]|50)$ ]]; then
    echo "Usage: bash tools/rehearse_sql.sh [aircraft from 1 to 50]" >&2
    exit 2
fi
aircraft=${1-1}
# Test resource profiles only. Keep the small CI check suitable for a modest runner.
case "${REHEARSAL_SQL_MB:-4096}" in
    4096|10240) sql_memory="${REHEARSAL_SQL_MB:-4096}" ;;
    *) echo "Choose 4096 or 10240 MiB for the disposable instance." >&2; exit 2 ;;
esac
echo "Disposable SQL memory limit $sql_memory MiB" >&2
unset DOCKER_HOST DOCKER_CONTEXT DOCKER_TLS DOCKER_TLS_VERIFY DOCKER_CERT_PATH
unset FOCUS_VERIFY_SERVER FOCUS_VERIFY_USER FOCUS_VERIFY_BACKUP_FILE VERBOSE
export FOCUS_VERIFY_DB=FOCUS_VERIFY FOCUS_VERIFY_PORT=16393
password=$(openssl rand -hex 24)
password="Ci9_$password"
if [[ ${GITHUB_ACTIONS:-} == true ]]; then
    echo "::add-mask::$password" >&2
fi
export FOCUS_VERIFY_PASSWORD="$password"
container=$(MSSQL_SA_PASSWORD="$password" docker --host=unix:///var/run/docker.sock run --rm --detach \
    -e ACCEPT_EULA=Y -e MSSQL_PID=Developer -e MSSQL_SA_PASSWORD -e MSSQL_MEMORY_LIMIT_MB="$sql_memory" \
    -p "127.0.0.1:$FOCUS_VERIFY_PORT:1433" mcr.microsoft.com/mssql/server:2022-latest)
trap 'docker --host=unix:///var/run/docker.sock stop "$container" >/dev/null' EXIT
export SQLCMD="docker --host=unix:///var/run/docker.sock exec -i $container /opt/mssql-tools18/bin/sqlcmd"
for attempt in {1..60}; do
    if $SQLCMD -S localhost -U sa -P "$password" -C -b -l 2 -Q "SELECT 1" >/dev/null 2>&1; then
        break
    fi
    if [[ $attempt == 60 ]]; then
        echo "Disposable SQL Server did not become ready." >&2
        exit 1
    fi
    sleep 3
done

# Only the final receipt is on stdout for easy redirection to a JSON file.
# The schema harness uses sqlcmd inside the throwaway container. Python uses pymssql.
bash tools/verify_sql_server.sh >&2
python -m evidence.04.check_bulk >&2
python -m evidence.04.shift_replay >&2
for trial in pair fleet disruption; do
    python -m evidence.04.assignment_trial --sql --case "$trial" >&2
done
python -m evidence.04.rehearse --sql --aircraft "$aircraft"
