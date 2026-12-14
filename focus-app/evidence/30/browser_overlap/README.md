# A quarter grade in 0.69 seconds and 50 jobs in 1.62 seconds

A signed-in business-unit manager opened a quarter with 375,000 synthetic job outcomes in Chromium. **Keep the score first and reuse SQL connections inside each request.** That combination had the fastest median for all four navigation tasks. The slowest of its ten first visits took 0.967 seconds for the score and 2.035 seconds for the first page. These measurements apply to the local test environment.

[Raw measurements](receipt.json) · [Reproduction](trial.py) · [Independent archive checks](test_readcase.py) · [Connection lifetime](../../../focus/data/sql_store.py) · [Allowed requests](../../../focus/web/routes.py) · [Earlier page comparison](../filter_sql/README.md)

## Visible results

Each cell gives median / maximum in seconds, nearest ranks five and ten. With ten observations per cell, the maximum is also the nearest-rank p95. All clocks start at navigation or click. First-page time includes the score.

| Task | Fresh SQL connection per transaction | Reuse within request, score first | Reuse within request, overlapping reads |
| --- | ---: | ---: | ---: |
| Cold score | 0.903 / 1.448 | **0.693 / 0.967** | 1.182 / 1.527 |
| Cold first 50 jobs | 1.999 / 3.759 | **1.617 / 2.035** | 1.773 / 2.009 |
| Reload through rows | 0.429 / 0.515 | **0.332 / 0.450** | 0.383 / 0.607 |
| Click to page two | 0.220 / 0.263 | **0.154 / 0.247** | 0.159 / 0.234 |
| Open bookmark to page 7,500 | 1.629 / 2.590 | **1.576 / 1.714** | 1.640 / 1.688 |

The median first grade was 23% faster and first page 19% faster with reuse. The overlapping variant started both HTTP reads together for 571 ms of median overlap on first open. That delayed the grade by 489 ms versus the chosen path. The experiment keeps that [candidate](overlap.js) outside the installed web application. The timing difference can vary under other workloads.

## What changed

* A request for context, historical performance, historical jobs, team-lead actions or fleet status can reuse its own idle SQL connection. There were 55 connections for each set of 20 visits, down from 210, with the same 55 API requests. Each transaction retains its own cursor, commit and rollback. Cleanup closes the connection at the end of the request. A failed transaction or cursor close discards the connection. A nested query cannot borrow a connection that is in use. [Tests](../../../tests/unit/test_dashboard_connections.py) include cross-store, thread, nesting, failure and cancellation paths.
* Normal authorization, team scope and revision checks still apply. The current grade appears before detail. Changed policy, team-shift counts or revision invalidate mixed results. New evaluations and publications advance their version immediately. Rebuilding an existing projection or changing a description without advancing the evaluation head can leave the cached result until the next clock minute.
* SQL filters and ranks eligible groups, computes exact totals and sends details for a bounded page. Adjacent 50-row pages use a shared 100-group cache entry. The API sends only 50 rows. The serial arms both transferred 230,316 bytes on first load, including 81,805 bytes of decoded API bodies.
* The retained cache grew from 94,237 bytes to 128,803 after opening the final bookmark. The limit is 16 MiB per process for serialized keys and values, plus object overhead. Maximum sampled browser JavaScript heap was 5,753,152 bytes. The Python high-water mark was 83,620 KiB across seeding and all three methods. These observations exclude native browser allocations, SQL work tables and other processes.

## Reproduce

Use the locked verification environment with Docker, a free loopback port 16393 and Chromium available. From the application directory choose a new output directory.

```bash
PATH="$PWD/.venv/bin:$PATH" bash evidence/30/browser_overlap/run.sh /tmp/focus-readcase 5
.venv/bin/python -m pytest -q evidence/30/browser_overlap tests/unit/test_dashboard_connections.py
```

The script starts and removes an isolated SQL Server 2022 Developer instance, checks paging and seeds a single history in 83.765 s outside the timers. The workload has 50 lines, ten teams, 250 team-shifts and 84 production dates. The same signed-in test uses the restricted reader in six blocks of 20 visits, in the order fresh, reuse, overlap, overlap, reuse, fresh. Cold loads clear the Flask projection cache and use new browser contexts. SQL and OS caches may stay warm. The observer waits until the browser has had a frame to draw each milestone. All 120 visits showed the 81.9 demonstration grade and the expected page. Response hashes matched across all modes on each page. The test excludes browser startup, sign-in, production network latency, other simultaneous users and pre-shift planning. It uses the fixture clock, so an advancing clock and changes at a shift boundary still need testing.
