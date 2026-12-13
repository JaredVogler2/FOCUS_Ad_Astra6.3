#!/usr/bin/env bash
# Compare the fresh schema and the upgrade path on a disposable SQL Server.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/.."
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh
bash tools/replay_migration.sh
export FOCUS_CONTRACT_SQL=1
python -m pytest -q --tb=short tests/sql/test_pipeline_grants.py tests/sql/test_app_reader_denials.py
