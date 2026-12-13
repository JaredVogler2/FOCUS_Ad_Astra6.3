#!/usr/bin/env bash
# Run from the focus-app root. One fresh SQL Server, two fresh scheduling scopes.
set -euo pipefail
set +x
umask 077
out=${1:?Expected a new output directory}
mkdir "$out"
source tools/disposable_sql.sh
bash tools/verify_sql_server.sh >&2
export FOCUS_CONTRACT_SQL=1
python -m evidence.26.fleet.trial "$out/cold"
python -m evidence.26.fleet.trial "$out/repeat" --recover
python -m evidence.26.fleet.compare "$out"
