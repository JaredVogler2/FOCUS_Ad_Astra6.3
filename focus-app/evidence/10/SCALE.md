# Calendar timings for 50 aircraft

Run `python -m evidence.10.calendar_scale` with CPython 3.12 on Linux. The [measured run](scale.json) used a fixed seed and independent work statuses per aircraft day. Across 18,250 dates the planner shared 1,095 physical shifts and admitted 40,679 eligible line and shift combinations. A separate enumeration verified every combination. Every 101st range lookup was compared with a linear scan.

| Operation | Workload | Seconds |
| --- | ---: | ---: |
| Admit and index calendars | 50 lines × 365 days | 0.1385 |
| Build eligible shift lists | 50 lines × 1,095 shifts | 0.1619 |
| Check a line and shift | 375,050 lookups | 0.0830 |
| Find overlapping shifts in 12 hours | 375,050 lookups | 0.3220 |

Peak process memory was 66.7 MiB including generated rows, test queries and reference data. Timing excludes query generation, reference comparisons, database transfers, mechanic assignment, schedule search and publication.
