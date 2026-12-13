#!/usr/bin/env bash
# Disposable local SQL Server only. Run from focus-app with the application environment active.
set -euo pipefail
cd "$(dirname "$0")/../../.."
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >&2
python -m evidence.04.check_bulk >&2
FOCUS_CONTRACT_SQL=1 python -m pytest -q --tb=short tests/sql/test_gridiron_role_boundary.py tests/sql/test_gridiron_store.py tests/integration/test_gridiron_retention_sql.py >&2
python -m evidence.04.rehearse --sql --aircraft 1 --compact --profile
bash tools/replay_migration.sh >&2
