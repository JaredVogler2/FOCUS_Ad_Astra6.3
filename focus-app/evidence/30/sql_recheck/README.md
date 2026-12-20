# Synthetic SQL Server verification

This Stage 30 check follows the [SQL job](../../../../.github/workflows/focus-app-ci.yml) in a clean checkout. Use the locked verification environment, Docker and a private output directory outside the checkout. The scripts provision fresh disposable SQL Server 2022 instances bound to loopback. No external source or credentials are needed. Keep raw logs and XML private. The [pytest plugin](collect.py) assigns each child suite a separate JUnit file, preserving the job's commands and exit conditions. The launcher records the exit of each phase and continues independent phases after a failure. The offline comparison requires a successful SQL rehearsal.

```sh
cd focus-app
bash evidence/30/sql_recheck/run.sh /path/to/new-private-folder
```

Count each test invocation and inspect every skip, error, failure, unsuccessful phase and missing comparison. A rehearsal covers the fixture and explicit SQL checks alone. It cannot authorize a production installation or replace fresh release verification.

## Clean revision 91c975c

The [four-phase receipt](receipt.json) records **376 passed and two skipped** across 11 suites, zero errors or failures. The rehearsal had 348 passes. League had seven, reads one and analytics 20. The SQL and fixture rehearsal compared all 56,021 projection rows in seven tables. The fixture parameter of the SQL procedure replay skipped while its SQL parameter passed. The corrected attendance test skipped before loading the replica and passed against the loaded replica. Both skipped invocations remain in the totals.

The [separate window check](window.json) passed the pipeline receipt reader and mutation checks against the existing [one-aircraft sample](../dated/pipeline/1/python.json). It provides no fresh timing. Source reader test files changed between 258fffd and 91c975c. Match the function names and hashes before attributing results across revisions. Two isolated Gridiron setup and repository tests require additional checks outside these four phases.

From the review tree, run the extractor against the original clean application checkout and the full private output folder. From that checkout, run the window check with the pre-existing receipt.

```sh
python -m evidence.30.sql_recheck.receipt "$clean/focus-app" "$out" > "$out/review.json"
cd "$clean/focus-app"
FOCUS_SQL_BENCHMARK_RECEIPT="$PWD/evidence/30/dated/pipeline/1/python.json" python -m pytest -q --tb=short tests/bench/test_pipeline_suite.py::test_window_measured_to_finalize --junit-xml="$out/window.xml"
```
