# Chromium dashboard against 375,000 SQL Server outcomes

The archived trial predates paired pages and connection reuse. The runner exercises the current application. See the [controlled 120-visit study](../browser_overlap/README.md) for the latest signed-in measurements.

In ten cold loads, the median time to see the quarter score was **1.608 seconds**. The first 50 matching jobs appeared after **3.624 seconds** in total. Reloading the same quarter reached the rows in **0.987 seconds**. These measurements come from Chromium 156.0.8078.79 on a shared four-CPU host with 16 GiB of memory.

Each timing cell shows p50 / p95 seconds. Ten observations give nearest ranks five and ten, so p95 is the slowest observed value. Bytes and document element counts are medians. The final two columns describe the whole page or click through the job table milestone.

| Visit | Score (s) | Matched jobs (s) | Jobs GET (s) | Transfer bytes | DOM elements |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cold, page 1 | 1.608 / 4.799 | 3.624 / 8.729 | 1.960 / 3.975 | 230,316 | 2,215 |
| Reload, page 1 | 0.805 / 1.407 | 0.987 / 1.596 | 0.151 / 0.253 | 93,696 | 2,215 |
| Next jobs, page 2 | 0.277 / 0.444 | 2.391 / 3.865 | 2.181 / 3.441 | 77,379 | 2,216 |
| Bookmark, page 7,500 | 1.139 / 1.821 | 3.312 / 6.022 | 2.222 / 4.305 | 93,147 | 2,165 |

This baseline predates server-side read-ahead. Each cold load required two cache misses. Reloads hit both entries. Page 2 and the last page each reused the score and missed on the job request. The median page-two jobs request alone took 2.181 seconds.

Seeding took 93.85 seconds. The Python process high-water RSS after setup was 63.9 MiB and reached 78.5 MiB. The application cache retained 113,082 bytes of serialized keys and values after the final bookmark. Chromium reported 1.7–5.4 MiB of used JavaScript heap immediately after the table timings. These snapshots omit non-JavaScript renderer memory and SQL Server process memory. They do not establish a memory ceiling.

## What the screen showed

All 40 visits must show the same Q4 2026 demonstration score of **81.9** for the signed-in manager's entire business unit. The [existing SQL workload](../dashboard_jobs/README.md) gives 50 synthetic aircraft 4,500 shared baseline and 3,000 line-specific rework outcomes each. It covers 10 teams, 250 team-shifts and 84 production dates. The SQL evaluator commits the data through the normal write procedures. The web application reads as a separate SQL reader. This history tests the display of completed evaluations. It does not exercise the scheduler, source loads, blocker classification or crew feasibility.

The [driver](measure.py) checks the manager identity, all-team scope, exact scope key, selected dates, team counts, policy, grade and revision across the context, summary, jobs and displayed result. It checks all outcome totals and 10,125,000 planned standard person-minutes against the seed. Every page must show the correct 50 job and aircraft pairs in order, from shared work on lines 1301–1350 on pages 1 and 2 to rework R-1350-2950 through R-1350-2999 on page 7,500. The receipt records hashes of complete summary and job response bodies. There are no mocked responses.

## What the clock includes

1. A new browser context starts with an empty asset cache and a fresh manager session. Before each set, the Flask projection cache is cleared. Navigation to the business-unit quarter starts the clock. The same Flask process, browser process, SQL instance and operating system remain running. SQL buffers and query plans can be warm.
2. Chromium reloads the same URL. Next, a click on **Next jobs** requests page two inside the dashboard. The driver then opens the last page from a direct bookmark in a new tab using that same context. The bookmark includes a full document navigation. The earlier page-two click does not.
3. The [page observer](../dashboard_speed/observe.js) measures from the navigation time origin or captured click through one animation frame after the score and table independently become drawable. The click waits for a replacement view. Rows may be below the viewport. The job timer is cumulative from the start, so it already includes the score request. Browser Resource Timing gives individual API durations and transfer bytes including estimated response headers.
4. Measurements include HTTP, authorization, revision checks, SQL reads on cache misses, serialization and browser rendering. They exclude database setup, authentication, browser launch, corporate network delays, multiple simultaneous viewers and production load. Shared host CPU contention varied during this run. Individual GET latency does not isolate SQL execution time.

## Reproduce

Use Linux, the locked test dependencies, Docker, available loopback port 16393 and Chromium installed via Playwright or the system. From the application directory, choose a new output directory. The [runner](run.sh) uses the repository's disposable SQL Server 2022 helper with a 4,096 MiB SQL memory setting and stops the container on exit. The output directory receives a verification log, timings and [receipt](receipt.json). For a smoke run use a final argument of 1. The receipt check runs without Docker or Chromium.

```bash
PATH="$PWD/.venv/bin:$PATH" PYTHONHASHSEED=42 bash evidence/30/browser_sql/run.sh /tmp/focus-browser-sql 10
.venv/bin/python -B -m pytest -q evidence/30/browser_sql/test_browser_sql.py
```
