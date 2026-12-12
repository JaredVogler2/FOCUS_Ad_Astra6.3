# Stage 01 verification, 2026-12-12

CPython 3.12.14 on Linux. Fixture verified. No production gate has closed.

The [stage register](../../docs/execution/STATUS.json) records changes, interfaces, case results, commands and exits. The [build plan](../../docs/execution/BUILD_PLAN.md) lists the owners of later gates. The [manifest](../../docs/execution/ROOTS.md) records the 86 unchanged inputs, hashes and installed versions. The sole new file outside `focus-app` is the parent GitHub Actions workflow authorized under A-05.

## Observed results

- Installed `.[verify,dev]` against the lock. [Verification commands](checks.json) exited 0. [231 tests passed](unit.txt), including CLI failure and privacy checks. [Preflight](preflight.json) reports the expected temporary fixture secret warning. [Init](init.json) and [status](status.json) capture the register immediately before promotion. Both left existing execution files byte-identical.
- A02 and A72 groundwork passed. [Import checks](imports.json) cover the CLI, package and WSGI entry point. X-MOD-14 keeps HTTP at 503 until stage 03. No host was started.
- A144 passed. Tested each of 288 registry entries, removal of each required key, reference-only edits, type and authority errors, and grading independence. The worker limit has one consumer. The other 287 consumer checks await implementation. C44 groundwork exposes 24 distinct decisions, 11 blocking executable plans and 13 informational.
- [Local Python worker](python-job.json) verified 5,000 synthetic JSON rows through the pinned `pymssql`, with SELECT and INSERT only, and left zero rows after rollback. Teradata was imported only. [All 12 SQL smoke scripts](sql-smoke.txt) passed on a disposable SQL Server 2022 via the separate installer test harness. The instance was stopped. No workplace data or access was involved.
- [Budget report](budget.json) shows 900 seconds through validation, then 180 more through acceptance before display. The engineering checker returns unknown without a trace. Tests use synthetic clock boundaries and disqualify failed validation, skipped checks and omitted aircraft. No performance or publication result has been measured.

## Independent bundle hashes

The hexadecimal part of each ID is the full merged content SHA-256 per A-04. Semantic hashes exclude revision and reference-only edits. WB-01 keeps the two cost-of-delay values in policy. WB-34 preserves the fixture status of `gridiron.enabled` pending OD-20. See [decisions](../../docs/execution/DECISIONS.md).

| Bundle | Content ID | Semantic SHA-256 |
| --- | --- | --- |
| [rebuild-v1](planning.json) | `POL-634ab2085b8a6b9d0789d415608a3f44411ac2102d6d4aadcb9b70cb51dec39b` | `e42ab345504e1261eb91a795a66f280fb357346f02d8f6c7972fc517276dc39a` |
| [grading-demo-v1](grading.json) | `POL-0b93e7fa23f05a12534e5b3842e8d21719620c9652b2857dad4fbefb5a556aa1` | `1b2ce888928370c11f77ff38d0bd8b8dec687a4612db2be098ab265707b85789` |
| [gridiron-v1](gridiron.json) | `POL-756b36467b6268ed93259c3313646fa43dbb27c8b0699a748a3c8574fdeebc78` | `5054d8561e557e188e58f3cf02ed59baabb5c3173b4b453f9bd39d2766118f92` |
