# Historical performance at fleet scale

Run from the application directory on Linux. The first command compares saved totals and
response digests. The second repeats five measurements in fresh child processes and checks
their outputs against the archived reference.

```sh
.venv/bin/python -m evidence.22.range.trial --check
.venv/bin/python -m evidence.22.range.trial > /tmp/focus-range.json
```

## What was measured

Each production day from 1 January 2023 through 31 December 2026 has three shifts,
32 teams and four superintendents. The generator uses the application calendar and
32 deterministic mixes of earned, unexcused, early and off-plan minutes, rotated
across teams. Each row has unique evaluation, team-shift and goal identities. All grades
in this benchmark use the demonstration policy.

The first three cases call `get_performance_rollup` for a demo manager at building
scope with monthly subdivisions. The test supplies membership and projected team-shift
rows at the history read boundary. This includes application scope checks, the period
rules, exact component pooling, the department and team results, spread, diagnosis of
silent misses, executability, the fleet alarm, and a digest of the full response.
The query uses only light rows and never needs expired details. A separate accepted
fixture test covers history storage, readback and expiry.

The API limits custom dates to 400 days. Four year queries exercise the entire history
in one process under that rule. A separate call to the internal `rollup.summarize`
consumes all 140,256 evaluations as one stream, with no API, subgroup or diagnostics
work. Its totals equal the sums of the four year queries. In the jobs case,
`job_patterns` consumes 7,500 SOIs across 50 aircraft, ordered by SOI then line, with
one synthetic stored outcome per pair. It returns 50 pairs and totals for all 375,000.

## Results

The [reference measurements](baseline.json) were taken before the streaming rollup
change. The history provider returned a tuple of all selected light rows, with the
loss column decoded as opaque JSON. The [streamed measurements](results.json) use
a one-pass iterator and an exact typed decoder for that same column. The bounded
job-details algorithm was already in use for the reference. Each case ran once
on a shared host, with some processes overlapping. The timings include variable
load and should be interpreted with their recorded CPU times.

| Case | Rows | Reference / streamed wall (s) | Streamed time outside row generator (s) | Reference / streamed peak RSS (KiB) |
| --- | ---: | ---: | ---: | ---: |
| 2026 Q4 | 8,832 | 15.048 / 9.020 | 1.509 | 134,404 / 34,356 |
| Custom 400 days | 38,400 | 61.381 / 36.651 | 5.104 | 474,640 / 36,600 |
| Four annual queries | 140,256 | 203.340 / 120.713 | 17.710 | 439,968 / 40,860 |
| Four-year summary | 140,256 | 29.755 / 40.094 | — | 220,908 / 39,544 |
| Jobs | 375,000 | 7.384 / 9.787 | — | 32,596 / 32,792 |

The annual queries, custom query, quarter and single summary have identical response
hashes between implementations. The four-year total is 589,075,200 planned minutes,
8,415,360 excused, 509,129,280 earned and 30,155,040 credited off-plan. The jobs case
has 22,500,000 planned minutes, with 2,250,000 missed. The slower summary wall clock
coincided with 27.977 seconds of CPU time, compared with 28.244 for the earlier case.

## Interpretation and limits

Wall times include synthetic row construction, validation of typed fields and
canonical loss decoding. For the three API cases, the extra time column subtracts
the row generator timer. It includes response verification and hashing. The summary
and jobs cases have no separate generator timer. RSS is the Linux process high-water
mark from `getrusage`, including Python and imports. Template setup precedes timing.
Grouping memory still depends on distinct teams, time buckets, causes and shift count.

The history source is synthetic. Database queries, network transfers, stored evaluation
hash checks, browser rendering, detailed evidence reads, plan generation and scheduling
are outside the timing. The 375,000 job outcomes measure historical reporting only.
Production latency and full-inventory scheduling still require independent measurements.
