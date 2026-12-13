# FOCUS historical range lab

**One four-year building read returned a 1,143-byte result in 623 ms.** In 20 repeats the 95th percentile was 857 ms. The largest measured reader process used 24,800 KiB of resident memory. The independent reconciliation checked all 278,314 selected job records.

This is a local SQLite feasibility experiment for the [dashboard brief](../../ROLE_DASHBOARDS.md). It has no connection to the scheduler, application database or [interactive preview](../README.md). The data is synthetic. It measures reading pooled physical work, with no grades, economics, user authentication, dispatch or production performance claims.

## What the result means

The 401-day Building A query covers 27,774 distinct team-shifts. Frozen work accounted for 4,515,905 standard person-minutes and approved additions contributed another 125,440. The complete denominator is **4,641,345 minutes**.

| State | Standard person-minutes |
| --- | ---: |
| Verified on-plan work observed | 3,932,465 |
| Missing tooling | 139,095 |
| Inspection pending | 127,850 |
| Unfinished predecessor | 121,155 |
| Parts or kit | 109,345 |
| No reason recorded | 104,415 |
| Rework tag | 93,650 |
| Unresolved evidence | 13,370 |
| **Total** | **4,641,345** |

A miss has one primary reason in these examples. The verified and missed observations reconcile with the unresolved minutes. **The full-period completion fraction is withheld.** There were 62 missing summaries, 44 unknown units and 21 pending units. The response labels the partial separately and includes only fully observed team-shift and position combinations in that figure. The partial numerator is 3,926,450 verified minutes and its denominator is 4,620,925 minutes. Combining 200 of 400 with 100 of 100 in the hand-checked fixture yields 300 of 500, or 60%. A period spanning two policies returns separate groups without one combined percentage.

## Recorded query performance

[results.json](results.json) contains exact microseconds, response lengths, coverage, checks and query plans. Times below are milliseconds. Each row uses a fresh Linux process and includes authorization, SQL, pooling, serialization and, on the first read, opening the database. The operating system file cache could already contain pages. The first-read column is a fresh connection measurement. Warm columns summarize 20 more queries on that connection. SQLite performed local file I/O. No network, rendering or simultaneous user load was measured.

| Query | First read | Warm median | Warm p95 | Peak RSS in KiB | Jobs independently checked |
| --- | ---: | ---: | ---: | ---: | ---: |
| One team's third shift | 2.876 | 0.126 | 0.429 | 15,104 | 3 |
| Building day | 2.160 | 0.528 | 0.828 | 15,104 | 184 |
| Building week | 4.085 | 2.478 | 3.324 | 15,104 | 1,291 |
| Position 2 quarter | 13.793 | 9.833 | 12.574 | 15,488 | 4,369 |
| Building quarter | 42.051 | 33.421 | 44.844 | 15,792 | 16,790 |
| Building 400 days | 160.168 | 156.623 | 391.590 | 19,988 | 74,069 |
| Building 401 days | 141.674 | 166.027 | 347.168 | 19,988 | 74,262 |
| One team over four years | 35.083 | 14.887 | 18.152 | 23,168 | 11,718 |
| Building over four years | 623.014 | 679.956 | 856.656 | 24,800 | 278,314 |
| First 20 observed misses in 90 days | 17.395 | 12.508 | 105.290 | 17,920 | Page test |

The p95 is the nearest-rank sample. Short trials on a shared host fluctuate. The 401-day read used two windows and four years used four. A separate sequential run of 1,000 mixed queries over shifts, days, weeks, positions, team history and quarters recorded 5.253 ms median and 61.310 ms p95. Its resident memory changed from 23,656 KiB after warming to 23,776 KiB after the last collection, an increase of 120 KiB (0.51%). Process high-water marks come from Linux `ru_maxrss` before reference checks. Settled samples come from `/proc/self/status`. Neither includes filesystem cache.

## Data and controls

- The [fixture](fixture.py) uses **375,000 distinct job identities** across 50 synthetic lines. Each line has 4,500 shared baseline names and 3,000 line-specific repair names. Each job appears once in the frozen inventory over the entire four-year history. The generator deliberately omits some summaries and adds corrected revisions to others. This is a size and query profile with sparse jobs per shift.
- From 1 January 2021 through 31 December 2024 there are 32 teams, three shifts per local production date, two buildings and 140,256 team-shifts. Position attribution splits selected shifts into 155,840 obligations across positions 0–3 and an explicit unassigned group. A team moves buildings in 2024. Each obligation retains ownership at its shift start. The local start date owns overnight work. The generator does not derive shift times from real calendars.
- The [reader](lab.py) accepts a trusted synthetic subject. Every read validates whole-group access. A restricted manager cannot request a parent group with any unauthorized members. Exact bound SQL predicates require a matching subject, building and team on returned rows. The client cannot supply grants. This simulates scope checks on local data. Production requires server authentication, trusted grants, revocation, audited access and independently controlled database permissions.
- A read transaction pins the revision across inclusive, nonoverlapping windows of up to 400 dates. The latest available summary revision at or before that revision wins. Older rows remain in storage. An absent summary keeps its original obligation in the denominator. A revision change invalidates the result. The caller can cancel at a window boundary and restart a fresh request. No existing API limit changes.
- Separate indexes start with building, building and team, or building and position, then production date. Summary queries never read job inventory, outcome detail, frozen plan payloads or source rows. SQL may use temporary B-trees for grouped counts. Python holds the accumulated sums per policy and the requested detail page. The cache setting is 8 MiB per connection, with file-backed temporary storage and memory mapping disabled.
- A separate detail read uses ordered keyset pages capped at 20 misses. HMAC binds the cursor to subject, filters, reason and revision. Reauthorization runs on every page. The compact job record remains visible beyond 90 dates, marked `DETAILS_EXPIRED`. The experiment holds no raw evidence archive. The 90-day marker and 400-day windows model current design limits.
- [Reference checks](reference.py) independently sum the frozen job inventory against current detailed outcomes, bypassing summaries. This trusted offline check runs after each permitted benchmark read. [Twelve tests](test_lab.py) cover hand totals, incomplete records, effective transfers, split positions, policy boundaries, scope refusal, stale or changed cursors, complete pagination, cancellation and revision drift.

## Reproduce

Use Python 3.12 on Linux with the standard SQLite extension. The recorded build used Python 3.12.14 and SQLite 3.53.1. No packages or servers are needed.

```sh
cd docs/execution/dashboard/ranges
python3.12 -m unittest -v test_lab
python3.12 bench.py > results.json
```

The benchmark uses one CPU by affinity and sequential child processes. It builds the database under a temporary directory and cleans up automatically. The file measured 49,377,280 bytes, with a 34,832 KiB builder peak and 8.099 s for generation and structural checks. Reruns overwrite only the specified results file.

Before selecting a production architecture, repeat the experiment against the production-shaped SQL Server schema and actual evaluation revisions, including fractional effort and complete scope membership. Exercise concurrent readers and writers, cold storage, retention transitions, authorized API responses and device rendering. This lab supplies no evidence of end-to-end scheduler timing or official performance scoring.
