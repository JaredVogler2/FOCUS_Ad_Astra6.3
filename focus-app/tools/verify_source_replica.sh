#!/usr/bin/env bash
# The caller has already installed the replica and run the stage 04 tests.
set -euo pipefail
set +x
[[ "${FOCUS_VERIFY_PORT:-}" == 16393 && "${FOCUS_VERIFY_DB:-}" == FOCUS_VERIFY ]]
export FOCUS_ENV=ci FOCUS_MODE=fixture FOCUS_ROLE=source FOCUS_SQL_DRIVER=pymssql
export FOCUS_SQL_HOST=127.0.0.1 FOCUS_SQL_PORT=16393 FOCUS_SQL_DATABASE=FOCUS_VERIFY
export FOCUS_SQL_USER=sa FOCUS_SQL_PASSWORD="${FOCUS_VERIFY_PASSWORD:?}"
export FOCUS_SQL_TRUST_SERVER_CERTIFICATE=true FOCUS_CONTRACT_SQL=1
python -m tools.load_source_replica --scenario manufacturing_demo
python -m pytest -q -m sqlserver --tb=short tests/integration/test_read_model_binding.py tests/integration/test_web_replica_sql.py tests/integration/test_performance_obligations.py tests/sql/test_automatic_relief_v2.py
python -m pytest -q -m sqlserver --tb=short tests/integration/test_discovery_sql.py tests/integration/test_source_readers.py tests/integration/test_source_run_sql.py tests/integration/test_snapshot_sql_chunks.py tests/integration/test_snapshot_projection_sql.py tests/integration/test_rate_table_sql.py tests/integration/test_team_inference_sql.py tests/integration/test_workforce_projection_sql.py tests/integration/test_eligibility_projection_sql.py tests/integration/test_eligibility_views_sql.py tests/integration/test_duration_sql_parity.py tests/integration/test_work_projections.py tests/integration/test_graph_diagnostics.py tests/integration/test_economics_admission.py tests/integration/test_schedule_sql.py tests/integration/test_validator_sql.py tests/integration/test_publication_sql.py tests/integration/test_publication_projections_store.py tests/integration/test_pipeline_source.py tests/integration/test_pipeline_status.py tests/integration/test_pipeline_sql.py
python -m pytest -q --tb=short \
    tests/integration/test_pipeline_status.py::test_newer_steps_mark_report_stale_until_next_save \
    tests/integration/test_pipeline_status.py::test_sr01_stored_flags_agree \
    tests/integration/test_workers.py::test_scoped_worker_selection_and_null_cancellation \
    tests/integration/test_pipeline_evaluate.py::test_collection_survives_head_advance_and_never_creates_a_grade
python -m focus.cli source-discover --read-only --mode fixture
python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
# Preserve the existing unseeded-feed checks before testing the installed producers.
python -m tools.load_observation_replica
python -m pytest -q -m sqlserver --tb=short \
    tests/integration/test_observation_replica.py \
    tests/integration/test_evaluation_sql.py \
    tests/integration/test_gridiron_retention_sql.py \
    tests/integration/test_recognition_sql.py \
    tests/integration/test_addition_proposals.py
# Emit the S21SQL receipt counts and parity result only for this comparison.
python -m pytest -q -s -m sqlserver --tb=short tests/integration/test_observations_sql.py
