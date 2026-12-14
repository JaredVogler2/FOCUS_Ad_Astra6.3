# Dashboard response time in Chromium

This test opens a real signed-in manager session on a loopback Flask server using the fixture store. It times the interval from browser navigation or a click until the screen has data. No HTTP responses are mocked. [Raw measurements and summaries](receipt.json) include 20 runs of each action.

## Results

All timings are seconds, shown as p50 / p95. Counts and bytes are medians. This test used Chromium 156.0.8078.79 in a shared container limited to four CPUs and 16 GiB.

| Screen | First result (s) | Matched rows (s) | Transfer bytes | API bytes | DOM elements |
| --- | ---: | ---: | ---: | ---: | ---: |
| Schedule · cold | 0.441 / 0.755 | 0.441 / 0.756 | 151,312 | 14,248 | 511 |
| Schedule · reload | 0.227 / 0.323 | 0.227 / 0.323 | 26,139 | 14,248 | 511 |
| Quarter · cold | 0.526 / 0.631 | 0.789 / 0.964 | 183,540 | 35,029 | 1,610 |
| Quarter · reload | 0.204 / 0.427 | 0.243 / 0.484 | 46,920 | 35,029 | 1,610 |
| Next jobs · click | 0.063 / 0.128 | 0.367 / 0.477 | 28,174 | 26,974 | 1,511 |

The quarter shows a score first, then 50 matching job rows. The second page brings the application projection cache to 47,292 bytes of serialized keys and payloads for the summary and two pages. This count excludes Python object overhead, the rest of the server process and the Chromium heap.

The schedule sample is the published six-aircraft manufacturing demo. Its team lead board on October 26, 2026 has four scheduled actions for PROD-A's first shift. Each row must include an assignment ID and time. The demo has no dispatch readiness check for these actions.

The historical sample is a separate Q3 2026 dataset in the same application. PROD-A has 75 sampled first shifts with 100 outcomes each. Across the quarter, 150 job codes appear on each of 50 historical aircraft for 7,500 distinct job and aircraft pairs. Each job has 60 standard person-minutes and 90% are complete. The script verifies the 90.0 demonstration score, shift count, evaluation revision, page number, all 50 displayed pairs and page count of 150. Page two must replace the first 50 pairs and retain the score.

## Timing method

- Each pair opens a new browser context with an empty asset cache, signs in before timing, then reloads the same URL in that context. At the start of every pair the Flask projection cache is emptied. The quarter read must miss twice for the score and jobs, then the repeat must hit twice. Page two must reuse the score and fetch a new job page. The team lead board bypasses this server cache. The server process, Chromium process and OS file cache are shared throughout. The first sample is included. The page two test clicks **Next jobs** after the quarter reload.
- Chromium runs headless at 1280 × 900 with reduced motion. [Browser instrumentation](observe.js) uses the navigation time origin or the captured click and waits one animation frame after the content becomes drawable. This approximates the first paint opportunity. It includes the request, server work, data transfer and browser rendering. Rows may be below the viewport. For page two it waits for a new view and table.
- The first useful result is an assigned action on the schedule or the period score on the quarter view. The job table appears after the application checks the summary and jobs refer to the same evaluation revision. Page two timing uses the matched table. Only completed Resource Timing entries through that milestone are included. Navigation entries are included on full loads. Transfer bytes use Chromium's transferSize estimate, including estimated response headers. API bytes are decoded response bodies. DOM counts cover the entire document at that point.
- Percentiles use nearest ranks 10 and 19 of 20 sorted observations for each metric independently. This is a local smoke benchmark under shared host load. It excludes browser startup, authentication, source queries, plan generation, evaluation, SQL Server, network latency beyond loopback and concurrent users. It does not establish production latency, a full 375,000-job browser test or a browser memory bound. Compare the separate [375,000-group stream](../job_pages/README.md) and [SQL quarter](../grade_sql/README.md) tests.

## Reproduce

Use the application directory with the verification dependencies and either Playwright Chromium or system Chromium installed. The driver builds a fresh demo in a temporary directory and aborts on failed assertions, HTTP errors or uncaught page errors. Use `--pairs 1` for a smoke test. The archived test checks measurement consistency without starting a browser or setting a latency threshold.

```bash
PYTHONHASHSEED=42 PYTHONPATH=. .venv/bin/python -B evidence/30/dashboard_speed/benchmark.py --pairs 20 > /tmp/focus-dashboard-speed.json
.venv/bin/python -B -m pytest -q evidence/30/dashboard_speed/test_dashboard_speed.py
```
