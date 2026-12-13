#!/usr/bin/env bash
# Real worker and read-only database roles, fresh isolated synthetic database.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../.."
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh
export FOCUS_CONTRACT_SQL=1
python -m pytest -q -s --tb=short -m sqlserver tests/integration/test_gridiron_reads.py
