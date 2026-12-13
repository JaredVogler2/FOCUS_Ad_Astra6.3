#!/usr/bin/env bash
# Only invoked by the throwaway-container harness. No DB reset or remote server option.
set -euo pipefail
set +x
[[ "${FOCUS_VERIFY_PORT:-}" == 16393 && "${FOCUS_VERIFY_DB:-}" == FOCUS_VERIFY ]]
[[ "${SQLCMD:-}" == "docker --host=unix:///var/run/docker.sock exec -i "*"/opt/mssql-tools18/bin/sqlcmd" ]]
export FOCUS_SQL_HOST=127.0.0.1 FOCUS_SQL_PORT=16393 FOCUS_SQL_DATABASE=FOCUS_MIGRATION_TEST
export FOCUS_SQL_USER=sa FOCUS_ROLE=installer FOCUS_MODE=fixture FOCUS_SQL_DRIVER=pymssql
export FOCUS_SQL_PASSWORD="${FOCUS_VERIFY_PASSWORD:?}" FOCUS_SQL_TRUST_SERVER_CERTIFICATE=true
run_replay_sql() {
    $SQLCMD -S localhost -U sa -P "$FOCUS_SQL_PASSWORD" -C -I -b -d "$1"
}
run_replay_sql master <<'SQL'
CREATE DATABASE [FOCUS_MIGRATION_TEST];
GO
ALTER DATABASE [FOCUS_MIGRATION_TEST] SET ALLOW_SNAPSHOT_ISOLATION ON;
ALTER DATABASE [FOCUS_MIGRATION_TEST] SET READ_COMMITTED_SNAPSHOT ON;
ALTER DATABASE [FOCUS_MIGRATION_TEST] SET QUERY_STORE = ON;
GO
SQL
run_replay_sql FOCUS_MIGRATION_TEST < sql/ddl/01_source_web_app.sql
python -m evidence.04.migration_replay
