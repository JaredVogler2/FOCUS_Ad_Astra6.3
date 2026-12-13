# Stage 07 · Planning from assigned rosters

December 13, 2026 · Verified with synthetic inputs and disposable SQL Server 2022

**At the 05:40 cutoff, eight assigned mechanics support up to six distinct activations on first shift.** Zero are reported as present. The owner’s [updated requirement](../../docs/execution/OWNER_REQUIREMENTS.md) removes the same-day attendance prerequisite for planning. It preserves the distinction between an assigned mechanic and observed attendance.

## Capacity at two independent cuts

[Capture and replay](workforce.py) rebuilds each snapshot from stored bytes before using policy-derived test shifts. The later cut is a test of information arrival. The operating plan still runs once before shift start. A later change should be recorded against its original baseline and considered at dispatch.

| Local cut | Team and shift | Eligible real people | Distinct activation cap | Forecast N / cap | Observed basis or exclusion |
| --- | --- | ---: | ---: | --- | --- |
| Oct 26, 05:40 | PROD-A S1 | 8 | 6 | 8 / 6 | Assigned roster, zero confirmations |
| Oct 26, 06:00 | PROD-A S1 | 7 | 5 | 7 / 5 | Seven confirmations, DEMO-A1-03 absent |
| Oct 26, 06:00 | PROD-A S3 | 3 | 2 | 3 / 2 | Corrected fixture P07-01 |
| Oct 26, 06:00 | PROD-B S1–S3 | 4 each | 3 each | 4 / 3 | Separate pools |
| Oct 26, 06:00 | QA S3 | 2 | 1 | 2 / 1 | Two assigned |
| Oct 26, 06:00 | PROD-A Oct 28 S1 | 7 | 5 | 7 / 5 | DEMO-A1-06 on leave |
| Both | MHE, PSC, TST each shift | 0 | 0 | 10 / 8 | Virtual support only |

Revision 2 applies the existing 85% headcount rule once after exclusions. The limit is on the union of activated people per team and shift. Individual regular minutes remain intact. The owner specified no separate loss percentage. The policy covers missing, late and partial attendance without creating observations. An isolated attendance clock or capture skew warning is informational. Corrupt journal data still invalidates the cut. The person map, roster, leave, qualifications, and conflicts remain independent constraints. Only an assigned real mechanic can use scheduled availability. The previous attendance-required rule remains available for historical policies. [Archived policy inputs](../04/fixtures/policies/) preserve the stage 04 trial hashes.

## Acceptance observations

| Case | Result |
| --- | --- |
| A08 | [Expected and observed inference](INFERENCE.md) matched for all 15 examples. SQL returned 12 rows with all 21 columns identical to the reference, including tie ordering and department fallback. The eligibility script passed all checks. |
| A09 | At the shift start the effective assignment controls. An assignment one minute later cannot qualify that shift. An inferred team supplies no attendance. |
| A10 | Exact repeats add no headcount. Conflicting spans exclude the person and record a reason. |
| A37 | For 0, 1, 2, 3, 4, 7, 8, 10, 20 admitted people, caps were 0, 0, 1, 2, 3, 5, 6, 8, 17. |
| A64 | Each configured virtual team received ten distinct people with team-specific certificate unions. Spoofed flags did not grant execution. SQL rejected an executable synthetic member. Later validation and display checks remain. |
| A241 | A correction during capture changed the next run from PROD-A to PROD-B. The original readback and digest remained sealed. Count or digest mismatch rolled back. |
| A242 | Ambiguous departments gave no invented label. Leading zeros remained distinct, with an explicit numeric-key mismatch note. |
| A247 | Membership mismatches and conflicting overlaps excluded a person on every day. No in-scope assignments raised ASSIGNMENT_FEED_EMPTY. |
| A250 | Previous-day S3 was open at 05:40. Past shifts had no pools. A test with an overtime window removed the shift at the exclusive end. Shift geometry alone grants zero overtime. |

The [SQL script results](sql-checks.txt) cover the procedure, view and constraints. The [projection test](../../tests/integration/test_workforce_projection_sql.py) supplied shift parents and exercised all eleven workforce tables with and without attendance. For the earlier cut the attendance projection had zero rows and the empty SHA-256. The SQL records for all eight PROD-A S1 members had ASSIGNED, SCHEDULED_ROSTER, executable and forecast flags, and no admitted presence. InRoster records lineage. Admitted spans determine membership.

## Reproduction and scope

Run from focus-app with the project Python environment. The SQL harness installs, verifies, exercises and removes a disposable server. It calls tools/verify_sql_server.sh and tools/verify_source_replica.sh. The other tests run offline.

| Command | Observation |
| --- | --- |
| `python -m pytest -q --tb=short` | 1,194 passed and 18 SQL-only cases skipped |
| `python -m pytest -q tests/unit/test_{workforce,pools,team_inference,org,virtual_support}.py` | 63 passed |
| `bash tools/rehearse_sql.sh 1` | 13 SQL scripts, OK, 147 paired repository tests and 42 source and projection tests passed |
| `python -m evidence.07.workforce` | [Two frozen cuts and manifest excerpts](cutoffs.txt), 60 pools per test horizon |
| `python -m evidence.07.pool_scale` | [12 isolated scaling runs](POOL_SCALE.md), reproducible digests |
| `python -m ruff check .`, `python tools/check_imports.py`, `python tools/write_source_queries.py --check` | Passed |

With FOCUS_ROLE=source and a fresh FOCUS_RUNTIME_DIR, [the CLI transcript](cut.jsonl) records the following commands. Use the IDs from the first command.

```sh
python -m focus.cli acquire --mode fixture --cutoff 2026-10-26T09:40:00Z --idempotency-key gate-07
python -m focus.cli workforce pools --snapshot "$snapshot_id" --date 2026-10-26 --json
python -m focus.cli workforce inference --run "$run_id" --json
```

The run promoted. Six unknown source clocks remain plus an informational empty attendance feed. The ordinary snapshot has three SnapshotOrgChartEntry rows and zero SnapshotWorkforceNote rows. The pools command returned POOLS_DEFERRED with exit 3 until qualification and calendar steps supply real inputs. The demo has zero inference rows and a verified empty digest. The separate contract experiment above supplies nonempty coverage.

## Limits

OD-10 still requires the live roster and effective assignment mapping. OD-04 requires verified overtime authorization. Production access, actual observations, qualification checks, duration, calendars, scheduling, independent validation and authorized display remain unverified here. The [scale trial](POOL_SCALE.md) measured workforce pool construction only. It cannot establish the complete 900-second target.
