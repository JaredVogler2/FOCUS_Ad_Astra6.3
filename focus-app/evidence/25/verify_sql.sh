#!/usr/bin/env bash
# Always provision a fresh, loopback-only SQL Server and replay the synthetic history.
set -euo pipefail
set +x
umask 077
cd "$(dirname "$0")/../.."
bash evidence/24/seed.sh -- python -m pytest -q --tb=short -s \
    tests/integration/test_gridiron_weeks_sql.py \
    tests/integration/test_gridiron_games_sql.py \
    tests/integration/test_gridiron_week_sql.py \
    tests/integration/test_gridiron_fixture_results.py::test_sql_erasure_real_principals
# This parity test must own the entire history from the first accepted shift.
bash evidence/24/seed.sh --empty -- python -m pytest -q --tb=short -s \
    tests/integration/test_gridiron_evidence_sql.py
