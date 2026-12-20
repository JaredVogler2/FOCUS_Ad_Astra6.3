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

## Gridiron grading policy regression

The [isolated checks](league-retries.json) found two issues outside the four original phases. An empty database lacks the known completed run required by the roster test's `_disposable` fixture. With the installed smoke records in place, the roster grants test passed. The league replay needs its own empty database. It failed against the earlier rating digests.

Commit `50484ad` moved the fixture generator and grading default to `grading-demo-v2`. Replaying `bb4378f`'s input archive with grading v1 and the current team reader reproduced all nine original file ratings and every byte of [the original team archive](../../24/grading-demo-v1/game.json). Replaying the current fixture with grading v2 matched all nine freshly observed fixture hashes from [the SQL comparison](../../24/parity.json). Only 268 measure source digests changed between team archives. The [regression test](../../../tests/unit/test_gridiron_archive.py) checks every other value and all nine receipts. The [original SQL and file checks](../../24/grading-demo-v1/) remain available. No policy, scoring algorithm, access rule or approved history changed.

The [updated test and dashboard receipt](league-after.json) covers the working changes on 97105be. The SQL test passed with no skips on a fresh loopback SQL Server 2022. It includes the 12 roster authority captures, all nine weekly comparisons, storage conflicts, rollback, rejected publication, erasure and protected team history. Weeks 1–6 matched across stores. The deliberate Steel reconciliation probe still distinguished week 7 and both versions of week 8. Chromium checked 98 role and width combinations, including 63 game revision and width checks. It issued zero external requests. The ordinary SQL workflow now includes both test paths.

```sh
python -m evidence.24.game --check
python docs/execution/dashboard/game_data.py --check
python docs/execution/dashboard/check.py
bash evidence/24/seed.sh --empty -- python -m pytest -q -s --tb=short -p no:cacheprovider tests/integration/test_gridiron_evidence_sql.py
```

The wider verification also passed all 302 tests in 367.98 seconds with `python -m pytest -q --tb=short tests/unit/test_gridiron_*.py tests/unit/test_policy_registry.py docs/execution/dashboard/test_game_data.py`. The new archive regression had failed on the earlier SQL reference alongside 60 passes in the smaller selection.
