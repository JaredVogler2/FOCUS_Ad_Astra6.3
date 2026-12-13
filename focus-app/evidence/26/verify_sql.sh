#!/usr/bin/env bash
# Synthetic loopback database only. The disposable harness always stops the container.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../.."
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh
export FOCUS_CONTRACT_SQL=1
python -m pytest -q -s --tb=short -m sqlserver \
    tests/sql/test_app_reader_denials.py tests/integration/test_read_model_binding.py \
    tests/integration/test_publication_projections_store.py
export FOCUS_ENV=ci FOCUS_MODE=fixture FOCUS_ROLE=source FOCUS_SQL_DRIVER=pymssql
export FOCUS_SQL_HOST=127.0.0.1 FOCUS_SQL_PORT=16393 FOCUS_SQL_DATABASE=FOCUS_VERIFY
export FOCUS_SQL_USER=sa FOCUS_SQL_PASSWORD="${FOCUS_VERIFY_PASSWORD:?}"
export FOCUS_SQL_TRUST_SERVER_CERTIFICATE=true
python tools/load_source_replica.py --scenario manufacturing_demo
python -m pytest -q -s --tb=short -m sqlserver tests/integration/test_web_replica_sql.py
