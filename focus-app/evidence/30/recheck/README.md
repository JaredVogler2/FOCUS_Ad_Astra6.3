# Catalog recheck on 258fffd

The [test observations](CASES.md) join the [case index](../../../docs/execution/SYNTHETIC_INDEX.md) to a new synthetic test run. The [receipt](results.json) records the clean revision, original JUnit digest, test file hashes, counts by function and status, and suite time. It omits host identity, parameters, paths outside the project and property values. The run used locked Python 3.12 dependencies, optional native protocol 3 and no optional solver. It finished in 3,014.28 s by pytest’s console timer and 3,014.062 s by the JUnit suite timer.

| Group | Passing invocations | Skipped invocations |
| --- | ---: | ---: |
| Unit | 4,104 | 0 |
| Integration | 1,169 | 64 |
| Benchmark | 222 | 1 |
| Native | 135 | 0 |
| Scoring lab | 74 | 0 |
| Engine and slow | 3 | 0 |
| Total | 5,707 | 65 |

All 64 integration skips require disposable SQL. The benchmark skip requires a full pipeline run or a qualifying receipt. UI and the dedicated SQL folder were explicitly excluded. There were zero failed or errored tests. One pytest warning concerned the JUnit `record_property` output in the policy registry test. Retain these results separately from subsequent worker, SQL and browser runs. These test skips are distinct from a plan validator’s required-check count.

The initial 182-row join had 11 rows with no passing invocation. The corrected index adds A148 and direct test links for A121, A125 and A161. Rejoining the same unchanged receipt yields 183 cases. In 130 rows every linked file was represented without a skip. Thirty-seven rows include at least one skip, 27 have missing files and nine have no passing invocation. A121 and A125 now link to a file with a passing local fixture test and a separate skipped SQL guard. The SQL guard ran in the [disposable SQL suite](../sql_recheck/README.md). These sets overlap. Several linked files contain checks for more than one case. A passed function can exercise a subset of a requirement. Check expected behavior and the exact assertions before closing a gap. No case is promoted here.

From a clean 258fffd `focus-app/`, write the private JUnit file outside the worktree. From the reviewing checkout, run the summarizer against that same clean tree and the new local report. Use a new directory for the output.

```sh
nice -n 12 taskset -c 3 python -m pytest -q -rs --tb=short -p no:cacheprovider tests --ignore=tests/ui --ignore=tests/sql --junit-xml="$out/units.xml"
python -m evidence.30.recheck.summarize "$checkout/focus-app" "$out/units.xml" "$out/recheck"
python -m pytest -q evidence/30/recheck evidence/30/test_synthetic_index.py
```

The [summarizer](summarize.py) requires a clean checkout at extraction time and checks totals against the individual invocations. Its input must be a trusted local report. The original JUnit file does not itself authenticate the revision. The retained file hashes let a reviewer check that linkage against the pinned checkout.
