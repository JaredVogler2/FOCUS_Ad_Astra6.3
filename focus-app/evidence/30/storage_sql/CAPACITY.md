# Full-density SQL Server source verification for 50 aircraft

**The complete input passed. The shift deadline did not.** In one synthetic CS722 trial the restricted source worker returned in **1,140.253 seconds** from the synthetic cut. It committed a snapshot, verified the stored reporting data and advanced source version 1. The separate replay changed no pipeline step and wrote zero additional rows. This measures the source step alone. There was no schedule, plan validation, publication, signature or authorized dashboard view in this trial.

[Full counters](capacity.json) · [Pilot](capacity_pilot.json) · [Diagnostic wrapper](capacity.py) · [Acquisition and audit](compare.py) · [Archive checks](test_capacity.py) · [Previous deadline attempt](../board_next/README.md#full-cs722-deadline)

The earlier attempt ran out of space. For this diagnostic, SQL Server used accelerated database recovery, SIMPLE recovery, periodic checkpoints and PAGE compression on all 77 indexes across the 35 reporting tables and the readiness gap table. The worker used a **1,860-second test lease** and a 1,800-second process limit. The ordinary SQL lease stays at 900 seconds. At the fifteen-minute mark the samples at 899.353 and 903.557 seconds both showed 1,857,897 acknowledged rows inside the open snapshot write. The first sample showing a stored snapshot came at 1,015.489 seconds. The first source pull followed the cut by 0.793266 s. The elapsed time from that pull to worker return was about 1,139.460 s.

The 20-minute window had only 59.747 seconds left at worker return, before assigning work. The [240-second acquisition allocation](../../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md) requires about 4.75 times the throughput of this trial. The database setup, synthetic generator and upstream replica load are outside the cut clock. The separate 42.532 s preparation measurement starts inside the capacity wrapper after database restoration. Installer and post-return audit time are also outside the reported acquisition. An actual end-to-end run must include required upstream work and all downstream steps.

## What was retrieved

The baseline lead was 30 days, the horizon 120 days and the seed 2601027. All modeled shortages had synthetic eTRAC dates. Each of the 50 aircraft has 4,500 potential baseline jobs and 3,000 possible repairs. The 1, 1, 4, 4 rework weighting puts 80% of potential repairs at positions 2 and 3, starting at CS722. This distribution is an assumption.

| Inventory at the cut | Count |
| --- | ---: |
| Released baseline jobs | 189,000 |
| Written rework jobs | 15,675 |
| **All released jobs** | **204,675** |
| Included above, already at station load | 62,925 |
| Included above, awaiting station load | 141,750 |
| Unreleased baseline jobs, outside the cut | 36,000 |
| Unwritten hypothetical repairs, outside the cut | 134,325 |
| Phase records | 445,949 |
| Dependency edges | 930,452 |
| Part shortage records | 28,867 |
| Rostered people / virtual support | 2,886 / 90 |

Only the released work entered the scheduling input. A loaded station does not imply part, crew or predecessor readiness. A complete input includes future station releases and holds. The earlier planning study with 214,697 jobs used a different repair profile.

## Where the time went

| Disjoint interval | Seconds |
| --- | ---: |
| Source capture | 49.599 |
| Source readback | 16.179 |
| Admission | 128.157 |
| Build snapshot | 71.646 |
| Prepare reporting rows | 65.422 |
| Complete source, including readiness gaps | 92.122 |
| Store snapshot, including projections | 590.023 |
| Verify stored data | 114.350 |
| Worker startup, control and other time outside stage timers | 12.755 |
| **Cut through worker return** | **1,140.253** |

The first six stages alone took 423.125 seconds. Inside completion, 207 readiness batches containing 1,032,752 rows took 91.475 seconds. Inside snapshot storage, 400 batches of 2,577,859 reporting rows took 508.535 seconds. SQL calls accounted for 479.407 seconds of that interval, including transport, database work and waiting. The following breakdown uses nested timers. Do not add these numbers to the totals above.

| Projection | Rows | Batch elapsed seconds | Inside SQL calls, seconds |
| --- | ---: | ---: | ---: |
| Dependency edges | 930,452 | 197.941 | 194.779 |
| Phases | 445,949 | 76.279 | 74.200 |
| Jobs | 204,675 | 74.747 | 61.183 |
| Pool membership | 358,112 | 67.535 | 63.496 |
| Role demand | 241,274 | 41.532 | 39.795 |
| Job requirements | 204,675 | 21.243 | 20.414 |

Even removing the entire cost of writing both gaps and projections would leave about 540.243 seconds on this accounting. That is a lower-bound exercise with everything else fixed. It would still exceed the input allocation. Any replacement must retain every row and evidence check. Next test a prepared, verified input between shifts, updated from source changes and reconciled to a complete cut, with a full rebuild on discrepancies. In parallel measure the indexed storage of repeated edge and crew identifiers. Keep the current representation available as the parity reference.

## What the result proves

The [same SQL study driver](README.md) checks the 35 reporting table counts against stored evidence, the source head and committed step receipt. It also reconciles per-table worker acknowledgements, storage progress and actual SQL row counts. It repeats the audit after a no-op submission of the same request. The worker checked the stored projections against the manifest. The later archive tests recompute the release inventory, timing, page and transfer totals. A replay of a completed request does not exercise a worker crash. See [the smaller rollback test](../recovery_next/README.md) for that separate scenario.

Across 607 insert batches, 1,648,619,610 JSON bytes were submitted. The separate 193,915,129-byte snapshot used 185 upload blocks. The optional protocol-3 Rust extension reported 31 native encodes, 31 restores and 4,311,838 entries checked by its fragment reader. The ordinary source policy remains unchanged.

The worker peaked at 3,479 MiB RSS. The 36 measured tables used 406,246 pages, or 3,173.8 MiB including indexes. On 275 acquisition samples plus the before/after observations, allocated data reached 3,720 MiB, log 328 MiB and tempdb 1,392 MiB. Maximum combined allocation was 5,440 MiB. Sampled free space stayed above 8.32 GiB. File allocation, worker memory and page counts measure different things. Some short offline scoring, browser and regression checks also ran on the shared host. The comparison with previous attempts cannot isolate an effect of compression or recovery alone. See [matched five-aircraft measurements](README.md) for the storage tradeoff.

## Reproduce

Use a Linux host with procfs, Docker, free loopback port 16393, the locked Python dependencies and the [protocol-3 trial extension](../../../docs/execution/NATIVE_DECISION.md#reproduction). This run used SQL Server 2022 Developer 16.0.4335.5, a 4,096 MiB server memory setting, 16 GiB host RAM and four vCPUs. The runner starts a new disposable instance, installs and verifies the schema, then restores the clean baseline before each acquisition. Allow at least 12 GiB free **after** preparing the full replica, plus additional space for installation and the pilot.

```bash
out=$(mktemp -d)
REHEARSAL_SQL_MB=4096 bash evidence/30/storage_sql/series.sh "$out" --capacity
python -m pytest -q evidence/30/storage_sql
```

The one-line pilot took 41.635 seconds. The restricted worker receives only its dedicated login on stdin. The source lease extension applies only to the synthetic diagnostic. The replay uses the original worker. Free space is checked on observed worker peaks, typically about once per second with a 3 GiB abort threshold. The monitoring SQL connection uses a 30-second read timeout. Missing samples or delayed observations can miss short-lived pressure. Use a dedicated volume with sufficient headroom. Neither the longer lease nor the diagnostic sampling is a production recommendation.
