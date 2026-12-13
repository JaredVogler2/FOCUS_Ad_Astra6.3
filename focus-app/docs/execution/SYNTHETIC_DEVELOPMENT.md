# From synthetic shifts to a workplace trial

The goal is to move a tested build into the company environment and give it approved inputs. Company credentials, source queries, employee details, scores and real rows stay there. Keep fixture records, test signers and demo identities out of production.

## What works today

The [scheduling delivery plan](SCHEDULING_DELIVERY.md) traces each milestone to its proof. A [single-shift test](../../evidence/04/ASSIGNMENTS.md) exercises fixed crews, final inspection and late cost on one job per aircraft. The application has domain records, policies, a demo web host and an application SQL writer. A [repeatable rehearsal](../../evidence/04/REHEARSAL.md) exercises SQL permissions, synthetic workload storage and intraday changes. The dashboard correctly reports that it has no accepted plan. No scheduled production pipeline, running optimizer, automatic data collector or official grader exists yet.

Use the [installation steps](../../README.md#install-from-this-directory) with Python 3.12. Run the following from `focus-app/` with the virtual environment active.

| Purpose | Command | What a pass establishes |
| --- | --- | --- |
| Check code on every change | `python -m pytest -q tests` | Tested contracts, policies, isolation and regressions still hold. |
| Generate one aircraft without SQL | `python -m evidence.04.rehearse --aircraft 1` | Local deterministic rows and SHA-256 digests. This works without company network access. |
| Check local SQL integration | `bash tools/rehearse_sql.sh 1 > receipt.json` | A fresh container passes the schema tests, the single-table transfer, an intraday replay, role checks and cross-table readback. Diagnostics and replay results go to standard error. |
| Measure storage volume | `REHEARSAL_SQL_MB=10240 bash tools/rehearse_sql.sh 50 > receipt-50.json` | The same limited rehearsal handles 50 aircraft in one transaction. Compare the row counts and digests, then review the timings. |
| Inspect the fixture UI | `python -m focus.cli serve --bind 127.0.0.1 --port 5055` | Open [the demo host](http://127.0.0.1:5055/) and verify access, liveness and readiness. |

The SQL script uses a **new, disposable** SQL Server 2022 Developer container on a local Linux Docker socket. Use it only where the SQL Server Developer terms are accepted. It needs bash, OpenSSL, Docker, port 16393 free on loopback, and room for the image, backups, data and transaction log.

The test harness defaults to a SQL Server memory limit of 4 GiB. The first 50-aircraft run at that setting exceeded the client rollback timeout. The command above uses a 10 GiB SQL limit on a 16 GiB host. The 4 GiB run allocated about 5.6 GiB of data files and 10.3 GiB of transaction log before container teardown. I recommend at least 25 GiB free for the large trial. If you need to repeat it, let cleanup finish before the next run. Leave production credentials unset. The script generates temporary credentials, mounts no host data and removes the container on exit. Do not run the underlying database reset script against a shared instance.

GitLab verification generates one aircraft offline and compares it with the checked-in database receipt. It does not connect to SQL Server. SQL runs on the local Docker host and in the GitHub verification configuration. No Docker socket is required on a company GitLab runner for the Python-only job.

To check that a database-free replay received the same data as the SQL trial, run the same aircraft count on both sides. Keep both JSON files. Compare the schema and workload identifiers, selected columns, counts, ordered row digests, verified counts and cleanup. A pending cleanup checkpoint is diagnostic only. A failed run must fail the job. Timings can differ.

```sh
python -m evidence.04.rehearse --aircraft 50 > generated-50.json
python -m evidence.04.compare_rehearsals generated-50.json receipt-50.json
```

## Limits of the local fixture store

The operator's source-run view reads a 4 KiB maximum `HEAD` pointer and a SHA-256 checked summary of at most 256 KiB. The summary contains dataset headers and gap counts. Acquisition writes it before publishing the pointer. Captured rows live separately. The read never opens them or the snapshot. For an older fixture without a summary, the view can reconstruct it from a verified source metadata revision up to 1 MiB. A larger legacy revision or a damaged summary makes this view unavailable. The original data remains readable to workers. Use a fresh synthetic run to publish a new summary.

The local pipeline journal keeps all runs and events for one business scope in each immutable revision. Even a single status lookup decodes that scope's latest revision. Memory per operation grows with the accumulated history, and repeated full writes can grow total disk use quadratically. A small demonstration cannot validate quarter-long dashboard performance. Use the disposable SQL replica for history trials. Its pipeline status lookup selects one scoped report by pipeline ID. Test date-range grading against indexed aggregates and record peak memory before claiming a supported history size.

A future local storage change should isolate each run with its receipts and events, retain a small active and latest index, and page pending deliveries. Preserve atomic run admission, completion with outbox and crash recovery when testing that change.

## Next storage experiment

The 50-aircraft test spent 259.8 seconds writing rows before readback. The 240-second acquisition and admission allocation also has to cover acquiring and checking source data. Start with the dependency and phase tables, which accounted for 78% of the observed write time. Use the same generated records, constraints, indexes and transaction boundary for each comparison.

1. Pre-size data and log files, measure SQL waits and file growth, then repeat with the original memory limit to isolate the effect of memory.
2. Compare per-line batches with a memory-bounded merge by clustered key. Keep the current 4 MiB and 10,000-row ceilings. Save CPU, memory, write, readback and rollback costs.
3. Require identical ordered digests and full independent readback. Exercise both real commit and recovery from an interruption on a disposable database. An upload is never evidence that the plan is ready.

## Development milestones

These are future acceptance tests. The [stage register](STATUS.json) records actual completion and the [build plan](BUILD_PLAN.md) defines the ordered gates.

| Milestone | Synthetic test and exit condition |
| --- | --- |
| 04 · Recoverable storage | Finish checksum-guarded migrations and drift checks. Replay the same writes against durable files and SQL, inject a crash before each head change and verify the last valid version survives. Reconcile the signer permissions. Time rollback, commit and recovery separately. Inject a lost commit acknowledgement, resume from a fresh connection and prove exactly one accepted version and no partially visible shifts. Prove SQL failures cannot trigger fallback to demo data. |
| 05–06 · Inputs | Give the synthetic reader and the workplace reader the same field, key, timestamp, unit, nullability and revision contract. Capture a versioned immutable input set. Reject mixed cuts and missing mandatory feeds. Reconcile every open aircraft, including blocked work, against an independent inventory. Test one added aircraft, one removed and one with only blocked work. |
| 07–14 · Shared constraints | Build the [six-aircraft demonstration](../../../docs/reference/14_SYNTHETIC_FIXTURES.md). Test two aircraft competing for one qualified crew, inspection capacity, qualifications expiring mid-task, rework, an absent person, part receipts and reopenings, holiday gaps and exact late-delivery cost. Use all [33 rule groups](CONSTRAINT_OPTIMIZATION.md). Each additional rule needs an owner, an authority, a passing example, a failing example, a missing-input case and an independent check. |
| 15–20 · One executable plan | Test dynamic fleets and shared resources globally. Independently reject an overlapping assignment, missing aircraft, broken dependency, unqualified crew or required check skipped. Stage, verify bytes, sign, accept and expose the plan in order. Rerun the same shift key after an interruption without duplicating the accepted plan or goals. |
| 21–29 · Observe, explain and compare | Play a shift minute by minute against the accepted plan. Collect changes independently, then reconcile after the credit window. Compare expected work, actual work, new work, misses and verified causes. Retain revisions, the original goals, claimed and approved relief, and unknowns. Use one score for dashboards and Gridiron. |
| 30–31 · Prove capacity and release | Run the full process at 1, 5, 10, 25 and 50 aircraft. Vary the work mix with three rotating 50-aircraft fleets. Run 51, 100, 150 and 300 aircraft to test growth and complete accounting. Save reproducible evidence, performance and failure results for each release. |

### A shift worth replaying

Use one pre-shift production cycle, starting 20 minutes before shift start. Keep the accepted plan and frozen goals available throughout the shift. A proposed intraday collector reads producer changes without invoking the optimizer. Record when something happened, when it was recorded and when it arrived. Track the producer's committed position separately from the time through which it guarantees complete delivery. Use stable event keys and revisions to replay safely.

1. Release a new job after the cut. Show its arrival separately. Only an authorized amendment can add it to the planned target.
2. Place and then clear an inspection hold between two polls. A current-state feed can miss both transitions. Require source history for that claim or flag the gap. A mere correlation between a hold and a miss cannot prove the cause.
3. Deliver a late start and resend the same update. Retain one copy per key and revision. Preserve an unverified completion report alongside a later verified correction. Check the original plan and goal are unchanged.
4. Omit a required feed. Withhold the official result while coverage is incomplete. Reconcile all eight observation feeds after close. Recompute affected results when new evidence or a reviewed excusal arrives.
5. Compare a shift, day, week, quarter and custom range over the same scope. Sum eligible minutes before calculating percentages. Surface missing shifts, policy changes and evidence gaps. Exercise both daylight-saving boundaries and a 92-day quarter. The 90-day evidence setting needs a retention decision if users must drill into the whole quarter or a longer range. See [grading review](PERFORMANCE_GRADING.md).

The current replay exercises parts of steps 2 and 3. It tests three observed snapshots and three event revisions on synthetic SQL tables. A working change stream, reviewed causality, staffing, scoring, rollups and publication are separate milestones.

### The 15-minute trial

Measure from the earlier of the first source pull or the cut to the first authorized, usable screen showing the verified plan for the correct shift. Include waits, validation, staging, readback, acceptance and display latency. Capture runner queue and startup separately so a late job cannot hide behind a fast solve. Require the plan to be ready at shift start. Check the existing 20-minute cut-to-finalize rule separately. The configured steps currently sum to 18 minutes through acceptance, so meeting the engineering goal requires at least three minutes of savings plus waits and display time if those budgets are fully spent.

Use elapsed wall time on the target-size runner. Record a cold and two warm trials, all timings, resource peaks, total jobs, plan identifiers, complete inventory and independent validation results. Keep the clock used by synthetic events separate from that stopwatch. If Python misses the 420-second scheduling allocation, profile crew and time-slot searches and consider Rust for the slow functions. Require the same results and explanations. Keep data transfer, solver and display measurements separate.

## Moving into company infrastructure

1. **Inside the workplace**, map source columns and data owners to the tested contract. Compare observed nulls, duplicates, time zones, revision behavior, cardinality, skew, update rates and feed coverage. Use approved aggregate distributions to improve synthetic cases. Do not export live records into this development environment.
2. Install the same versioned packages on a protected internal GitLab runner. Test the network path, least-privilege accounts and CA/hostname checks, including negative tests, against non-production hosts. Use `teradatasql` only where needed and `pymssql` with bounded JSON batches for SQL Server. The current live `pymssql` path is disabled until trust validation is proven. The fixture's copied source tables must never be installed over company sources.
3. Run read-only source extraction into an isolated test destination. Compare counts, missing work, decisions and timing against the operation's records over all three shifts, including handoffs and disruptions. Keep shadow plans out of dispatch and grades out of personnel decisions. Investigate unexplained differences with planners and data owners.
4. Rehearse recovery, access controls, rollback and stale-data behavior. Obtain operational sign-off and the applicable [live approvals](BUILD_PLAN.md#release-decision) before a limited rollout. Approve official scoring separately. If a feed or validation fails, expose the gap and withhold the new plan. Never manufacture a value or silently switch to test data.
