# SQL storage and recovery checks

## What the measurements cover

All records are synthetic. These runs use Python 3.12, JSON, pymssql 2.4.7 and local SQL Server 2022 Developer. The application targets one plan ready at shift start in 900 seconds from the earlier of the first pull and the cut. **The end-to-end time is unknown.** The storage trial generates seven related projections, writes them, reads them back and checks every field with deterministic hashes. Neither a live data pull nor planning, validation, signing or display runs in that clock.

| 50 aircraft, 2,801,050 projected rows | Earlier JSON | Shared snapshot ID and compressed JSON |
| --- | ---: | ---: |
| Generate and hash | 31.08 s | 29.08 s |
| Write, including encoding | 259.81 s | 266.53 s |
| Of which driver and database calls | 241.07 s | 240.10 s |
| Read and verify | 57.94 s | 54.84 s |
| Total before rollback, including overhead | 350.37 s | 351.87 s |
| Write time above the entire 240 s acquisition allowance | 19.81 s | 26.53 s |

The compressed trial sent 433.83 MB of bound data. The previous uncompressed JSON was 1,202.54 MB. The input included 375,000 jobs, 672,000 phases and 1,496,000 dependency links. Dependency writes took 138.3 seconds and phase writes 70.0 seconds. The writer logged 7.11 GB, consumed 207.5 CPU seconds and waited 17.0 seconds for synchronous statistics updates during generation and writes. The data file grew by 6.04 GB and the log file by 11.01 GB in that interval. File counters include background activity. Differences in server state, schema metadata, instrumentation and other local work limit timing comparisons. Both 50-aircraft trials used a 10 GiB engine limit. A rehearsal uses a single transaction and discards the rows. Real commit and restart costs at this volume remain unmeasured.

[Previous result](sql-50.json) · [New SQL profile](sql-50-compact.json) · [Independent generation](offline-50-compact.json) · [Comparison](compare-50-compact.json)

## Transport and publication

In the [two-pass test](transport-comparison.jsonl) the shared-ID compressed path inserted 23,727 and 23,780 job dispositions per second. The original path inserted 19,453 and 20,258. In the [separate profile](transport-profile.jsonl) the fastest variant reached **24,847 rows/s**. The engineering target is 50,000. Every variant used the signer role, retained indexes and constraints, verified 100,000 records including Unicode and microsecond timestamps, and rolled back to zero. This exercise does not measure schedule quality or operational acceptance.

Keep bulk writes at 10,000 rows or fewer per batch. Measure preallocated files and ordered dependency loading on the target runner. A new version may be made current only after its complete read model, exact readback and authorization are established. Independently committing chunks to an already visible plan would expose partial work.

## Persistence boundary

- The [typed interfaces](../../focus/data/repositories.py) share one explicitly selected store. Fixture transactions write immutable revisions, sync them, then atomically replace a scoped pointer. Process termination tests cover both sides of replacement. A crash can leave unreferenced files. Use this store for local tests. It rewrites a scope document on each commit.
- The fixture web host uses a directory per scenario. The app cannot label a stored projection verified until it can check a signature. A failed SQL operation cannot fall back to a file. Live SQL access stays disabled pending workplace TLS and principal checks.
- Claims are versioned. An expired lease can be reclaimed. A stale owner cannot finalize it. A terminal failure blocks pending steps that require it. Completion and outbox records share a transaction. SQL procedures check the owning role. The durable repository tests use an isolated database owner for setup and cross-family scenarios. Separate role tests impersonate restricted accounts.
- Plan and source heads, delivery receipts, observation receipts and evaluation revisions have replay and rejection cases. The tests use synthetic candidate bytes, evidence and signature placeholders. The validator, cryptographic signer, dispatch authorization, source observers and scoring formula belong to later stages.

## Reproduce

Run from the application root in the environment described in the [setup guide](../../README.md). The SQL harness expects a local Docker engine with a cached SQL Server 2022 image, a free loopback port 16393 and enough disk for a large transaction. It starts a new server with an ephemeral password and removes the container on exit. Use the small trial in ordinary verification.

~~~sh
python tools/schema_tool.py generate --check --strict
python -m pytest -q tests
bash tools/rehearse_sql.sh 1 > /tmp/sql-1.json
python -m evidence.04.rehearse --aircraft 1 > /tmp/offline-1.json
python -m evidence.04.compare_rehearsals /tmp/offline-1.json /tmp/sql-1.json
~~~

For the large storage test, use a runner with at least 16 GiB of memory and ample temporary disk. Retain the receipt only after a successful comparison and zero rows following rollback.

~~~sh
REHEARSAL_SQL_MB=10240 bash tools/rehearse_sql.sh 50 > /tmp/sql-50.json
python -m evidence.04.rehearse --aircraft 50 > /tmp/offline-50.json
python -m evidence.04.compare_rehearsals /tmp/offline-50.json /tmp/sql-50.json
~~~

The GitHub SQL job calls the same harness. The optional GitLab job requires a dedicated protected shell runner tagged `focus-synthetic-sql`, a protected ref and `FOCUS_SQL_VERIFY_RUNNER=enabled`. No hosted run, production install, workplace access or dispatch authorization is claimed.
