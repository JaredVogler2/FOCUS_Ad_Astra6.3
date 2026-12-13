# Released work and aircraft station loads

A job appears in the source when released. According to [D-39](../../../docs/execution/OWNER_REQUIREMENTS.md), that normally happens roughly one month before its control station loads. Each actual cut governs what can be planned. A station load is the earliest possible start for its own line and station. A job visible early can reserve future resources. An unfinished job from an earlier position stays in scope. Verified completions can satisfy dependencies. A minor-model template alone cannot create a new work order.

The scheduler takes the latest applicable lower bound from the cut, station load, first available time, predecessor releases, parts and other constraints. Crew, inspections, shared resources and calendars can move the start later. [Boundary tests](../../../tests/integration/test_line_cs_release.py) exercised two cuts, two plans, three stations, two lines, overnight shifts, unfinished work and first-available rounding. Moving an assignment one minute before the binding gate failed independent validation. [Zero-lag FINISH <= START](../pnet_reuse/README.md#finish-to-start-at-the-exact-minute) permits equality.

## What was measured

All counts below are synthetic. For this experiment, 50 aircraft entered position 0 between 12 working days before and 22 working days after the first observation. Each position lasts four working days. Baseline work appears 30 local calendar days before its own load. The lead is configurable in the synthetic source. Rework is written in four cohorts during the position. This distribution is an experiment. Actual release and defect records take precedence. The fixture uses midnight in America/New_York for resolved load dates. Confirm the live date and time semantics before rollout.

The same 50 lines retain their identities, calendars, roster and model rules across three observations. The [source audit](arrivals.json) compares every released identifier, parent, station and source ordinal. It deliberately records no completions, so the accumulated backlog is conservative.

| Local cut | Visible jobs | Load reached | Awaiting station load | New since prior cut | Written rework included |
|---|---:|---:|---:|---:|---:|
| Oct 26 | 214,697 | 72,947 | 141,750 | — | 25,697 |
| Nov 2 | 258,386 | 126,761 | 131,625 | 43,689 | 46,886 |
| Nov 25 | 345,198 | 309,198 | 36,000 | 86,812 | 120,198 |

These are population checks. The first cut contains 189,000 baseline jobs and 25,697 written repairs. Another 36,000 baseline jobs and 124,303 possible future repairs are outside that cut. Reaching load alone cannot prove eligibility. The rest of the job-specific source records follow the same visibility rule. The full reusable minor-model PNET stays available. The separate [stress fixture](../production/50/executable.json) retains its full 375,000 jobs. Receipt validation independently reconciles the staggered census and prevents substitution for that fixture.

## Selecting inputs before scheduling

A [paired comparison](selection.json) measured job generation on all 50 synthetic lines. The previous traversal created all 375,000 potential jobs and checked visibility before emitting rows. The [revised generator](../../../focus/simulation/production_workload.py) uses the line’s visible positions and written repair cohorts while constructing task objects for job-level feeds. It retains the original lifetime ordinal of every order and draws repair parents in their original sequence. Full-population kit membership and roster assumptions are still prepared separately. Rework-only feeds bypass baseline objects. The earlier schedule and SQL measurements predate this change.

The [comparison](selection.py) checked equality of every ordered task and index, then measured six alternating pairs on the same host. Median CPU to traverse the 214,697-job selected inventory fell from 1,131.3 to 460.4 ms. Traversing the 25,697 written repairs alone took 77.2 ms versus 696.3 ms. The control uses the current whole-population iterator with the original visibility filter. This measurement excludes row serialization, SQL Server, admission, scheduling and display. It does not close the end-to-end performance gap.

## Scheduling checks

The [reduced 50-aircraft run](reduced50.json) used 64 baseline tasks and 40 possible repairs per aircraft. It captured 3,040 released jobs and 10,895 edges. It took 74.227 seconds through fixture preparation, admission and reconstruction, 10.311 seconds for executable and 12.213 seconds for forecast. Total elapsed was 96.818 seconds, peak RSS 796,124 KiB. The executable placed 2,299 jobs with 571 named people and recorded 741 blocked. The forecast placed 2,941 conditionally and recorded 99 blocked. Each covered all released jobs with zero violations and zero required skips. This diagnostic used the optional Rust start sweep, Python crew allocation and independent FINAL. It excluded publication and display.

At full per-aircraft density the [Python](1/python.md) and [opt-in Rust](1/native.md) CLI benchmarks agreed on the one-aircraft cut, decision digests, delivery records, objectives and independent check counts. Both saw 4,688 jobs, including 188 written repairs. They scheduled 442 executable jobs and reported 4,246 blocked, with 4,688 conditional in forecast. Both passed FINAL. Rust executed 1,226 and 11,752 start sweeps. Neither used framed dictionaries at this size. Elapsed times were 74.229 and 139.568 seconds respectively on a shared host with uneven concurrent load. The acquisition step also changed substantially. Each is one observation. Use the [fixed-clock parity comparison](../native/dispatch.jsonl) for byte-level equivalence without elapsed-time changes. These development runs record the parent revision, dirty status and source hashes.

A [separate shift lookup trial](seek.log) compared 12,000 release bounds across 50 lines on 120-day calendars. Median CPU fell from 110.830 to 74.849 ms, using a prefix maximum and binary search to skip shifts already closed. It matched the same shifts, work segments and failures as the linear reference. The probe used a trivial booking callback. [Shared crew search](../free_geometry/README.md) was measured independently.

## New arrivals between shifts

[Two successive pre-shift cuts](../../../tests/integration/test_arriving_successor.py) exercised the same model-9 A → B rule on two lines. Three jobs existed on the first cut. The second B entered on the next cut. On one line A finished after B’s station loaded. On the other line the station load occurred later than A’s finish. Both plans placed each B at the later of these two bounds. A one-minute advance failed the relevant independent check on both lines. Revalidating the first plan against its original source still passed.

On Aircraft Detail, the Station loads table uses only jobs in the viewer’s scope and the accepted cutoff. It counts all released jobs in scope, including completed anchors. Load reached is a time comparison. It does not certify readiness or actual station entry.

## Six shifts with new work

A [reduced 50-aircraft study](simulation/fleet50.json) used 16 baseline orders and eight possible repairs per line, plus defects arising on the simulated floor. Each of six pre-shift cuts ran both plans. The 12 independent FINAL results passed with zero violations and zero required skips. Each purpose used a full solve at the first shift of each day and repair on the other four shifts. All 12 decision digests matched on a second run. This exercise used SQLite for research records, simulated shift clocks and no optional neighborhood or repair moves. It does not measure the publication deadline.

| Shift | Released orders including completions | New baseline | New repair cohort | New floor defects visible | Open | Completed |
|---|---:|---:|---:|---:|---:|---:|
| Oct 26 S1 | 750 | 672 | 78 | 0 | 750 | 0 |
| Oct 26 S2 | 751 | 0 | 0 | 1 | 668 | 83 |
| Oct 26 S3 | 752 | 0 | 0 | 1 | 658 | 94 |
| Oct 27 S1 | 785 | 20 | 12 | 1 | 651 | 134 |
| Oct 27 S2 | 785 | 0 | 0 | 0 | 631 | 154 |
| Oct 27 S3 | 785 | 0 | 0 | 0 | 606 | 179 |

The [audit](simulation/verify_fleet.py) checked every carried job and completion in both purposes. No completed job reopened. The first cut scheduled 499 jobs and marked 251 blocked. The last cut scheduled 322, marked 203 blocked, deferred 81 and retained 179 verified completions. A known price cannot establish a cost without a finish. The last forecast’s coverage is in the receipt. All projections concern only jobs known at that cut.

The same audit matched all 186 team-shift records against their executable plan and goal identity, including 98 empty obligations. Each of 536 frozen performance units matched the actual results by identifier, phase, aircraft, tier and standard minutes. These were 302 earned, 165 missed and 69 done before their shift. Counts are credit units, which can span segments of a job. These synthetic outcomes cannot establish workforce performance.

[A separate zero-lead study](simulation/observations.json) deliberately exhausted all open work in the first shift. The simulator kept two completed orders, ran two shifts with no active line and resumed on the next written repair. The [release tests](../../../tests/unit/test_floor_releases.py) also cover a received kit, a delayed kit and a change recorded after cutoff. The shared-kit rule belongs to the synthetic generator.

Use a fresh local output path for each run. The static stress profile remains available by omitting `--release-lead-days`. The release count columns distinguish first appearances drawn from the fixture (`released_baseline`, `released_rework`) and defects written during simulated execution (`new_floor_rework`).

```bash
python -m focus.sim.runner --db /tmp/rolling50q.db --aircraft 50 --days 2 --baseline-tasks 16 --rework-tasks 8 --release-lead-days 30 --horizon-days 70 --max-moves 0 --max-repairs 0 --seed 2601027 > /tmp/rolling50q.json
PYTHONPATH=. python -B evidence/30/staggered/simulation/verify_fleet.py /tmp/rolling50q.db /tmp/rolling50q.json
PYTHONPATH=. python -B evidence/30/staggered/simulation/replay.py
```

## Timed SQL Server and browser runs

The [one-aircraft SQL report](pipeline/1/python.md) and [receipt](pipeline/1/python.json) cover the first 4,688 released jobs at full per-line density. The 1,313 that had reached station load included 188 repairs. The other 3,375 awaited load. A disposable SQL Server 2022 hosted the source and target tables. Each run used new application scope and separate credentials for the roles. A restricted manager loaded the published fleet in Chromium after executable and forecast processing. All three complete runs matched both decision digests and independent validation passed with zero violations and zero required skips. The second run interrupted the signer after durable acceptance and verified an unchanged replay.

| Run | Executable finalized, minutes from cut | Cut to authorized display, seconds |
|---|---:|---:|
| Cold | 2.18 | 289.679 |
| Warm with signer recovery | 2.64 | 291.434 |
| Warm | 3.43 | 367.088 |

The executable placed 442 jobs and explicitly blocked 4,246. Parts had not arrived for 891 and an unexecutable predecessor held up 3,355. Its finish and delay cost remained unknown. The forecast placed 4,688 conditionally. The cut had a price and a CS744 date. The SQL window records 555 frozen units across 12 goals. Process peaks ranged from 48 MiB for retention to 571 MiB for source. The web worker reached 64 MiB. These are individual Python worker high-water marks and exclude the database server and Chromium children.

All runs used a shared development host with concurrent fleet trials. The isolated study disabled the optional solver and neighborhood moves, and flagged missing cost steering on the executable and a forecast first pass over its internal budget. The SQL Server lease clock uses real UTC, producing a recorded acquisition clock mismatch against the synthetic cut. Display timing uses one monotonic timeline from the earlier of cut or first pull. Upstream connection, pre-seeding and company network timing remain open. The source revision was a development checkout with changes in progress. The executable and forecast decisions matched the independent [fixture CLI](1/python.json). These results cannot establish the 50-aircraft deadline.

### How much elapsed time did scheduling use?

In the SQL study, the two scheduling workers accounted for **16.8% to 22.6%** of cut-to-browser time. This measures each worker from launch through exit, including opening the accepted inputs. The separate validation and staging workers together took at least twice as long as both scheduling workers in two samples, and almost twice as long in the third. These measurements support prioritizing data movement and repeated reconstruction alongside solver improvements. They do not establish the same proportions for 50 aircraft.

| Elapsed seconds from worker timings | Cold | Recovery | Warm |
|---|---:|---:|---:|
| Acquisition | 58.321 | 82.230 | 84.600 |
| Both scheduling workers | 56.371 | 49.036 | 82.874 |
| Independent validation workers | 61.498 | 47.216 | 78.587 |
| Staging and readback | 62.803 | 61.573 | 81.497 |
| Scheduling share of cut to display | 19.5% | 16.8% | 22.6% |

These rows do not add to the complete window. Other elapsed time includes signing, publication, audit and browser work. For each [sample](pipeline/1/python.json) sum the executable and forecast `timings` entries’ `wall_ms` per step. Divide the scheduling sum in seconds by `engineering.elapsed_seconds`. Keep the actual shift clock separate from the SQL lease timestamps.

## Full 50-aircraft pre-shift timing

The [worker observation](50/acquisition.json) and [completed storage interval](50/stored.json) are from a clean checkout of `9c1b912`, the synthetic 214,697-job profile, opt-in native benchmark and an 8,100,000 KiB address limit. The first seven completed acquisition intervals alone totaled **1,218.701 seconds**, excluding 21.013 seconds of fixture generation. Snapshot storage and projection writes took 515.499 seconds. The 900-second goal was already missed before independent verification, scheduling and display. This is a local file-backed journal, distinct from the one-aircraft SQL experiment. Do not project these times onto a company database. This version refreshed Rust counts only after replay. A subsequent change refreshes counters and elapsed time at each processing step.

The [promoted source receipt](50/admitted.json) recorded **1,345.636 seconds from first pull through promotion**, or 22 minutes 26 seconds. Independent reconstruction, planning, acceptance and display are outside this interval. The high-water mark observed at the checkpoint was 4,252 MiB. The following table includes the remaining acquisition time attributable to promotion and measurement overhead. This shared host also ran a full stress trial, a one-aircraft SQL benchmark and local tests during part of the interval.

| Completed step | Elapsed seconds |
|---|---:|
| Capture | 63.140 |
| Readback | 22.557 |
| Admission | 212.908 |
| Snapshot construction | 168.257 |
| Projection preparation | 148.071 |
| Source sealing | 88.269 |
| Snapshot and projection storage | 515.499 |
| Projection verification | 89.118 |
| Remaining acquisition time | 37.817 |
| **Total** | **1,345.636** |

The [independent replay](50/replay.json) took another **587.414 seconds** to reconstruct the sealed input and verify the stored data. It recovered 214,697 open jobs, 956,932 edges and 467,005 phases across all 50 aircraft. The two consecutive intervals total **1,933.050 seconds** (32 minutes 13 seconds) before the first scheduling pass. Peak worker RSS to that point was 4,265 MiB. This excludes fixture generation, scheduling, independent plan validation, SQL publication and display.

The replay record captures a stage transition at `schedule_executable`. The frame counters show 66 native encodes and 33 restores. The engine summary in this revision updates after a scheduling pass. The checkpoint cannot establish Rust scheduling performance or a validated plan.

The [executable checkpoint](50/executable.json) passed independent FINAL with complete inventory, zero violations and zero required skips. After replay, scheduling took 646.098 s and validation took 30.843 s. This puts the elapsed time from first pull through executable validation at **2,609.991 s** (43 minutes 30 seconds). The two input stages consumed 74.1% of this window. Peak worker RSS reached 4,377 MiB. The scheduler used Rust for 215,268 candidate-start sweeps and Python for crew selection and booking. No paired comparison of engines at this size is available.

To reproduce the total from `stages_ms`, add `acquire_admit`, `schedule` and `final_validation`. The [timing code](../../../focus/simulation/benchmark.py) includes `rebuild_and_verify` in `schedule`. Subtract replay once to isolate the 646.098 s of planning. The record ends at the start of the forecast and contains no publication or authorized dashboard timing.

### Both plans validated on 50 aircraft

The [completed benchmark](50/native.md) and [full receipt](50/native.json) at `9c1b912` cover the same 214,697 released orders. Both passed independent FINAL with complete inventory, zero violations and zero required checks skipped. The executable decision digest matches the earlier checkpoint. The full worker took **4,550.856 seconds** (75 minutes 51 seconds) including fixture setup, and peaked at **6,030 MiB**. SQL publication and browser delivery remain unmeasured at this density.

| Non-overlapping worker intervals | Seconds |
| --- | ---: |
| Generate fixture | 21.013 |
| Acquire, admit and promote the input | 1,345.636 |
| Reconstruct and verify the input once | 587.414 |
| Executable planning after replay | 646.098 |
| Independent executable validation | 30.843 |
| Forecast planning after replay | 1,788.939 |
| Independent forecast validation | 119.504 |
| Other elapsed time outside these intervals | 11.409 |
| **Total worker elapsed** | **4,550.856** |

The worker timer spans fixture preparation through completion of both purposes. Its residual includes setup, teardown and reporting overhead inside that interval. The two purpose-specific `schedule` fields each include the same 587.414 s replay. Count it once for the overall timing. Peak worker RSS excludes any database or web tier. The Rust extension ran 215,268 executable and 628,765 forecast start sweeps. Python handled crew selection, bookings, cost calculations and independent checks. The optional solver and improvement moves were disabled. Both first passes exceeded their 30-second internal budgets. The plans demonstrate constraint coverage under these settings. Global cost optimality remains unproven.

| Outcome | Executable | Forecast |
| --- | ---: | ---: |
| Scheduled with verified prerequisites | 70,143 | — |
| Scheduled conditionally | — | 202,805 |
| Part not received | 31,085 | 0 |
| Part release unknown | 5 | 5 |
| Predecessor cannot execute | 101,577 | 0 |
| Predecessor cannot be scheduled | 11,887 | 11,887 |
| **Orders accounted for** | **214,697** | **214,697** |
| Named crew members | 2,646 | 2,854 |
| Aircraft with a finish estimate | 10 | 45 conditional |
| Aircraft with an unknown finish | 40 | 5 |

Each blocked order has one recorded reason. The predecessor counts include downstream effects. They do not represent independent root causes. The forecast places 132,662 more jobs than the executable plan. Conditional placements alone cannot authorize dispatch.

All 50 aircraft had rates, including ten same-model averages. Of the 45 conditional finishes, 29 were late by a combined 226,750 minutes. The [offline check](../check_performance.py) computes each cost as the daily rate times the positive delay in minutes divided by 1,440. The conditional subtotal was **$10,788,023.06** after summing exact fractions and rounding once. Five unknown finishes have unknown penalties. This subtotal is a synthetic scenario result for released jobs only. Future releases, rework and actual parts receipts can change it.

## Reproduce

Use the project Python environment with the optional prebuilt [protocol 3 wheel](../../../docs/execution/NATIVE_DECISION.md#reproduction) installed for native calls. Each CLI benchmark starts a child with a restricted environment. With the wheel absent a native request records Python fallback. These commands run the scheduler without publishing a plan.

```bash
PYTHONPATH=. python -B evidence/30/staggered/inventory.py
PYTHONPATH=. python -B evidence/30/staggered/selection.py
PYTHONPATH=. python -B evidence/30/staggered/seek.py
PYTHONPATH=. python -B evidence/30/staggered/solve.py
python -m focus.cli benchmark --suite staggered --sizes 1 --engine both --solver off --max-moves 0 --out /tmp/staggered-1
(ulimit -v 8100000 && python -m focus.cli benchmark --suite staggered --sizes 50 --engine native --solver off --max-moves 0 --runtime-limit 12000 --out /tmp/staggered-50)
```

For the separate SQL and browser experiment, use a disposable loopback SQL Server 2022 and the project environment with Chromium installed. Only the disposable replica is written. Omitting `--workload staggered` retains the full stress workload.

```bash
(
    set -euo pipefail
    source tools/disposable_sql.sh
    bash tools/verify_sql_server.sh
    export FOCUS_CONTRACT_SQL=1
    python -m focus.cli benchmark --suite pipeline --workload staggered --sizes 1 --engine python --solver off --max-moves 0 --runtime-limit 1200 --out /tmp/releasedsql30
    FOCUS_SQL_BENCHMARK_RECEIPT=/tmp/releasedsql30/1/python.json python -m pytest -q tests/bench/test_pipeline_suite.py::test_window_measured_to_finalize
)
```

The full staggered 50-aircraft cut still needs end-to-end timing through authorized display. The planning clock and scoring rules are unchanged. No calendar lookahead filter is applied to production rows.
