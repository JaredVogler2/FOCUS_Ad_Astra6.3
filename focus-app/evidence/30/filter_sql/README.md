# A manager's quarter across 375,000 SQL outcomes

These browser timings predate connection reuse. The runner exercises the current application. See the [controlled 120-visit study](../browser_overlap/README.md) for the latest signed-in measurements.

In a controlled comparison, opening the second page took **0.230 s** at the median with two pages cached together, down from **1.401 s**. The first page took longer at the median. The first grade appeared in 1.175 s, followed by the first 50 matching jobs at 2.747 s from navigation. Each of the 80 views showed the same 81.9 demonstration grade and exactly the expected page. Four separate filtered API requests took 0.936–1.852 s versus 11.768–17.564 s to stream the complete selection.

[Measurements](receipt.json) · [Reproduction driver](trial.py) · [Archive checks](test_filter_receipt.py) · [Browser checks](../browser_sql/measure.py) · [SQL paging](../../../focus/data/performance_pages.py) · [Cache](../../../focus/web/serializers.py)

## Visible results in Chromium

Each cell gives the median and the slowest of ten observations in seconds, using nearest ranks five and ten. With this small sample p95 is the maximum. The score and row timers both start at the same navigation or click. The row time already includes the score.

| Visit | Single page score | Paired score | Single page rows | Paired rows |
| --- | ---: | ---: | ---: | ---: |
| Cold first page | 1.001 / 1.811 | 1.175 / 1.980 | 2.187 / 5.057 | 2.747 / 4.197 |
| Reload first page | 0.402 / 0.638 | 0.428 / 0.667 | 0.475 / 0.737 | 0.498 / 0.872 |
| Click to page 2 | 0.185 / 0.329 | 0.185 / 0.654 | 1.401 / 2.851 | 0.230 / 0.814 |
| Bookmark page 7,500 | 0.789 / 1.559 | 0.912 / 1.803 | 1.895 / 3.310 | 2.355 / 6.505 |

The SQL history reader groups adjacent 50-row job-and-aircraft pages into one authorized 100-group result. Either neighbor can be opened first. The server keeps the larger result in the existing byte-limited cache and sends just the requested half. A different page pair still requires a query. The score and the job request have separate revision checks. The cache key binds the subject, team scope, grants, filters, policy and data revision. A correction produces a new key. A role change cannot reuse another role's response. The fixture reader, smaller pages, time-relative queries and dispatch checks retain their existing behavior.

All ten page-two requests hit both the score and paired job caches. All ten controls missed on the job request. The median page-two job request fell from 1,245.0 to 64.9 ms. The median cold response to the job request rose from 1,228.3 to 1,590.2 ms. The paired mode adds work on a miss. Host contention also affected the score, which has identical code in both arms. An [earlier run](../browser_sql/README.md) on a busier host measured 3.624 s to first rows at the median. More observations under representative user load are needed to decide whether read-ahead is worthwhile for users who rarely open page two.

After the final bookmark the cache held 128,803 serialized bytes with pairing and 113,082 without pairing. Its per-process limit is 16 MiB plus Python overhead. The two arms transferred the same 230,316 bytes at first open. Browser JavaScript heap samples after paired renders reached 5,746,004 bytes. Python's combined high-water mark was 84,456 KiB, including setup, both browser arms and the filtered comparisons. Those observations exclude SQL memory, native browser allocations and unobserved peaks. A single job can have many attempts. SQL sorting, tempdb space and concurrent sessions still need sizing.

## Preserving the complete history behind an outcome filter

SQL pins the authorized current team-shift evaluations, then checks for a matching unit within each job or job-and-aircraft group. A critical unexplained miss requires all three facts on the same unit. It must be missed, have MUST priority and contain the exact reason token. For selected groups SQL totals every attempt and ranks the results. Python folds only the page's attempts into the existing breakdown. Unknown minutes still propagate to the relevant totals.

| Filter and page | Groups | Full stream (s) | SQL page (s) |
| --- | ---: | ---: | ---: |
| Unexplained MUST misses by job and aircraft, 1 | 37,500 | 12.828 | 1.522 |
| Missed by job and aircraft, 1,500 | 75,000 | 15.420 | 1.353 |
| Missed by job, 2 | 34,500 | 17.564 | 1.852 |
| Out of sequence by job and aircraft, 375 | 18,750 | 11.768 | 0.936 |

The missed-by-job view kept 4,050,000 completed minutes and 675,000 excused minutes alongside 2,250,000 missed minutes. Each response matched the complete reference data hash, including all causes and totals. The tests also cover open work, missing measurements, job ID fallback, case, trailing spaces, page boundaries and out-of-range requests. The separate [industrial engineering query](../../../focus/data/repeat_pages.py) counts distinct team-shifts over 14 production dates, returns at most 50 job numbers, and distinguishes no evidence from no matches. See [SQL tests](../../../tests/sql/test_repeat_pages.py). No scheduling, regrading or changes to historical plans happen on these reads.

## Reproduce

Use the locked verification environment, Chromium and a free Docker loopback port 16393. Run from the application folder with a fresh output directory. The script installs, verifies and removes its own SQL Server 2022 Developer instance.

```bash
PATH="$PWD/.venv/bin:$PATH" bash evidence/30/filter_sql/run.sh /tmp/focus-filter-check
.venv/bin/python -m pytest -q evidence/30/filter_sql tests/integration/test_api_pagination.py
```

Seeding the [same synthetic history](../dashboard_jobs/README.md) took 116.453 s outside the timers. One SQL instance with a 4,096 MiB memory setting served 50 lines, ten teams, 250 shifts and 84 production dates. For each of four runs, the [browser observer](../dashboard_speed/observe.js) timed five signed-in visits of each kind. Order was single, paired, paired, single. Every cold load resets the browser context and the Flask projection cache. SQL and operating system caches can stay warm. The reader role and actual HTTP responses are used throughout. The filter tests use the signed-in Flask test client after browser timing, one sample per request and method with alternating order. The full-stream control disables SQL page selection, leaving identical membership filters and scoring. This measures access to already published history on one shared four-CPU, 16 GiB host. Workplace latency, simultaneous distinct users, input preparation and fleet scheduling are outside the test.
