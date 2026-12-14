# SQL Server paging for the performance dashboard

**Median time across six dashboard pages fell from 13.733 s to 1.804 s.** All six comparisons returned identical API data. The quarter score stayed at 81.9.

[Raw measurements](receipt.json) · [Benchmark driver](compare.py) · [Run script](run.sh) · [Verification](test_dashboard_jobs.py) · [SQL reader](../../../focus/data/performance_pages.py)

## First, middle and last pages on SQL Server 2022

| Grouping | Page | Stream, s | SQL paging, s | Time saved |
| --- | ---: | ---: | ---: | ---: |
| Job and aircraft | 1 | 13.309 | 1.469 | 89.0% |
| Job and aircraft | 3,750 | 12.995 | 1.400 | 89.2% |
| Job and aircraft | 7,500 | 13.267 | 1.732 | 86.9% |
| Job | 1 | 14.377 | 1.992 | 86.1% |
| Job | 1,545 | 16.039 | 1.987 | 87.6% |
| Job | 3,090 | 14.156 | 1.875 | 86.8% |

The six job requests together took 84.144 s through the original reader and 10.456 s using SQL paging, a reduction of 87.6%. The two separate quarter grade requests took 0.354 s and 0.237 s on the same unchanged code path. Their difference illustrates timing variability. The median above describes the six distinct page requests, with one sample per page and mode.

The SQL Server memory setting was 4,096 MiB. Seeding took 100.638 s. The combined Python process high-water mark was 64,952 KiB after setup and 67,248 KiB after all reads. This includes setup and both readers, so it cannot establish per-reader memory savings.

## Workload

The quarterly history contains 375,000 synthetic outcomes for 50 aircraft. Each line has 4,500 shared baseline shop orders and 3,000 line-specific rework orders. The 250 team-shifts each carry 1,500 records of 30 standard person-minutes. Ten teams appear over 84 production dates in the fourth quarter of 2026. This is a controlled test of historical reads. The synthetic counts per team-shift are independent of crew size, workplace attendance, actual dispatch or scheduling feasibility.

Of the 375,000 rows, 225,000 are done, 75,000 missed, 37,500 excused and 37,500 unplanned with credit. A separate flag records 18,750 out-of-sequence planned units among the completed work. The demonstration score is 81.9 after one rounding step. Throughput is 87.5%, adherence is 75%, and the sequence charge is 0.556 points. All 10,125,000 planned minutes contribute to the charge denominator.

The reader compares all-outcome requests grouped by shop order and aircraft (375,000 groups), and by shop order alone (154,500 groups). Each page contains 50 groups. The first page of shared shop orders includes 2,500 underlying units. Each of the five other measured pages needs 50 units.

## What is measured

The evaluator writes current revisions through the application and normal stored procedures, committing five team-shifts per transaction. A separate application reader uses a signed-in manager and a fresh Flask application per request. The timer includes the HTTP test-client GET, SQL reads, scope and revision checks, and response serialization. It excludes seeding, application setup, login, browser rendering and external network latency.

Both modes read the same committed scope. The stream baseline bypasses the page helper and reads all selected detail. The SQL mode checks that the original stream is never requested. The driver alternates which mode goes first. Each page has a single timed observation per mode. The database and operating system can have warm caches, and load on the shared host can vary. The grade request provides a control since its code path is identical in both modes.

Each pair must have identical hashes of the complete API data object. Both versions must match independently computed page identities, period-wide totals, group and shift counts, and the same grade revision. The raw HTTP envelope carries a request ID. The equality check uses the data object inside that envelope.

## Scope and limits

SQL still ranks and totals all authorized units for the date range. Peak SQL memory, sorting spills, tempdb usage and concurrent reader load need separate production sizing. A frequently repeated shop order can return many underlying units for one group. This study predates the [filtered group query and browser trial](../filter_sql/README.md), which retain every attempt of matching groups. A grade over a larger number of team-shifts has its own [quarter benchmark](../grade_sql/README.md).

## Reproduce

From the application directory, use the locked test dependencies, Docker, a free loopback port 16393 and an unused output directory. The script creates and disposes of an isolated SQL Server 2022 instance. It runs the page contract tests before the benchmark. The receipt tests below validate the checked-in result.

```sh
bash evidence/30/dashboard_jobs/run.sh /tmp/focus-dashboard-jobs
python -B -m pytest -q evidence/30/dashboard_jobs
```
