#!/usr/bin/env bash
# The sourced helper owns the loopback-only container and stops it on EXIT.
set -euo pipefail
set +x
umask 077
out=${1:?provide a new output directory}
mkdir "$out"
unset FOCUS_ROLE
export FOCUS_CONTRACT_SQL=1 PYTHONDONTWRITEBYTECODE=1 REHEARSAL_SQL_MB=4096
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >"$out/verify.log" 2>&1 || { tail -14 "$out/verify.log"; exit 1; }
python -B -m evidence.30.browser_sql.trial "$out/receipt.json" "${2:-10}" | tee "$out/log"
