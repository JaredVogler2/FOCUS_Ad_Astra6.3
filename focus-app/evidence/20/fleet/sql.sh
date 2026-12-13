#!/usr/bin/env bash
# Run from focus-app with the verification environment activated.
set -euo pipefail
set +x
umask 077
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >&2
FOCUS_CONTRACT_SQL=1 python -m evidence.20.fleet.trial --sql
