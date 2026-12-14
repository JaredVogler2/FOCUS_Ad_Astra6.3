#!/usr/bin/env bash
# Repository-owned synthetic SQL Server only. No production connection parameters.
set -euo pipefail
set +x
umask 077
out=${1:?new output directory}
mkdir "$out"
export FOCUS_CONTRACT_SQL=1 PYTHONDONTWRITEBYTECODE=1
unset FOCUS_ROLE
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1 || { tail -14 "$out/verify.log"; exit 1; }
python -B -m pytest -q -p no:cacheprovider --tb=short tests/sql/test_performance_pages.py
python -B -m evidence.30.dashboard_jobs.compare "$out/receipt.json" | tee "$out/summary"
