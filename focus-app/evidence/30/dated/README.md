# Through delivery with eTRAC dates

Open [the complete released fleet](https://focus-ad-astra.vercel.app/#fleet) to inspect the 50 aircraft, station dates, pricing and processing time. Use [the reduced example](https://focus-ad-astra.vercel.app/#forecast) to trace a kit to a successor and compare SQL cycles. All runs in this directory are synthetic.

## What the schedule assumes

Only released jobs at the cut enter the inventory. The forecast can reserve work after its own station loads, material is expected and all applicable predecessors release on that aircraft. An exact delivery timestamp rounds up to the next full minute when it includes seconds. The current conservative convention for a date-only eTRAC estimate is midnight **after** that local date. For a finish-to-start pair with zero lag, finishing and starting at the same minute is allowed. Jobs may finish late. A conditional placement never clears an executable material hold.

In this experiment the source provides every expected shortage date. The [staggered comparison](../staggered/README.md#both-plans-validated-on-50-aircraft) intentionally dropped five dates out of 34,394 at full density, leaving 11,892 jobs without a defensible forecast. The dated fixture keeps those five generated dates. It does not infer missing dates from later evidence. If a date is truly missing, preserve the unknown and fail the complete-forecast test.

The [two-line test](../../../tests/integration/test_etrac_through_delivery.py) uses the same A → B → C template twice. Only one aircraft waits on the part. Both lines get named crews. Independent checks reject an early start. Exact customer/operator and minor model determine the daily economic proxy. When that pair lacks a price, use the flagged average across priced operators for the same minor model in the rate table. The price clock starts at local midnight following two full calendar days after planned CS744 unload. Multiply the exact daily rate by late minutes and divide by 1,440. Round only for display.

### When a date changes

The [three-shift experiment](shift_changes.md) postponed delivery by one day and then recorded early receipt. The executable correctly cleared the material hold and gained an on-time finish. Automatic repair retained the feasible accepted forecast slot under R17.4. Its $83,388.35 forecast penalty was avoidable in a separate full solve. All six accepted plans passed replay and independent checks. Forecasts created no grading obligations and the first shift’s goals stayed fixed.

## Reduced 50-aircraft study

The [file study](reduced.json) uses 64 baseline jobs and 40 possible repairs per line over four stations. The October 26 cut includes 2,688 baseline jobs and 352 written repairs. All 3,040 were open. The study checks 485 dated shortages against 492 directly affected jobs and 6,703 hard finish-to-start links, including 625 from affected work. All 10,895 dependency edges stay on their own aircraft.

| Plan | Placed | Held | Named people | Working across lines |
| --- | ---: | ---: | ---: | ---: |
| Executable | 2,299 | 741 | 571 | 462 |
| Forecast | 3,040 conditional | 0 | 660 | 553 |

The executable plan holds 492 jobs for parts and 249 for predecessors. The forecast projects 27 on-time and 23 late aircraft, 98,140 late minutes and **$4,614,845.50** of conditional cost. Both plans passed independent final validation with zero violations or required skips. There were no prior commitments on this first cut. This test covers released work, so it cannot anticipate a future defect.

The [driver](reduced.py) took 82.946 s through local audit, including 58.445 s for generation, admission and replay. Peak RSS was 796,960 KiB. Rust handled 5,939 executable and 7,879 forecast start searches. The one-aircraft [Python control](1/python.md) placed all 4,688 released jobs conditionally. The [receipt audit](audit.py) recomputed 7,355 late minutes and $329,090.51. Both file controls were engineering runs with local edits. They stop before publication. The solver was off and improvement moves were disabled. Neither run establishes optimality.

## Published 50-aircraft study

The [SQL Server 2022 benchmark](pipeline/50/python.md) used the same reduced 3,040-job cut as the interactive forecast. The clean checkout at `fa4ae29` started from a populated synthetic upstream database. It exercised the actual query and retrieval path, separate worker identities, eligibility, assignment, validation, staging, signing, projection, retention, an authenticated reader and Chromium. The test first denied an anonymous read, then compared each of the 50 rendered rows to the accepted forecast. No Vercel site was involved in that measurement.

| Seconds of elapsed time | Cold | Recovered | Warm |
| --- | ---: | ---: | ---: |
| From cutoff to authorized display | **288.217** | **343.077** | **307.940** |
| Query and admit | 91.661 | 78.816 | 75.589 |
| Both scheduling workers | 60.675 | 80.676 | 60.615 |
| Both validation workers | 43.353 | 70.140 | 57.085 |
| Stage and check stored plans | 56.785 | 64.298 | 76.446 |
| Schedules as a fraction of elapsed time | 21.1% | 23.5% | 19.7% |

Selected worker times exclude other steps. The first row includes them. The source worker peaked at 763 MiB, the scheduler at 417 MiB, the stager at 645 MiB and the browser service at 71 MiB. SQL Server and Chromium have their own processes. The upstream test fixture and disposable server were set up before the measured cut. The wall clock for SQL step logs and the synthetic shift date differ. The preserved `ACQUISITION_CLOCK_MISMATCH` flag means their absolute times cannot be subtracted. Cut, pull, acceptance and display share one monotonic timeline. On recovery the executable first pass took 19.085 s, over its 15 s budget share. No timing warning was discarded.

The [audit](sql_audit.py) reconciles the [receipt](pipeline/50/python.json) against both decisions of the separate file study. Across three independently scoped cycles, all six decision hashes match their purpose, all 24 candidate, serialized, detached and readback proofs agree, and no violations or required skips were recorded. A total of 485 shortage rows created 496 job links affecting 492 distinct jobs. Both the 2,299 executable placements and the 3,040 conditional placements matched. Recovery resumed interrupted publication and same-key replay preserved evidence. Every executable plan froze 1,074 work units across 92 shift goals.

The release window, process budgets and checks remain the same at higher density. These samples use **1.4%** of the jobs in the full-density cut. Scaling is nonlinear. These timings demonstrate publication, recovery and display at reduced volume only.

```sh
python -m evidence.30.dated.sql_audit evidence/30/dated/pipeline/50/python.json
python -m pytest -q evidence/30/dated/test_sql_audit.py
```

### Repeat after optimization

The [second trial](pipeline-repeat/50/python.md) at `1c9384e` used the same synthetic cut on a fresh local SQL Server 2022. The [archived evidence](pipeline-repeat/50/python.json) includes a different source run, snapshot, plans and validation IDs in every sample. The two clean builds used the same policy, job inventory, roster, qualifications and zero improvement moves. All 12 plan decisions across six samples matched the separate file study by purpose. The 48 validation receipts agreed with the study. Each manager display matched the 50 accepted outcomes. Both interrupted publications recovered without changing the accepted evidence on replay.

| Elapsed seconds | Cold | Recovered | Warm |
| --- | ---: | ---: | ---: |
| From cutoff to authorized display | **316.949** | **262.425** | **265.120** |
| Change from first trial | +28.733 | −80.652 | −42.819 |
| Query and admit | 99.686 | 67.113 | 65.021 |
| Both scheduling workers | 53.710 | 54.447 | 44.263 |
| Both validation workers | 55.208 | 51.323 | 54.859 |
| Stage and check stored plans | 72.155 | 52.002 | 65.393 |
| Sign and accept both plans | 22.704 | 18.362 | 23.130 |
| Display worker | 7.549 | 7.022 | 6.885 |
| Schedules as a fraction of elapsed time | 16.9% | 20.7% | 16.7% |

From cutoff to executable finalization alone took 207.277, 162.820 and 138.337 s. The display timer includes all preceding work, including 5.772 s in the interrupted signing attempt on recovery. Selected worker rows exclude that attempt, projection, retention and coordination. Peaks were 763 MiB for source, 414 for scheduling, 645 for staging, 127 for signing and 70 for the web process. All three samples retained the SQL clock warning explained above. None exceeded its first-pass share.

The second build included the [crew search](../solve_next/README.md), [projection manifest](../manifest_next/README.md) and [publication hash](../receipt_next/README.md) changes. File-only storage changes and opt-in Rust experiments do not explain SQL timing. Cold acquisition, validation and staging took longer on this shared host. Scheduling was faster in all three samples. With one pair per condition and other processes running, this comparison establishes matching decisions and shows where time went. It cannot isolate the effect of any one change.

```sh
python -m evidence.30.dated.sql_audit evidence/30/dated/pipeline/50/python.json evidence/30/dated/pipeline-repeat/50/python.json
```

### What costs time in acquisition

In the second trial, snapshot storage used **59.373, 39.003 and 38.126 seconds** inside acquisition. Its largest individual insert was the roster pool table in each sample. The writer assembled and submitted 90,514 rows in ten bounded JSON batches (26,479,962 bytes before driver quoting), taking **21.526, 13.143 and 12.545 seconds**. These figures include encoding, type checks and database calls. They are already part of storage time. [Recalculate](../check_performance.py) from the archived receipts. Job count alone is a poor estimate of roster size.

If the disposable SQL source process is interrupted, the [benchmark runner](../../../tools/benchmark_cycle.py) now keeps its last completed acquisition step and measured intervals under `progress`. A private file is replaced after each step and removed with the worker directory. The parent accepts only nonnegative integer durations for consecutive known steps within observed elapsed time. `replica_released_jobs` describes the verified upstream test population. It cannot certify admission. An interrupted measurement has no valid plan, cost, release authorization or timing credit. This diagnostic is available on subsequent runs.

### SQL trial with Rust and verified input reuse

The [third reduced trial](pipeline-native/50/native.md) at `3602dcf` reached the authorized manager display in **196.006 to 239.011 seconds**. All three cycles met the 900-second target before shift start. This measures **3,040 released jobs** across 50 aircraft. The [full-density SQL trials](#sql-deadline-at-full-density) have a much larger inventory.

| Seconds | Cold | Recovered | Warm |
| --- | ---: | ---: | ---: |
| Earlier of first pull or cut to authorized display | **196.006** | **201.173** | **239.011** |
| Change from second trial | −120.943 | −61.252 | −26.109 |
| Query and admit | 58.460 | 61.219 | 79.731 |
| Schedule both plans | 37.777 | 36.256 | 45.076 |
| Validate both plans | 25.301 | 24.569 | 27.813 |
| Stage and check stored plans | 44.334 | 47.477 | 54.248 |
| Scheduling share of elapsed time | 19.3% | 18.0% | 18.9% |

The [receipt](pipeline-native/50/native.json) records 5,939 Rust start searches for the executable plan and 7,879 for the forecast in each cycle. The source worker used Rust for 38,495 JSON encodings with zero fallbacks on that path. It packed no dictionaries. Python selected crews, booked work and checked the plans independently. The [paired worker](../../../focus/orchestration.py) ran scheduling and validation in the same process for each plan. Each step took a separate lease. Before reuse, [SQL checked the compressed snapshot hash](../../../focus/data/snapshot_store.py). The table separates their time at the start of validation.

Query and admission took longer than both scheduling steps combined in every sample. Snapshot storage accounted for 34.279, 35.592 and 50.516 seconds within acquisition. Process peaks reached 764 MiB for source, 415 MiB for scheduling and 645 MiB for staging. The display clock includes work omitted from the selected rows, including the 4.384-second interrupted signer during recovery. The SQL clock warning persisted in all three cycles. Changes to the code, process layout and shared host load prevent attributing the elapsed time differences to Rust alone.

The offline audit matched all six plan decisions to the file study and reconciled 24 validation receipts with zero violations and zero required skips. Each executable plan froze 1,074 units across 92 goals. Each manager display verified 50 rows. The interrupted run resumed after durable acceptance. A subsequent replay with the same key preserved the evidence. Each cycle used a fresh scope at the same cut, so prior assignments were absent. The trial used full planning, zero improvement moves and the optional solver disabled. It does not establish a minimum cost or measure a live deployment.

```sh
python -m evidence.30.dated.sql_audit evidence/30/dated/pipeline-repeat/50/python.json evidence/30/dated/pipeline-native/50/native.json
python -m evidence.30.check_performance
python -m pytest -q evidence/30/dated/test_sql_audit.py
```

## Published one-aircraft control

The [SQL Server 2022 run](pipeline/1/python.md) at `a377947` loaded a synthetic source replica, queried the visible inventory and completed three cycles from a clean checkout. Each used a separate scope. A restricted reader verified anonymous denial, manager access and the rendered line, due date, forecast finish and amount in Chromium. These clocks start at the earlier of first pull and cutoff and end when the authorized display is verified. Database installation and loading the upstream test replica happen before the cut. The clock maps elapsed time onto the simulated shift.

| Cycle | Seconds to display | Jobs conditional | Executable | Frozen goals / units |
| --- | ---: | ---: | ---: | ---: |
| Cold | 227.320 | 4,688 | 442 | 12 / 555 |
| Interrupted signing and recovery | 330.579 | 4,688 | 442 | 12 / 555 |
| Warm repeat | 273.210 | 4,688 | 442 | 12 / 555 |

The [receipt](pipeline/1/python.json) records 889 eTRAC rows, identical decisions for each purpose across runs and zero violations or required skips. The recovery cycle replayed the same key after display and confirmed unchanged evidence. The extra audit replay is outside the display timer. Each forecast has one priced finish. The executable has no known finish while parts are outstanding. The repeated forecast exceeded its configured first-pass share of the 30-second search budget. All three displays met 900 seconds at this size.

On the cold run the two scheduling workers used 45.124 s combined (19.9% of elapsed). Acquisition used 46.302 s, validation 47.098 s and staging with independent readback 53.233 s. The worker times include process setup. Peak RSS of the source process was 571 MiB and the scheduler reached 404 MiB. Individual peaks cannot be added to estimate total memory. SQL Server was separate and the host was shared.

## Full density

[The validated full-volume run](50/native.md) placed **214,697 of 214,697 released jobs** conditionally. The [receipt](50/native.json) includes the decision hashes, per-aircraft outcomes, validation counts and stage timings. All 34,394 synthetic shortages have eTRAC dates. A shortage can affect several jobs or share an affected job with another shortage. Hold counts below use one disposition per job.

| Evidence | Executable | Through-delivery forecast |
| --- | ---: | ---: |
| Jobs with slots | 70,143 | 214,697 conditional |
| Held for parts | 35,427 | 0 |
| Held for predecessors | 109,127 | 0 |
| Assignment segments | 93,969 | 283,990 |
| Work / in-process inspection / final QA phases assigned | 72,137 / 1,994 / 7,005 | 222,761 / 8,064 / 21,483 |
| Distinct named people | 2,646 | 2,852 |
| Virtual people assigned | 0 | 0 |
| Aircraft with supported finishes and costs | 10 | 50 conditional |
| Line and station pairs checked | 92 | 168 |
| Pool checks | 12,274 | 12,274 |
| Violations / required skips | 0 / 0 | 0 / 0 |

The forecast has 17 on-time lines and 33 late lines. The independent [price audit](audit.py) checked each customer, operator, minor model, CS744 date and local midnight. Forty lines used matched rates and ten used the flagged mean for the same minor model. Prorating exact daily rates over **264,590 late minutes** yields **$12,533,252.70** after rounding the total once. Forty executable finishes remain unknown. The forecast assumes timely material availability, predecessor completion and the modeled roster. It grants no release authority.

Both plans were independently validated against the immutable cut, including 956,932 dependency edges and a complete job census. The validators had no previous assignments to defend on this first cut. The duty check ran, but a missing tool feed left overlap on individual tools untested. The [three-shift study](shift_changes.md) separately checks prior plans. The forecast says nothing about a future job that has yet to be written. The worker used zero improvement moves and no optional solver. Both first passes exceeded their search shares. No minimum-cost proof is claimed.

### Elapsed time in the file benchmark

| Consecutive interval | Seconds |
| --- | ---: |
| First pull through promotion | 1,256.334 |
| Rebuild and independently check inputs | 624.913 |
| Executable including independent validation | 871.415 |
| Additional forecast including independent validation | 2,404.488 |
| **Sum from first pull** | **5,157.150** |
| Fixture setup and other worker overhead | 19.814 + 22.597 |
| **Whole worker** | **5,199.561** |

Peak worker RSS was 6,154 MiB. The forecast first pass used 1,025.443 s on neutral order and 1,057.404 s on economic reordering. These times sit inside the forecast interval. Rust enumerated 658,541 forecast start searches. The later admission, SQL and JSON changes are outside this measurement. The shared host and different inputs limit comparisons with the earlier missing-date study. No SQL signing, publication or browser step ran on this clock.

### Source and executable checkpoints

At [971.902 seconds from worker start](50/acquisition.json), including 19.814 s of synthetic generation, the worker at `9e36c37` was still persisting its first snapshot. More than 900 seconds had elapsed since the pull before either scheduler could start. The interim progress file includes timings only for completed stages. Native start search counts become available when scheduling runs.

[Admission finished](50/admitted.json) in 1,256.334 s, including 394.197 s storing the snapshot. The [verified reconstruction](50/replay.json) added 624.913 s. Together they took 1,881.247 s from first pull before scheduling. The reconstructed input contained 214,697 open jobs on 50 aircraft, 467,005 phases and 956,932 edges. This file-based diagnostic runs alongside other trials. The timing predates the new encoding, sealed-source, scalar validation and publication changes.

The [executable checkpoint](50/executable.json) reached independent validation with every released job represented, zero violations and zero required skips. Measured intervals from first pull sum to **2,752.662 s**. Preparation used 1,881.247 s (68.3%), executable planning after replay 831.684 s and independent validation 39.731 s. Rust enumerated candidate starts 215,268 times. The schedule counter includes replay, so count that interval once. This checkpoint excludes forecast, SQL publication and display.

### SQL deadline at full density

The [cold SQL run](pipeline-full/50/python.failure.json) at `1c9384e` used `--workload dated --sizes 50` with a **900 s** per-sample timeout. Preparing the synthetic upstream replica took 53.030 s outside the cut clock. The first worker timed out in `acquire_admit`. It never returned a verified snapshot or launched a scheduling worker. No plan was accepted or displayed. The 956.177 s outer runtime includes setup and shutdown. The progress timestamp of 767.478 s was the last memory observation. The largest observed source RSS was 3,654 MiB. That build had no partial source timings, so the exact substep is unknown.

The [second cold attempt](pipeline-full-repeat/50/python.failure.json) at `6f60f4d` loaded a fresh database with 214,697 released jobs. The updated worker recorded a 900.512 s elapsed checkpoint during acquisition. No worker launched to schedule, validate or publish a plan. The outer error was `SQL_UNAVAILABLE`. The evidence does not establish whether that code came from the interrupted operation or from SQL cleanup. The runner now records the original sample error before cleanup can replace it. Setup took 57.044 s and the observed source peak was 3,645 MiB.

| Completed source step in second attempt | Seconds |
| --- | ---: |
| Capture | 56.975 |
| Independent readback | 20.847 |
| Admission | 183.676 |
| Build snapshot | 200.299 |
| Prepare reporting rows and manifest | 75.428 |
| Persist gaps and complete source record | 78.274 |
| **Measured steps** | **615.499** |

The next step was snapshot storage. The remaining time includes uninstrumented startup and incomplete work. It cannot all be attributed to writing the snapshot. No snapshot verification, promotion or published display was established. Both runs were cold starts on separate disposable instances. Neither reached a recovery or repeat sample. Use `python -m evidence.30.dated.deadline` to recheck all three failures. A population verified while seeding the replica is separate from admission of the cut.

### Where the third full SQL run stopped

The [third cold run](pipeline-full-native/50/native.failure.json) used a clean checkout of `00ac3a6` and the optional protocol-3 wheel. The worker timed out during snapshot insertion at 900.209 s. The parent reported `SQL_UNAVAILABLE` afterward. This time the checkpoint preserved the original `BENCHMARK_TIMEOUT`. Setup took 44.028 s outside the clock. Peak observed source memory was 3,601 MiB.

| Work completed before interruption | Elapsed seconds |
| --- | ---: |
| Capture and independent readback | 51.123 + 22.207 |
| Admission and snapshot construction | 133.274 + 100.549 |
| Prepare reporting rows and finish the source record | 68.344 + 68.827 |
| **Source steps before storage** | **444.324** |
| Check seal and validate snapshot | 0.046 + 82.847 |
| Locked lookup, gzip and upload 202,468,971 bytes | 0.057 + 13.099 + 27.217 |
| Recompute reporting table manifest | 73.389 |
| **Storage before reporting rows** | **196.655** |
| **Reporting rows through last acknowledged batches** | **257.932** |

These nonoverlapping intervals account for 898.911 s. The rest includes startup, gaps between timers and incomplete work. The source worker recorded 2,000,912 Rust JSON encodings, 1,061 Python fallbacks and 33 packed blocks. The scheduler did not start. The fallback engine field cannot be used to infer which source operations ran. The host workload and the code differed across attempts.

| Table | Rows acknowledged | Batches | Elapsed seconds | Within that time, driver seconds |
| --- | ---: | ---: | ---: | ---: |
| Aircraft | 50 | 1 | 0.053 | 0.042 |
| Duration statistics | 91 | 1 | 0.041 | 0.032 |
| Jobs | 214,697 | 47 | 89.900 | 69.823 |
| Phases | 467,005 | 48 | 93.627 | 79.408 |
| Dependency edges | 375,602 of 956,932 | 75 | 74.311 | 61.332 |
| **Total so far** | **1,057,445** | **172** | **257.932** | **210.637** |

Driver calls include parameter handling, transport and SQL execution. They used 81.7% of reporting row time through that point. The [observer](../../../focus/simulation/snapshot_timing.py) records progress only after SQL returns the expected row count. These writes belong to one unfinished transaction. There is no evidence of a committed snapshot, promoted input, schedule, recovery or display. Keep those outcomes separate from the full file forecast and the smaller SQL studies.

## Reproduce

Run from `focus-app` in the verification environment. Use a new output path for each benchmark. The optional protocol-3 Rust wheel must already be installed to measure native work. Check actual calls in the receipt.

```sh
python -m pytest -q tests/integration/test_etrac_through_delivery.py tests/integration/test_dated_fleet.py \
  tests/bench/test_dated.py tests/bench/test_dated_pipeline.py evidence/30/dated/test_audit.py
python -m evidence.30.dated.reduced > /tmp/dated-reduced.json
python -m evidence.30.dated.audit evidence/30/dated/1/python.json --aircraft 1 --expect-engine python
python -m focus.cli benchmark --suite dated --sizes 50 --engine native --solver off \
  --max-moves 0 --runtime-limit 12000 --out /tmp/dated-forecast
python -m evidence.30.dated.audit /tmp/dated-forecast/50/native.json --expect-engine native
```

The audit validates archived fields against fixture dates and price tables. It does not rerun assignment-level checks. The benchmark invokes the independent plan validator before writing a successful receipt.

Use the [disposable SQL prerequisites](../../../docs/execution/SYNTHETIC_DEVELOPMENT.md#what-works-today). Run only on a dedicated local test machine with Docker and Chromium. Each invocation starts and stops its own isolated SQL Server. The demo and full-density profiles are distinct.

```bash
(
  set -euo pipefail
  source tools/disposable_sql.sh
  bash tools/verify_sql_server.sh
  export FOCUS_CONTRACT_SQL=1
  python -m focus.cli benchmark --suite pipeline --workload dated-demo --sizes 50 \
    --engine python --solver off --max-moves 0 --runtime-limit 2400 --out /tmp/dated-demo-sql
)
```

To repeat the reduced native study, keep `--workload dated-demo --sizes 50`, install the protocol-3 wheel, and use `--engine native --runtime-limit 900 --out /tmp/dated-demo-native`. Check the archived operation counters to confirm native execution.

For the one-aircraft SQL control use `--workload dated --sizes 1`. To reproduce the full-volume deadline test, substitute `--workload dated --sizes 50` and `--runtime-limit 900` and choose a fresh output directory. For the third attempt select `--engine native` with the wheel installed. A longer diagnostic timeout never changes the 900-second acceptance target.
