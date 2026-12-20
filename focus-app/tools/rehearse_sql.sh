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
source tools/disposable_sql.sh

# Only the final receipt is on stdout for easy redirection to a JSON file.
# The schema harness uses sqlcmd inside the throwaway container. Python uses pymssql.
bash tools/verify_sql_server.sh >&2
bash tools/replay_migration.sh >&2
python -m evidence.04.check_bulk >&2
FOCUS_CONTRACT_SQL=1 python -m pytest -q --tb=short tests/integration/test_delivery_commitments.py tests/integration/test_gridiron_setup_sql.py >&2
FOCUS_CONTRACT_SQL=1 python -m pytest -q --tb=short tests/sql >&2
python -m evidence.04.shift_replay >&2
for trial in pair fleet disruption; do
    python -m evidence.04.assignment_trial --sql --case "$trial" >&2
done
bash tools/verify_source_replica.sh >&2
python -m evidence.04.rehearse --sql --aircraft "$aircraft" --compact --profile
