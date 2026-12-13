# Synthetic SQL rehearsal • 12 December 2026

**The 50-aircraft test of seven SQL tables took 350.4 seconds to generate, write and verify on one local host.** The 240-second acquisition and admission budget must also cover data capture and business checks. Writes alone consumed 259.8 seconds here. Phase and dependency tables accounted for 78.3% of the write time. The 15-minute pull-to-display goal remains unproven. There was no source extraction, scheduler, independent plan validator, signer, dashboard rendering or durable commit in the timed path.

## Measurements

The [development guide](../../docs/execution/SYNTHETIC_DEVELOPMENT.md) includes the commands. The scripts used for the final measurements are recorded in local commit `5a4e1ce`. [37 tests](rehearsal-tests.txt) cover the rehearsal, including incomplete replay, protected fields, mismatched digests, unknown inputs and SQL isolation. The [full application test run](rehearsal-all-tests.txt) and all 12 SQL smoke scripts passed locally. Hosted CI was not run on these changes.

| Snapshot table | Verified rows | Batches | Write (s) | Of which DB calls (s) | Read and check (s) |
| --- | ---: | ---: | ---: | ---: | ---: |
| Edge | 1,496,000 | 200 | 125.94 | 115.99 | 32.16 |
| Phase | 672,000 | 100 | 77.44 | 73.33 | 11.38 |
| Job | 375,000 | 50 | 38.44 | 35.44 | 9.76 |
| ReworkLink | 150,000 | 50 | 7.20 | 6.39 | 2.51 |
| PartShortage | 54,000 | 50 | 5.67 | 5.26 | 1.02 |
| ReleaseMilestone | 54,000 | 50 | 4.60 | 4.16 | 1.10 |
| Aircraft | 50 | 50 | 0.53 | 0.49 | 0.01 |
| **Total** | **2,801,050** | **550** | **259.81** | **241.07** | **57.94** |

- The 350.37 s total includes 31.08 s generating and hashing the expected rows and 1.55 s of header and loop overhead. The write column includes Python type validation, encoding, parameter binding and insertion. Database calls consumed 92.8% of write time. This includes the driver, transport, SQL, indexes and log. A profile on the target server is necessary to separate them.
- [One aircraft](sql-1-previous.json) took 5.74 s before rollback. At 50, the measured time was 61.0 times that of one. The timings do not establish a scaling law. The [five-aircraft check](sql-5.json) took 31.10 seconds for 280,105 rows. Each run used a fresh container. The one- and five-aircraft controls used a 4 GiB SQL limit, the final large trial used 10 GiB. These are different test conditions. [Generating the 50-aircraft rows without SQL](offline-50.json) took 36.09 s in a separate process. The [comparison](compare_rehearsals.py) matched every table, field list, count and digest to the [SQL run](sql-50.json).
- One transaction contained all 50 aircraft, as required by [stage 06 rule 15](../../../prompts/06_SOURCE_RUNS_AND_SNAPSHOTS.md#L125). Its rollback took 139.63 s **after** successful readback. All probe rows, snapshot header and temporary principals were absent afterward. A real commit, recovery from actual interruption and repeatable performance remain to be tested.
- Synthetic data only. SQL Server 2022 Developer 16.0.4335.5 on loopback, 10,240 MiB database engine limit on the final 50-aircraft run, AMD EPYC 9V74, 4 vCPU quota, 16 GiB cgroup, Linux x86-64. CPython 3.12.14, pymssql 2.4.7, no ODBC application driver. Peak Python process RSS was 99.4 MiB. The server used separate memory. Elapsed times use a monotonic clock. Per-batch caps were 10,000 rows and 4 MiB, with a total of 1,202,539,578 bytes of ASCII JSON before driver escaping.
- These are single local trials per configuration. [Stage 30](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md) requires broader measurements. These times cannot predict the workplace runner or be added to an assumed scheduling time to claim a total.

## First trial and recovery

The [first 50-aircraft run](rollback-timeout.txt) used a 4 GiB database limit after a one-aircraft check. All seven readbacks matched, then the **test failed** when the client timed out after 600 s of rollback. The server was still undoing the transaction at 609 s. A fresh connection confirmed zero test rows and no temporary principal after cleanup. Allocations during rollback included 5,704 MiB of data and 10,504 MiB of log. The client exited before recording the detailed JSON, so no stage-level timing is claimed for this trial.

The harness now emits a provisional timing record to stderr before rollback and permits 1,800 s for the disposable SQL client. The 15-minute engineering goal and existing 20-minute pre-shift rule are unchanged. A provisional record cannot pass the final comparison. The repeat used a fresh server and a larger memory limit, with identical row definitions, transaction boundaries and checks. Do not attribute any change in speed to one variable without controlled repeats.

## What is represented

The [generator](projections.py) emits one line at a time with shared team labels, 4,500 baseline jobs and 3,000 rework jobs. Of the latter, 900 are open. The 50-line census contains 270,000 open jobs and 105,000 completed anchors. There are 54,000 synthetic part holds. Known foreign keys, check constraints and indexes stay enabled. Each line has 22,000 template links plus internal, rework and part links. The complete set is deliberately wider than the approximate link count in the floor simulation.

The test starts with the fields that will be written to SQL. The receipt lists the included columns. The small header stores the experiment settings and points to the synthetic source run and placeholder policy in the SQL smoke tests. Its digest covers those settings. Separate ordered hashes verify the projected columns, including nulls, text and UTC timestamps per line. A restricted `focus_source_worker` principal wrote and read the rows inside the same transaction. No production snapshot was constructed. This workload omits calendars, crew availability, business eligibility and cost decisions. Every tenth open job has final QA and every fifth has a parts hold, so these QA samples also have a hold. The distribution cannot validate scheduling or staffing.

## Permissions and shift replay

- [Role test](check_roles.py) checked 912 generated grants against SQL metadata. It exercised 1,117 positive and negative permission probes for each of 12 roles and a combined web identity, then executed both approval procedures as the web identity. Both were denied with SQL error 229. No permanent grants were modified. The first metadata comparison exposed different system collations. The test now explicitly uses the database collation.
- Two reviewed signer issues remain. [P04-12](../../docs/execution/spec_conflicts/detail/P04.md#p04-12) allows the signer to execute the stager's readback procedure. [Q03-04](../../docs/execution/spec_conflicts/detail/Q03.md#q03-04) denies it direct SELECT on the seven read-model and manifest tables needed to resume publication. The check confirms the existing YAML and reports both policy gaps separately.
- [Shift replay](shift_replay.py) uses a different, one-job published test plan supplied by SQL smoke test 02. It exercises one event feed and one inspection snapshot feed as the synthetic producer and evaluator in a single rolled-back transaction. See the [replay result](shift-replay.json). A start at 10:37 appeared after the 10:40 report. Resuming from certified coverage at 10:30 recovered it. A maximum-timestamp cursor would have missed it. Repeated deliveries added zero duplicate events. Both completion revisions survived. Hold counts went 0 → 1 → 0 and the plan, goal and original 200 standard person-minutes stayed fixed. Without observing the middle snapshot or retaining history, that hold would be invisible. This is a storage regression, with no official score or live observer.

## Next experiments

1. Pre-size the disposable data and log files, repeat with the same digests, and collect server waits, file growth, page splits and log flushes. Compare the highest-cost tables first. Compare current line-at-a-time batches to a bounded merge in clustered-key order. Keep each constraint and every field.
2. Test an actual commit and restart with idempotent replay. Keep partial rows invisible and advance the current pointer last. Time a failed run separately. Never relax validation to meet a time target.
3. Finish migration guards, durable repositories and discovery before the six-aircraft source fixture. Run the [development sequence and commands](../../docs/execution/SYNTHETIC_DEVELOPMENT.md). Keep the full-scale pipeline benchmark and the workplace shadow trial separate.
