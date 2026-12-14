# How fast can a manager retrieve a quarter of performance?

**The first business-unit grade took 3.783 s for 8,280 team-shifts.** The companion request for job outcomes took 0.771 s. Subsequent requests with the same dates had medians of 41 ms and 38 ms. A corrected shift changed from 75.1 to 71.7 and both responses moved to the new revision.

[SQL replay](compare.py) · [Timings in nanoseconds](receipt.json) · [Checks](test_quarter.py) · [Dashboard walkthrough](../grade_view/README.md) · [Scoring at 375,000 facts](../points_next/SCALE.md)

## First requests and repeat requests

| Signed-in manager scope | Team-shifts | Grade | First grade, ms | Repeat, ms | First jobs, ms | Repeat, ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| One shift on Nov 1 | 30 | 75.1 | 394 | 36 | 304 | 31 |
| Nov 1 production day | 90 | 75.2 | 197 | 38 | 148 | 40 |
| Oct 26 – Nov 1 | 630 | 75.2 | 477 | 34 | 207 | 34 |
| One team, quarter | 276 | 75.0 | 364 | 52 | 215 | 38 |
| One superintendent, quarter | 1,656 | 75.0 | 890 | 39 | 311 | 34 |
| Oct 20 – Nov 16 inclusive | 2,520 | 75.0 | 1,252 | 37 | 360 | 36 |
| Business unit, quarter | 8,280 | 75.0 | 3,783 | 41 | 771 | 38 |

The test seeded 30 teams, five superintendents and all three daily shifts from Oct 1 to Dec 31, 2026. It includes the autumn clock change. Each team's planned minutes vary from 120 to 600 per shift, with 50% to 100% completed in sequence. The quarter has 2,980,260 planned and 2,235,114 verified standard minutes. There is no off-plan credit, approved relief, missing evidence or sequence charge in these vectors. Both terms of the demonstration formula therefore equal the verified share. A separate [browser exercise](../grade_view/README.md) checks relief and missing evidence.

The reader recomputes a single result from pooled quantities, using current evaluations. The same job identifier recurs across three shifts on a production day. Both responses must carry an identical revision. The driver independently verifies the pooled score, standard minutes, shift count, completed and missed totals, number of job groups and page size. The quarter includes 2,760 job groups across one synthetic line. Only the first 50 are shown. A revised shift removes 378 verified minutes. The scoped lead sees 74.6 for the revised team quarter. Both requests for a different team are denied with HTTP 403.

## What the times include

The harness creates an isolated SQL Server 2022 and uses the evaluator and app reader roles. It appends synthetic evaluations through the usual stored procedures in one setup transaction per day. Seeding took 274.174 s and preceded the reads. Each measurement spans a signed-in request to a Flask test client through the serialized body. The grade uses daily breakdowns. Jobs use the default job and aircraft grouping with all outcomes. Requests are sequential here. The browser issues the pair concurrently. No browser rendering or external network delay is included.

Each first read has a new query key. SQL and OS caches may be warm. Each repeat is the median of three identical dated requests, eligible for the application's response cache with revision checks. First and repeated latencies have different meanings. Maximum process RSS went from 60,864 KiB before reads to 61,568 KiB after them, including the Python fixture writer and HTTP client. These are process high-water marks on one host. They exclude SQL Server and do not measure incremental allocations directly.

The fixture uses previously evaluated demonstration quantities. It does not generate 276 scheduled aircraft shifts, reconcile a quarter of raw source events, or establish historical position or building ownership. The timings do not establish production capacity under concurrent users. No grade required scheduling or opening a full plan.

## Reproduce

From the application directory use the locked test environment, Docker and an unused output directory. The runner creates and disposes of the local SQL instance.

```sh
bash evidence/30/grade_sql/run.sh /tmp/focus-history
python -m pytest -q evidence/30/grade_sql
```
