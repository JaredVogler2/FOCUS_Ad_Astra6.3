# SQL Server page compression during synthetic source acquisition

The five-aircraft PAGE run used **35,002 fewer 8 KiB pages** across the measured tables and their indexes, saving 273.453125 MiB (42.6%). Acquisition took 8.400 seconds longer (+7.2%). The worker reached the same 777 MiB peak RSS in both runs. PAGE is worth testing where disk space limits the run. These observations give no evidence of faster ingestion or lower Python memory demand. The experiment preserved field lengths, values, keys, permissions and logical checks. It changes no production settings.

A separate [50-aircraft acquisition](CAPACITY.md) used the same storage settings as the compressed arm and a longer diagnostic lease. It verified 204,675 jobs in 1,140.253 seconds. The results below compare the smaller acquisitions under their ordinary lease.

## Workload and measurements

Each column is one observation in execution order. The one-aircraft run was a pilot. Only the two five-aircraft runs share both a fleet size and an application source hash.

| Measurement | [1 PAGE](small.json) | [5 NONE](plain.json) | [5 PAGE](compressed.json) |
|---|---:|---:|---:|
| Acquisition, seconds | 44.303 | 116.600 | 125.000 |
| Snapshot storage, seconds | 23.559 | 52.682 | 61.447 |
| ↳ Projection writes inside storage, seconds | 16.106 | 42.662 | 51.815 |
| Readiness gap inserts inside completion, seconds | 4.529 | 6.504 | 10.578 |
| Verification stage, seconds | 3.319 | 13.414 | 11.534 |
| Source worker peak RSS, MiB | 575 | 777 | 777 |
| Lifetime fixture jobs | 7,500 | 37,500 | 37,500 |
| Released jobs, all open | 4,688 | 21,376 | 21,376 |
| Released baseline / rework | 4,500 / 188 | 18,000 / 3,376 | 18,000 / 3,376 |
| Station loaded / awaiting load | 1,313 / 3,375 | 10,126 / 11,250 | 10,126 / 11,250 |
| Phases / edges | 10,248 / 22,004 | 46,465 / 93,970 | 46,465 / 93,970 |
| Roster / virtual people | 102 / 90 | 297 / 90 | 297 / 90 |
| Rows in 35 snapshot projections / batches | 78,956 / 38 | 280,140 / 65 | 280,140 / 65 |
| Readiness gap rows / batches | 30,732 / 7 | 118,132 / 24 | 118,132 / 24 |
| Combined rows / batches | 109,688 / 45 | 398,272 / 89 | 398,272 / 89 |
| JSON batch bytes | 46,153,742 | 178,120,191 | 178,120,191 |
| Separate compressed snapshot bytes / blocks | 12,134,052 / 12 | 24,454,368 / 24 | 24,453,712 / 24 |

Seed 2601027 uses the staggered released-only fixture with complete eTRAC dates, a 30-calendar-day baseline lead and the earlier rework profile (`cs722=false`). The [release window](../../../focus/simulation/release_window.py) independently reconstructs the expected counts. The two five-aircraft arms each exclude 4,500 unreleased baseline and 11,624 unwritten rework jobs. Jobs awaiting station load are visible in the inventory and remain subject to their earliest start.

[The driver](compare.py) starts its monotonic timer immediately before invoking the restricted source worker. It includes process startup, SQL capture and journal readback, admission, snapshot and projection construction, completion, storage, verification and worker return. Stage timings are nested and exclude some overhead. Installation, restore, index preparation, fixture seeding, subsequent audit, replay and final page measurement fall outside this interval. The worker has a 1,800-second timeout. These three records contain no fleet schedule, constraint validation of a plan, publication, dashboard timing or production data. They cannot establish a 50-aircraft shift deadline.

## Storage accounting

| Pages or MiB as indicated | 1 PAGE | 5 NONE | 5 PAGE |
|---|---:|---:|---:|
| Used pages, all indexes | 13,036 | 82,196 | 47,194 |
| ↳ Clustered pages | 7,150 | 45,279 | 28,428 |
| Reserved pages, all indexes | 13,349 | 82,501 | 47,501 |
| Used MiB | 101.84375 | 642.15625 | 368.703125 |
| SnapshotEdge used pages | 4,315 | 28,809 | 19,056 |
| SnapshotPoolMember used pages | 3,713 | 12,946 | 7,241 |
| SnapshotPhase used pages | 1,978 | 12,691 | 8,474 |
| SnapshotJob used pages | 1,289 | 9,006 | 5,579 |
| ReadinessGap used pages | 445 | 7,806 | 1,724 |
| Samples during acquisition | 11 | 29 | 31 |
| Maximum database data file allocation, MiB | 200 | 776 | 456 |
| Maximum log file allocation, MiB | 328 | 328 | 328 |
| Maximum observed log use, MiB | 233.40234375 | 220.4375 | 184.8046875 |
| tempdb initial / maximum allocation, MiB | 48 / 48 | 48 / 368 | 368 / 368 |
| Maximum concurrent data + log + tempdb allocation, MiB | 576 | 1,472 | 1,152 |

After replay, the driver joins SQL Server partition statistics to partition metadata for all 36 tables, verifies the requested compression on each index and counts rows once from each clustered index. There are 77 index partitions including those of empty tables. Used and reserved pages are separate totals. Table subtotals include secondary indexes.

File maxima include the before and after observations plus samples taken at least four seconds apart. Data allocation covers the entire database. Log use already fits inside its allocation. The shared instance retained tempdb allocation across database restores. The observer issues checkpoints, which can affect timing and log reuse. Sampling can miss brief peaks. The free-space guard checks the temporary directory's filesystem against 3 GiB and cannot bound Docker storage on another volume. Worker RSS excludes SQL Server and the parent. The shared host, fixed run order, cache effects and single samples limit causal conclusions.

## Verification and time

Each trial has a fresh scope. The driver checks the completed version-one source head against the scope, stored request, step receipt hash, run and snapshot identities, census, master task count and projection manifest. It compares every projected count with the stored counts and all insert counts with the final physical row counts. The worker verifies typed projections during acquisition. Both five-aircraft arms report equal per-table row counts, batch counts and JSON byte counts. The distinct scoped receipts and snapshot hashes preclude inferring byte equality from those totals.

The binary source validator reconciles batches, rows, payload bytes and snapshot upload blocks. Both five-aircraft runs report 2,430 native fragment groups with 489,650 entries and 323,311,403 bytes checked. The smaller pilot has no fragment groups. Replaying the same pipeline ID and request digest returned empty data and zero inserts. Repeating the audit and comparing all pipeline steps found no change, with one attempt recorded. This checks a completed request replay. Crash recovery needs separate evidence.

The synthetic cut is 2026-10-26 09:40 UTC. First pull and the before/after claim bounds use elapsed monotonic time added to that cut. The recorded step start on 2026-12-14 uses SQL Server UTC. Subtracting the synthetic cut from a real timestamp would give a spurious duration.

## Reproduce

The recorded setup used SQL Server 2022 Developer 16.0.4335.5 with a 4,096 MiB server memory setting, SIMPLE recovery and accelerated database recovery enabled in every arm. The Linux host reported four vCPUs, Xeon Platinum 8573C, 16 GiB RAM, Python 3.12.14 and pymssql 2.4.7. All three records identify a dirty working tree based on `5d2f9f9` and retain driver and source digests. The pilot predates the change to propagate observer failures from `_child`. The five-aircraft arms share source digest `64b2c15ef203a3d7e86a8bf5834ee52d8013337ea9b8e10a4ea39c3b69650918`.

From the project root use an environment with the project dependencies and [matching protocol-3 native wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) including the fragment verifier. The [series script](series.sh) needs local Docker access and a free loopback port 16393. It runs the SQL verification suite in its own disposable instance, restores the clean installed database before each trial and removes the container on exit. The image tag can change, so compare the recorded server version before interpreting a rerun.

```bash
out=$(mktemp -d)
PATH="$PWD/.venv/bin:$PATH" REHEARSAL_SQL_MB=4096 bash evidence/30/storage_sql/series.sh "$out"
```

Check the archived records offline with `.venv/bin/python -m pytest -q evidence/30/storage_sql/test_storage.py`. The tests check cross-record consistency, expected release counts, clock bounds, insert and binary transfer accounting, replay evidence and the reported measurements. The numeric assertions describe these archived observations only. An offline check cannot repeat the SQL audit or reconstruct source bytes from the retained hashes.
