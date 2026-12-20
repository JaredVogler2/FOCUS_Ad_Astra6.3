#!/usr/bin/env bash
# Retain the unmodified SQL workflow, with a separate private result for each pytest invocation.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../../.."
out=${1:?Specify a new private output directory outside the checkout}
test -z "$(git status --porcelain)"
mkdir "$out"
out=$(realpath "$out")
case "$out/" in "$(git rev-parse --show-toplevel)/"*) exit 2 ;; esac
export PYTHONHASHSEED=42 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD"
export REHEARSAL_SQL_MB=4096
export PYTEST_ADDOPTS="-p evidence.30.sql_recheck.collect -p no:cacheprovider -o junit_family=legacy"
python -c 'import json; from focus.simulation.benchmark_receipts import provenance; print(json.dumps(provenance(), sort_keys=True))' > "$out/source.json"
python tools/schema_tool.py generate --check --strict > "$out/schema.log" 2>&1
run_sql_checks() {
    local phase=$1 script=$2 code=0
    shift 2
    export SYNTHETIC_TEST_RESULTS="$out/$phase"
    mkdir "$SYNTHETIC_TEST_RESULTS"
    echo "$phase started"
    bash "$script" "$@" > "$out/$phase.stdout" 2> "$out/$phase.stderr" || code=$?
    echo "$phase exited $code"
    echo "$code" > "$out/$phase.exit"
    if ((code)); then failed=1; fi
}
failed=0
run_sql_checks rehearsal tools/rehearse_sql.sh 1
if [[ $(cat "$out/rehearsal.exit") == 0 ]]; then
    python -m evidence.04.rehearse --aircraft 1 > "$out/offline.json"
    python -m evidence.04.compare_rehearsals "$out/offline.json" "$out/rehearsal.stdout" > "$out/comparison.log" || failed=1
fi
run_sql_checks league evidence/25/verify_sql.sh
run_sql_checks reads evidence/28/verify_sql.sh
run_sql_checks analytics evidence/29/verify_sql.sh
test -z "$(git status --porcelain)"
exit "$failed"
