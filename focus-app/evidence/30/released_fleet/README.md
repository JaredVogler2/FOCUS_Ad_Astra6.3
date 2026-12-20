# FOCUS released fleet benchmarks

**Synthetic only · December 20, 2026 · Stage 30 in progress**

Use **135,000 released jobs on 50 aircraft** as the primary trial. Count written rework and baseline jobs together. The profiles fix the first cut for repeatable tests. Production scope stays dynamic and includes every applicable aircraft. No live connection, rate, roster or user record is needed.

## Verified inventories

| Released jobs | Baseline | Written repairs | At or past station load | Awaiting station load |
| ---: | ---: | ---: | ---: | ---: |
| 120,000 | 110,807 | 9,193 | 36,903 | 83,097 |
| 135,000 | 124,706 | 10,294 | 41,477 | 93,523 |
| 150,000 | 138,398 | 11,602 | 46,208 | 103,792 |
| 200,000 | 184,727 | 15,273 | 61,463 | 138,537 |

[The inventory tests](../../../tests/unit/test_released_fleet.py) generated each master list and checked all 200 station groups per case. The [profile definitions](../../../focus/simulation/released_fleet.py) use a 30-calendar-day baseline lead, four workdays at each position, CS722 at position 2, and an illustrative 10/10/40/40 percent distribution of **potential** repairs across positions. Only written repairs appear. The synthetic roster scales with demand. Freeze each workload within a pair. These assumptions need calibration.

Reaching a station load date leaves other constraints in force. A shortage estimate can support a conditional forecast. Only appropriate receipt evidence can clear an executable material hold. Unknown dates, missing rates and unplaced jobs must stay visible. None of the job totals is a query limit.

The [lower and upper bounds and stress run](../scale_recheck/README.md#released-volumes) account for every job. Each configured search hit its deadline. The 200,000-job stress case took 4,276.137 seconds through file validation, excluding SQL, signing and displays. Keep all these diagnostic times out of matched speed claims.

## First primary SQL trial

Under [A-100](../shift_refresh/README.md) this is an initial build. Its timeout supplies no normal pre-shift verdict. Initial-load, file-only and recovery times remain in their own categories.

[The clean 258fffd pipeline attempt](sql-258fffd.failure.json) hit the original diagnostic guard before the acquisition step finished. The first sample stopped at 900.109 seconds. The outer command took 936.180 seconds including 34.302 seconds of replica setup. Neither duration is a display observation. There was no scheduler dispatch, validation, signing or browser result. The 20-minute window and both speed ratios remain unmeasured.

The source worker reached 2,394 MiB RSS. All 35 snapshot reporting tables acknowledged writes, totaling 1,702,212 rows and 956,079,256 JSON parameter bytes. Storage took 517.562 s, including 434.249 s of projection writes. Driver calls within those writes totaled 376.392 s. The largest contributors were edges (166.371 s), phases (59.605 s), role demands (57.640 s), jobs (57.174 s) and pool members (48.067 s). The uploaded snapshot was another 122,571,999 compressed bytes. These nested times do not add to independent intervals. Acknowledgments cannot substitute for independent committed readback.

Run `bash evidence/30/released_fleet/run_primary.sh "$out/primary-sql"` with a new destination, Docker, native wheel and the locked browser environment. To reproduce the source revision, use the [runner](run_primary.sh) by absolute path from the 258fffd checkout. SQL Server 2022 Developer used 4,096 MiB on a shared 4 vCPU / 16 GiB host. Reserve separate space for the data and transaction log. During this run disk space fell below 1 GiB despite temporarily relocating finished test scratch. The server exited after the watchdog and the scratch was restored. Do not interpret this contended host as a dedicated timing reference. No worker timeout, approval or lease policy changed.

## Configured file run with a longer worker limit

[Clean 258fffd](configured-258fffd.json) finished in **1,882.604 seconds** on one pinned logical CPU of the shared 4 vCPU host. Peak scheduler RSS was 3,671 MiB. Reproduce on that revision with `taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 135000 --runtime-limit 3600 --out "$out/primary-file"`. Only the external watchdog changed from the earlier 900-second attempt. The policy still allowed 400 moves and 20 repairs, with a 30-second search budget per purpose.

| Measured interval | Seconds |
| --- | ---: |
| Acquire and admit including storage | 545.524 |
| Of which, snapshot storage | 218.253 |
| Independent reconstruction and verification | 271.345 |
| Executable first pass | 208.693 |
| Executable final validation | 24.718 |
| Conditional forecast first pass | 629.806 |
| Of which, neutral seed and economic redispatch | 309.315 and 320.490 |
| Forecast final validation | 85.971 |

**Both searches stopped at DEADLINE with zero moves.** This diagnoses where the time went. It cannot establish a repeatable matched baseline or a signed-in display time. The earlier timeout and reduced-search diagnostic remain excluded. No production or optimality claim follows from the receipt's validity flag.

The [independent reconciliation](test_results.py) compares both purpose digests, coverage, deliveries, exact costs and disposition counts against the reduced diagnostic. Both plans passed final validation with zero violations and zero required skips. Of 135,000 jobs, 42,963 were scheduled, 19,867 held for missing parts and 72,170 behind non-executable predecessors. Forty aircraft lack an executable finish and price. All 50 forecast finishes are conditional, including 30 late aircraft totaling 232,380 minutes and 36,680,519,881/33 cents. No forecast can authorize dispatch. Run `python -m pytest -q evidence/30/released_fleet`.

## Earlier primary file run

The Python worker used 4 vCPU and 16 GiB on a shared host. The first cut passed source admission and independent reconstruction. FOCUS reconciled 50 aircraft, 135,000 open jobs, 294,254 phases, 606,559 edges, 1,887 named people and 90 virtual support resources.

| Work | Seconds |
| --- | ---: |
| Fixture preparation | 5.568 |
| Capture | 21.192 |
| Readback | 7.804 |
| Admission | 47.648 |
| Snapshot creation | 61.917 |
| Reporting rows | 31.988 |
| Source completion | 22.023 |
| Store snapshot | 177.662 |
| Verify stored snapshot | 32.654 |
| Independent reconstruction and verification | 223.414 |

Capture through admission of the verified input took 408.293 seconds including the storage steps above. The executable solve began at 637.805 seconds including setup, reconstruction and worker overhead. The two largest components accounted for 401.076 seconds together. Profile storage and reconstruction before changing the solver's search budget. Keep independent replay and full validation.

**[The 900-second run timed out during forecasting](primary.failure.json).** The executable plan had accounted for all 135,000 jobs and passed independent validation with zero violations and no required checks skipped. The worker reached the start of forecasting at 821.530 seconds. Inventory coverage includes held work. The file trial supplies no signing, publication, SQL Server or authenticated display timing. The partial result cannot qualify for replacement or establish a production deadline.

## Completed diagnostic

[The separate file run](diagnostic.json) finished in **1,334.182 seconds (22 min 14 s)** with a peak scheduler RSS of 3,669 MiB. It allowed 3,600 seconds and fixed additional moves and delay repairs at zero. Both purposes still performed the neutral pass, economic redispatch, candidate checks and independent FINAL validation. Both ran over the first-pass allowance and reached the fixed move limit. Zero violations and zero required skips were reported.

| Stage | Seconds |
| --- | ---: |
| Prepare and independently verify the cut | 644.420 |
| Executable scheduling and validation | 197.428 |
| Conditional forecasting and validation | 489.403 |
| Other worker overhead | 2.931 |

These are separate elapsed intervals. The receipt's per-purpose stage totals also include shared input work. The two file runs used the same development source fingerprint and different search limits. The executable decision digests matched. Only one forecast finished. A full-volume repeat with identical settings remains open.

| Result | Executable | Conditional forecast |
| --- | ---: | ---: |
| Released jobs placed | 42,963 | 135,000 |
| Jobs still blocked | 92,037 | 0 |
| Aircraft with a priced finish | 10 | 50 |
| Aircraft with an unknown finish | 40 | 0 |

Of the blocked jobs, 19,867 lacked parts receipt evidence and 72,170 depended on work that could not execute. All ten known executable finishes were on time. The remaining 40 have unknown costs. A conditional finish cannot release blocked work.

**The synthetic forecast priced 30 late aircraft at $11,115,309.05.** [Independent arithmetic](test_results.py) checked all 50 deliveries using the positive delay in minutes times the aircraft's daily rate divided by 1,440. The total was 232,380 late minutes and exactly 36,680,519,881 / 33 cents, rounded once for display. This amount describes one synthetic scenario with assumed rates. No savings or global optimum has been established. Even this limited search exceeded 900 seconds by 434.182 seconds before publication and display.

## Input performance

[A third acquisition](input_profile.json) used the [file profiler](profile_input.py) on the same 135,000-job census. It ran through independent replay without scheduling. Acquisition took 408.991 seconds and reconstruction took 214.292 seconds. The following measurements include nested calls, so use each row on its own.

| Work | Seconds |
| --- | ---: |
| Store snapshot | 161.175 |
| Validate snapshot before storage | 60.193 |
| Write and verify reporting pages | 88.355 |
| Compress and verify snapshot file | 6.136 |
| Rebuild from source records during replay | 132.506 |
| Recalculate reporting manifest during replay | 30.311 |
| Read and check the stored snapshot during replay | 40.020 |

Prioritize the forecast's 404.231-second first pass and the repeated work that converts and checks reporting rows. Profile canonical encoding, typed row conversion and manifest generation separately. Test each change on the same cut and require independent reconstruction, byte identity, rejection of corrupt data and unchanged scheduling decisions. Compression alone took a small fraction of this file run. Kiro will need separate measurements of the actual source queries and transfers.

## Scheduler comparison

The [paired tool](../../../tools/compare_decodes.py) uses fresh Python processes and independent stores. It first measures three controls, then five pairs with alternating order. Hash seeds 1, 2136 and 17 vary independently of the scheduling seed. Timing starts at the admitted snapshot, includes building the engine context and ends after independent FINAL validation. It excludes acquisition, the additional replay audit, publication and display. The audit recomputes the selected plan's decision digest from the assignments and compares exact economics, blockers, coverage, search results and accepted moves.

The opt-in trial shares initial dependency counts, release facts, assignment identifiers and bounded qualification lookups within one optimizer. Every pass rebuilds crew bookings, timing, capacity and priority. Changing the snapshot, purpose, optimizer or eligibility authority invalidates reuse. The trial has no live flag.

All three series used a **700-job, 50-aircraft template** with two neighborhood moves and one repair attempt allowed. All 39 processes agreed on the decisions for both purposes. No mandatory check was skipped and no selected plan had a violation. This small case deliberately leaves unknown finishes. The repeat and final audit also report the exact known and unknown cost sets. The final audit additionally binds the counts of candidate validations and rejections, along with the rejected paths, violation counts and required skips. It saw four candidate validations per purpose and zero rejections on each run.

| Series and purpose | Control median | Trial median | Pairs won | Control range |
| --- | ---: | ---: | ---: | ---: |
| [Initial executable](decode_initial.json) | 1.920 s | 1.862 s | 3/5 | 0.112 s |
| Initial forecast | 2.198 s | 2.122 s | 2/5 | 0.117 s |
| [Repeat executable](decode_repeat.json) | 2.116 s | 1.740 s | 4/5 | 0.237 s |
| Repeat forecast | 2.319 s | 2.104 s | 4/5 | 0.884 s |
| [Audit executable](decode_audit.json) | 2.002 s | 2.135 s | 1/5 | 0.418 s |
| Audit forecast | 2.021 s | 2.206 s | 1/5 | 0.340 s |

**Retain the incumbent.** A pass requires a strict median gain larger than the control range and wins in a majority of pairs for each purpose. Only the repeat executable cleared both thresholds. No penalty reduction, production-scale speedup or display improvement has been established. The diagnostic work bounds are below ordinary policy. Any replacement also needs full configured control comparisons, changed shifts, held-out cases and measured user-facing clocks under the [replay and speed criteria](../../../../starter-kit/codex/03-deterministic-replay.md).

## Single-pass capture experiment

[Seven pairs](../capture_once/results.json) on one 20,000-row synthetic master file measured capture through journal persistence. Feeding the same encoded rows to hashing and compression lowered the median from 1,014.847 to 800.733 ms and won five pairs. The median absolute gap across seven control pairs was 129.119 ms. Stored raw, compressed and receipt digests matched. Readback ran outside that clock. The ordinary capture path remains active. No SQL or enterprise extraction performance follows from this component test.

## Verification

The broad run excluded the dedicated UI and SQL directories. It produced 5,572 passes, 169 skips, two failures and one error. Two tests required local HTTP access and the dashboard authorization test ran before its fix. All three passed on a separate rerun with loopback available. The 46 focused benchmark checks and both study reconciliation tests also passed. [Stage 30](../../../docs/execution/STATUS.json) records the commands and open work.

## Reproduce from focus-app

Use Python 3.12 with the project's pinned test dependencies. Run each command independently. Choose a fresh output location for each run. The first command builds the inventories without scheduling. The second imposes a 900-second worker limit. A timeout writes a failure receipt and returns a nonzero exit code. The engineering clock from the earlier of first pull or cut to an authorized display is a separate measurement.

```sh
python -m pytest -q tests/unit/test_released_fleet.py
python tools/benchmark.py --suite released --sizes 50 --released-jobs 135000 --runtime-limit 900 --out /tmp/focus-timing
python tools/benchmark.py --suite released --sizes 50 --released-jobs 135000 --max-moves 0 --max-repairs 0 --runtime-limit 3600 --out /tmp/focus-diagnostic
python -m tools.compare_decodes --template --max-moves 2 --max-repairs 1 --runtime-limit 120 --out /tmp/focus-pairs.json
PYTHONHASHSEED=1 python -m evidence.30.capture_once.compare --pairs 7
PYTHONHASHSEED=1 python -m evidence.30.released_fleet.profile_input
python -m pytest -q evidence/30/released_fleet/test_results.py
```

For a longer diagnostic, increase the worker limit and retain the original failed attempt. The 900-second objective applies to a normal pre-shift cycle. Replace `--template` with `--released-jobs 135000` for a full-size paired study and set work bounds, search budget and outer timeout appropriate to the host. A deadline-selected schedule, mismatched decision or incomplete run disqualifies the comparison. Each study requires at least 13 fresh acquisitions and both scheduling purposes. For the released workloads, a completed measurement can still be marked diagnostic only. Baseline creation, regression checks and comparisons across engines reject nonrepeatable searches in either purpose, including any of the three SQL samples.

To measure consecutive shifts with a new private simulation database, run

```sh
python -m focus.sim.runner --db /tmp/focus-floor.sqlite --released-jobs 135000 --days 2 --planning auto --seed 3
```

The simulator verifies the initial workload, then admits changes. The fleet seed stays fixed while the floor seed controls events. Compare `daily_completed_jobs` to the rough 2,000-per-day reference only if the business count means completed jobs after required QA. A rejected executable plan leaves the day unknown. Forecast-only runs omit throughput. Keep arrivals, rework, reopens and upstream changes separate. The reduced six-shift integration test exercises this path. A complete 135,000-job multi-shift study remains open.

To test the SQL pipeline on a dedicated disposable instance, follow the [isolated SQL setup](../dated/README.md#reproduce) and use `--suite pipeline --workload released-135000 --sizes 50`. The installer checks the complete inventory and binds its profile to all three sample scopes. The new SQL path was tested with a substitute for database persistence. It still requires an actual disposable SQL run.

## Kiro handoff

Use the [source contract](../../../../docs/reference/09_DATA_SOURCES.md) and [Oracle review](../../../../starter-kit/kiro/04-oracle-technical-review.md) inside the approved work environment. Kiro and its MCP connections can inspect the available Oracle and Teradata fields there. Preserve source keys, timestamp semantics, deletions, reopens and an agreed cutoff across feeds. Confirm the actual proportions of rework, future station loads, changed jobs and available qualifications. Reconcile every feed against an independent census before timing the complete workflow. Keep credentials, internal mappings, queries and enterprise results in company storage. The solver continues to consume admitted snapshots without calling an MCP service.

## Extended SQL observation design

[Run one cold sample](run_extended.sh) on a fresh disposable SQL Server 2022 database with `bash evidence/30/released_fleet/run_extended.sh "$out/primary-extended"` from a clean `focus-app/` checkout. Use the locked environment with the optional native wheel and local Chromium. This test measures the time beyond the first failure. Its 14,400-second outer guard limits the life of the isolated measurement. Keep the original 30-second search budgets, upper limits of 400 moves and 20 repairs, lease settings, separate 900-second normal-cycle lead target and 20-minute operating window. This initial build cannot qualify a normal cycle. Retain the first 900.109-second failure. Never treat an expired search, unfinished trial or unverified display as a successful control.

The [observer](extended.py) calls the ordinary isolated cycle on all 135,000 jobs. The [source](observe_source.py) counts the 46 feed receipts after their normal write. Pin only the fixture scope suffix across fresh restores to keep economics comparable. Dedicated SQL login creation remains random. The [browser observer](../board_time/compare.py) measures visible rows. The [timeline](../pull_to_display/timeline.py) starts both displays at the earlier of first pull or cutoff. Setup creates the synthetic origin before either event. Report setup separately. Available disk is sampled on progress events and reflects other work on this host.

Keep private logs outside Git. A partial browser frame has `verified_cycle=false` even when its individual checks passed. Only the completed raw sample plus independent source, inventory, staging, signing, readback, proof, decision and display reconciliation can yield a checked timeline. A single cold sample cannot satisfy the three-sample pipeline suite, interrupted signer replay, fixed-work match or relative speed tests. On failure inspect `cold/failure.json` and `cold/progress.json` and retain the output directory. Re-run only with a new location.

The first preflight exposed a missing repair-limit attribute on the measurement configuration. Fixed that field to inherit the existing policy. Recheck with `python -m pytest -q --tb=short evidence/30/released_fleet evidence/30/verified_refresh evidence/30/pull_to_display`.
