#!/usr/bin/env bash
# Run only with the isolated synthetic inputs from this repository.
set -euo pipefail
cd "$(dirname "$0")/../.."
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >&2
bash tools/replay_migration.sh >&2
export FOCUS_ENV=ci FOCUS_MODE=fixture FOCUS_ROLE=source FOCUS_SQL_DRIVER=pymssql
export FOCUS_SQL_HOST=127.0.0.1 FOCUS_SQL_PORT=16393 FOCUS_SQL_DATABASE=FOCUS_VERIFY
export FOCUS_SQL_USER=sa FOCUS_SQL_PASSWORD="${FOCUS_VERIFY_PASSWORD:?}"
export FOCUS_SQL_TRUST_SERVER_CERTIFICATE=true FOCUS_CONTRACT_SQL=1
python tools/load_source_replica.py --scenario manufacturing_demo
python -m focus.cli source-discover --read-only --mode fixture
python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
python -m tools.load_observation_replica
python -m pytest -q -s --tb=short \
  tests/integration/test_evaluation_sql.py \
  tests/integration/test_observation_replica.py \
  tests/integration/test_addition_proposals.py \
  tests/integration/test_observations_sql.py \
  tests/integration/test_pipeline_evaluate.py \
  tests/integration/test_pipeline_status.py::test_newer_steps_mark_report_stale_until_next_save
