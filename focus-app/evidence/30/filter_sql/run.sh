#!/usr/bin/env bash
# Seed only the local disposable SQL Server, then run the browser and API comparisons.
set -euo pipefail
set +x
umask 077
out=${1:?provide a new output directory}
mkdir "$out"
unset FOCUS_ROLE
export FOCUS_CONTRACT_SQL=1 PYTHONDONTWRITEBYTECODE=1 REHEARSAL_SQL_MB=4096 PYTHONHASHSEED=42
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1 || { tail -14 "$out/verify.log"; exit 1; }
python -B -m pytest -q -p no:cacheprovider --tb=short tests/sql/test_performance_pages.py tests/sql/test_repeat_pages.py
python -B -m evidence.30.filter_sql.trial "$out" | tee "$out/measure.log"
