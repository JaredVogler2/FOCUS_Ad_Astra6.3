# Simultaneous requests for quarter performance

With four simultaneous sessions, grouping identical cold reads reduced median time to the last response by 76.2% and server CPU per burst by 76.4%. The control computed 160 responses across 20 cold bursts. The grouped server computed 40, with 117 requests waiting on identical work.

Times are p50 / p95 in seconds using nearest ranks. Each session contributes a score time and a complete pair time. Burst time runs from the earliest start through the final job response. CPU is the median server CPU time in seconds per burst.

| Sessions | Cache | Variant | Score | Both responses | Whole burst | CPU |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 1 | cold | control | 0.062 / 0.138 | 0.320 / 0.775 | 0.320 / 0.775 | 0.312 |
| 1 | cold | grouped | 0.058 / 0.121 | 0.304 / 0.376 | 0.304 / 0.376 | 0.299 |
| 1 | repeat | control | 0.007 / 0.024 | 0.013 / 0.033 | 0.013 / 0.033 | 0.011 |
| 1 | repeat | grouped | 0.005 / 0.012 | 0.012 / 0.038 | 0.012 / 0.038 | 0.010 |
| 4 | cold | control | 0.245 / 0.476 | 1.447 / 2.283 | 1.509 / 2.322 | 1.538 |
| 4 | cold | grouped | 0.089 / 0.127 | 0.354 / 0.470 | 0.360 / 0.470 | 0.363 |
| 4 | repeat | control | 0.023 / 0.075 | 0.047 / 0.109 | 0.053 / 0.109 | 0.056 |
| 4 | repeat | grouped | 0.019 / 0.043 | 0.042 / 0.096 | 0.047 / 0.096 | 0.049 |

Linux reported a 77.0 MiB high-water RSS in both servers throughout the run. This watermark can include the launcher’s inherited peak, so it gives no evidence of a memory reduction. The two cache entries retained 28,974 bytes of serialized keys and payloads. With four cold clients, the p95 spread between the first and last start was 1.80 ms for the control and 3.52 ms with grouping.

## What ran

- Each client signs in as the same demo manager with a separate session cookie. One client or four clients start together, fetch the Q3 2026 team score, then immediately request the first 50 job and aircraft pairs. These are HTTP requests to the real Flask application over loopback, with no browser rendering or context request. The [browser benchmark](README.md) describes the 75 team-shifts and 7,500 outcomes.
- Two independent four-thread Waitress servers use one fixture directory. The control bypasses only `ProjectionCache.coalesce`. The grouped server runs unchanged. The driver alternates the order of servers and client counts over 20 rounds. It resets only the application projection cache before each cold burst and repeats immediately without resetting. OS and process caches persist. Each server uses four different manager cookies, with login excluded from timing.
- All 800 measured responses must return HTTP 200. Every client verifies the demonstration score of 90.0, team-shift count, policy and revision agreement, group count and ordered job rows. A digest of both response bodies must match across both servers, both session counts and every repetition.
- Session timing starts immediately before the first GET. The score and complete pair timings include reading the response body over HTTP. The burst ends at the last client's second response. CPU is the change in server process CPU across the burst. RSS is the server process lifetime high-water mark, including the Python runtime and test imports. Peaks are shared across tests in a given process and cannot be attributed to a single burst.
- The identity, authorization, query and revision must match to share a calculation. Warm and single-session differences can reflect host noise. Waitress reported brief queue depths of one during this run. Separate managers, different team filters, slow producers beyond the five-second wait, database access, competing writes, a corporate network and a full 375,000-job workload are outside this test. The figures describe this synthetic case on a shared host.

## Reproduce

Run from the application directory on Linux with the verification dependencies installed. The [driver](burst.py) uses only Python's HTTP client and two temporary servers on 127.0.0.1. Use `--pairs 1` for a smoke test. The archived [results](burst.json) include each session time, launch spread, burst duration, CPU, RSS, cache counters, retained bytes and response digest.

```bash
PYTHONHASHSEED=42 PYTHONPATH=. .venv/bin/python -B evidence/30/dashboard_speed/burst.py --pairs 20 > /tmp/focus-burst.json
.venv/bin/python -B -m pytest -q evidence/30/dashboard_speed/test_burst.py
```
