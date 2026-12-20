#!/usr/bin/env bash
# Synthetic proof of A98/A161 and accepted delivery turnover on the installed SQL roles.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../../.."
test -z "$(git status --porcelain)"
out=${1:?new private evidence directory}
mkdir "$out"
out=$(realpath "$out")
case "$out/" in "$(git rev-parse --show-toplevel)/"*) exit 2 ;; esac
export PYTHONDONTWRITEBYTECODE=1 PYTHONHASHSEED=42 REHEARSAL_SQL_MB=4096
python -c 'import json; from focus.simulation.benchmark_receipts import provenance; print(json.dumps(provenance(),sort_keys=True))' > "$out/checkout.json"
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/setup.log" 2>&1
export FOCUS_CONTRACT_SQL=1
python -m pytest -q -s --tb=short -o junit_family=legacy --junitxml="$out/history.xml" \
    tests/sql/test_app_reader_denials.py tests/bench/test_benchmark_delivery.py \
    'tests/integration/test_delivery_commitments.py::test_sql_procedure_replay_is_noop[sql]' >"$out/history.log" 2>&1
export FOCUS_ENV=ci FOCUS_MODE=fixture FOCUS_ROLE=source FOCUS_SQL_DRIVER=pymssql
export FOCUS_SQL_HOST=127.0.0.1 FOCUS_SQL_PORT=16393 FOCUS_SQL_DATABASE=FOCUS_VERIFY
export FOCUS_SQL_USER=sa FOCUS_SQL_PASSWORD="${FOCUS_VERIFY_PASSWORD:?}"
export FOCUS_SQL_TRUST_SERVER_CERTIFICATE=true
python tools/load_source_replica.py --scenario manufacturing_demo >"$out/source.log" 2>&1
python -m pytest -q -s --tb=short -o junit_family=legacy --junitxml="$out/web.xml" \
    tests/integration/test_analytics_sql.py >"$out/web.log" 2>&1
test -z "$(git status --porcelain)"
