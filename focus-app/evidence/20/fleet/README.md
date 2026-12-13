# One pre-shift cycle for 50 synthetic aircraft

The first SQL run took **44.269 seconds** from the cut to verification of the executable read model. Both that plan and the conditional forecast were verified by **76.007 seconds**. A second run with a fresh database, process and scope reproduced the decisions in **67.410** and **112.025 seconds**, respectively.

**The 15-minute target remains unverified.** These runs cover 800 jobs. The intended production workload spans roughly 325,000 to 375,000 jobs. The trials stop before a user opens the plan. Every report records `AUTHORIZED_DISPLAY_UNOBSERVED` and leaves `within_target` unknown.

## Measurements

The first five rows are cumulative wall seconds from immediately before creating the request. Each run had a fresh journal or database. A separate replay sent the same key through all twelve steps and checked that stored receipts, attempts, status and both accepted publications stayed unchanged.

| Measurement | [Fixture](fixture.json) | [SQL](sql.json) | [New SQL run](repeat.json) |
|---|---:|---:|---:|
| Admission | 8.361 | 13.853 | 15.899 |
| Executable signed and finalized | 41.518 | 43.293 | 66.459 |
| Executable projection verified | 41.762 | 44.269 | 67.410 |
| Forecast projection verified | 88.247 | 76.007 | 112.025 |
| All steps including retention | 89.777 | 76.675 | 112.543 |
| Same-key replay, seconds | 0.347 | 1.976 | 1.911 |
| Python peak resident memory through audit, MiB | 208.2 | 168.2 | 184.0 |
| Excluded source setup, seconds | 0.246 | 7.775 | 9.362 |

The harness uses a monotonic clock. Timed work includes source queries and retrieval, admission, scheduling, validation, publication and verification of the stored projections. Source setup covers synthetic input generation, plus replica population, role setup and rate activation for SQL. Database installation, interpreter startup, the extra receipt audit and real upstream extraction are outside the timed cycle. The memory figures exclude SQL Server and other processes.

The simulated clock starts at the October 26, 2026 cut at 05:40 Eastern, twenty minutes before the shift. It advances with elapsed wall time. The SQL server records its own December UTC timestamps for source reads and step starts. The first archived SQL report calculated an invalid overhead of 4,147,413.589201 seconds by subtracting timestamps from different clocks. The repeat used corrected reporting and flagged `ACQUISITION_CLOCK_MISMATCH`, leaving overhead unknown. Use `cold.steps.*.cumulative_ms` for timing. Neither the synthetic finalize timestamp nor the field `plan_and_dashboard_ready_utc` establishes when a user saw the plan.

## What the trials check

[The runner](trial.py) generates the [first shift from Stage 17](../../17/fleet/README.md). Each aircraft has twelve baseline jobs and four rework jobs across four positions with four workdays per position. The input includes a dated part receipt, a released hold and a second-shift availability floor for 50 inspection jobs. The planner uses roster assumptions without a daily attendance list. Both purposes use automatic mode, a full solve, no improvement moves and the optional solver disabled.

Each plan has 1,416 assignment segments, 1,987 crew seats, 3,303 duties, 800 job dispositions and 50 aircraft outcomes. All 800 jobs were scheduled on the executable plan. The forecast marks all 800 conditional. The executable froze seven team goals with 121 earning units. The forecast recorded 50 delivery observations.

Each candidate passed 15 required groups. Serialized, detached and staged readback validations each covered 16 groups including artifact integrity. All returned zero violations and zero required skips. No prior commitments existed at this first cut. No tooling feed exercised tool overlap. See [Stage 19](../../19/fleet/README.md) for a later cut with an incumbent.

The SQL setup uses separate database principals for each role and a scoped source reader. Nine optional empty SQL feeds lacked upstream certification, including attendance. Fixture files certified these same feeds empty. All three runs retain 49 calendars ending before their delivery due dates, 50 assumed planning terms and ten model-average prices. These synthetic inputs cannot establish live readiness.

[The offline audit](audit.py) checks distinct SQL identities, coverage and counts, the disclosures for empty datasets, matching decisions for each purpose, and equality of the recorded manifest and recomputed projection hash. The engine's [decision digest](../../../focus/engine/projections.py) covers crew, timing, duties, dispositions, aircraft completion and cost. The audit uses stored receipts and does not rerun the validators or verify signatures.

The executable digest also matches the [Stage 18 reference](../../18/fleet/inspector.json). The audit independently recalculates that reference's per-minute penalty for all 50 aircraft from the planned CS744 unload date, two full local grace days and the recorded daily price. Forty prices are direct matches and ten are same-model estimates. Line 1301 accounts for all 520 late minutes and 460,681,975/198 cents, or **$23,266.77** rounded for display.

## Reproduce

From `focus-app` with the verification dependencies installed, run the stored-results audit or generate new files in a temporary directory. The file-backed run needs no database or credentials. Each SQL invocation uses Docker to create a disposable loopback SQL Server 2022 Developer instance on port 16393 and removes it on exit.

```sh
. .venv/bin/activate
python -m evidence.20.fleet.audit

out=$(mktemp -d)
python -m evidence.20.fleet.trial > "$out/fixture.json"
bash evidence/20/fleet/sql.sh > "$out/sql.json"
bash evidence/20/fleet/sql.sh > "$out/repeat.json"
python -m evidence.20.fleet.audit --directory "$out"
```
