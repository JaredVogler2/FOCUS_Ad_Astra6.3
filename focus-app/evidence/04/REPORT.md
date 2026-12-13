# Stage 04 · SQL persistence

**Fixture verified on 2026-12-13.** [Measured limits, roles and reproduction](PERSISTENCE.md) · [SQL checks and role probes](sql-gate.txt) · [Migration replay](migration-replay.jsonl) · [Python suite](test-suite.txt) · [Hashes](SHA256SUMS)

The current application schema uses 155 managed tables and 150 programmed objects. All 12 SQL smoke scripts and 147 tests in the paired repository job passed locally. The application copy applies reviewed corrections for signer recovery and role-based worker control. The packaged migration creates no source replica. The 857 offline tests include crash recovery for the file store. The [scripted migration exercise](migration_replay.py) used a separate SQL Server database with synthetic source tables. An interrupted install left no managed objects. The replay refused unconfirmed writes, detected an added column, preserved seeded data and made no changes on an identical retry.

Earlier checks caught incomplete datetime literals and a stale catalog after worker procedure edits. The final pinned catalog and independent SQLCMD and pymssql installations agreed. Role probes exercise SQL permissions separately from the broad setup principal used for cross-family tests. No hosted CI or live SQL permissions were tested.

The earlier 50-aircraft transfer timeout, missed 50,000 rows/s write target and acquisition time overrun remain visible in [the register](../../docs/execution/STATUS.json). Functional SQL persistence and recovery passed. Performance readiness remains open. The large profile used the same tables and indexes with a preceding revision of the worker procedures. The final gate replayed all application objects and ran the small storage fixture. This stage has no complete source pull, fleet schedule, independent plan validator or signed operational display.

## Archived SQL transfer experiment, 2026-12-12

**Stage 04 is in progress.** The application can encode, bind and insert batches through Python on a disposable SQL Server. The fixture web app still uses an in-memory store. A company source pull, executable schedule and usable display have no measured end-to-end time yet.

The [candidate test](ASSIGNMENTS.md) reads back synthetic crew assignments and cost decisions under restricted SQL roles. The [subsequent rehearsal](REHEARSAL.md) adds multi-table SQL measurements, role checks and two synthetic intraday feeds.

## What the experiment measured

The [probe](check_bulk.py) generates 100,000 synthetic job dispositions across 50 line numbers. Each row has nine columns. It uses the installed `focus.PlanJobDisposition` table with its real indexes, foreign key and check constraints. The synthetic plan from SQL smoke test 02 supplies the parent. No constraint was disabled. The operator session sets up a temporary user and executes inserts under `focus_signer` without db_owner. The operator reads every field back, compares in job ID order, rolls the transaction back, and verifies that no probe rows remain. The synthetic parent comes from a disposable fixture. No production publication occurs.

The [three instrumented trials](batches.jsonl) each transferred about 22.8 MB of JSON. The write clock includes generating rows, type checks, JSON encoding and DB-API calls. The last column includes fetching and checking all fields after reverting from the insert role. It excludes setup, commit, rollback and UI latency. All three reads matched all rows. The ordered IDs had the same digest. SQL also returned the original canonical bytes through both gzip and base64.

| Rows per batch | Batches | Python preparation | DB-API calls | Total write | Write rows/s | Read and verify |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 100 | 0.604 s | 5.531 s | 6.134 s | 16,302 | 1.592 s |
| 5,000 | 20 | 0.546 s | 4.787 s | 5.333 s | 18,751 | 1.511 s |
| 10,000 | 10 | 0.495 s | 3.630 s | 4.125 s | 24,242 | 1.497 s |

The fastest write fell below the engineering target of 50,000 rows/s. About 88% of its elapsed time was in driver calls, including parameter handling, transport, SQL parsing, constraints, indexing and logging. This measurement cannot isolate those costs. An [earlier baseline](json-5000.json) at 5,000 rows took 4.849 seconds. Each instrumented size ran once in ascending order. Cache state and concurrent work differed. Keep the batch size configurable and repeat with production-shaped projections on the target runner before selecting a default. The current default is 5,000 rows with a separate 4 MiB cap.

## Environment and reproduction

- Linux x86-64, AMD EPYC 9V74, 4 vCPU quota, 16 GiB cgroup limit. SQL Server 2022 Developer 16.0.4335.5 on loopback, 4,096 MB engine limit, CPython 3.12.14, `pymssql` 2.4.7, FreeTDS 1.5.22. This synthetic transfer has no policy, solver, decision digest or scheduling result.
- Run the [isolated GitHub SQL job](../../.github/workflows/ci.yml) on a fresh disposable container. Its script installs the copied schema and tests, then runs `python -m evidence.04.check_bulk`. To reproduce the three sizes on the same fixture append `--batch-rows 1000`, `--batch-rows 5000` or `--batch-rows 10000`. Only the disposable environment can opt in to trusting its self-signed certificate. Never run the reset harness against shared data.
- The first attempt without a parent plan failed with SQL 547. The next used the publication fixture and verified rollback but could not emit the raw server version as JSON. Converting the SQL variant to varchar fixed the report. The linked runs completed after both fixes.
- [12 schema smoke tests](sql-smoke.txt), [115 SQL helper tests](driver-tests.txt), [624 total Python tests](all-tests.txt) and the [import check](imports.json) passed locally. Only synthetic fixtures were used.

## Open work

The adapter checks a closed list of objects and columns. The JSON writer targets application tables only and requires an active transaction. The caller must read back and commit or roll back the whole operation. No direct write to company source or landing tables is exposed. Non-ASCII text requires Unicode columns until a target code page is verified.

Live `pymssql` is disabled in this build. Its encryption setting alone cannot establish whether the driver trusts the right server. A controlled FreeTDS profile with CA and hostname checks, including failure tests, is needed on the intended runner. The optional ODBC path has connection mocks only. Teradata was imported without a source connection. The GitLab file runs verification and driver checks only. Real migrations, resolution of the signer grant discrepancies, paired durable repositories, full publication, and the timing objective remain outstanding.
