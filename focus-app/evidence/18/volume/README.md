# Stage 18 validation of one aircraft with 7,500 open jobs

A fresh independent FINAL check took **1.730 seconds** on the Stage 17 interwoven network. The original FINAL reused the validation indexes from the solve and took **1.272 seconds**. Both produced byte-identical canonical receipts with **zero violations and zero required skips**. The snapshot and decision digest matched the [Stage 17 reuse repeat](../../17/reuse/repeat.json).

## What was validated

The synthetic workload for line 1301 had 4,500 baseline tasks and 3,000 open rework tasks. It contained 15,008 phases, including releases, and 25,874 finish-to-start edges. Four positions each had four working days and equal task weights. The station identifiers were 700 and synthetic placeholders 9901, 9902 and 9903. A separate CS744 row sets the delivery deadline.

The EXECUTABLE candidate used 84 named synthetic people for 2,687 assignment segments and 4,017 duties. All 7,500 jobs remained in the inventory. The planner scheduled 2,146 and deferred 5,354. Of the deferrals, 1,971 reported no feasible crew placement, 12 had no eligible shift and 3,371 depended on unplaced predecessors. The high number of deferrals reflects this fixture's limited resources and the particular search settings. The run did not prove those jobs impossible to schedule.

The finish and resulting penalty remain **unknown**. The CS744 unload date of November 10, 2026 gives a local deadline of midnight starting November 13, after two full grace days. The Qatar Airways 787-10 has a model estimate from 11 observations. The known-cost subtotal has no eligible aircraft.

## Measured times

| Operation | Wall seconds |
| --- | ---: |
| Fixture setup | 0.545 |
| Acquire and admit | 35.042 |
| Rebuild from the sealed journal and verify | 39.752 |
| Build scheduling context | 0.449 |
| Solve, including two PATH checks and the cached FINAL | 30.372 |
| Repeat FINAL with newly built validation indexes | 1.730 |
| **Fixture start through repeat FINAL** | **107.922** |

The wall-clock total includes temporary workspace cleanup and timing boundaries. One Linux process used 100.302 CPU seconds on a shared host with other workloads. Its peak RSS reached 760,344 KiB (742.5 MiB) during the cut and stayed at that high-water mark through validation. The raw snapshot was 113,549,466 bytes. Peak RSS covers the full process. It does not isolate memory allocated by validation.

## Independent checks

The neutral and economic candidate paths each ran all 14 PATH groups. Both FINAL checks covered 15 required groups. E_COMMITMENT was vacuous because this first cut had no incumbent. V6 checked duty overlaps and recorded its tool subcheck as vacuous because the source supplies no tools. The other groups had positive item counts. The [record](volume.json) includes the complete fresh receipt, exact nanosecond timings, IDs, hashes, inventory and deferral categories.

| Fresh FINAL operation | Milliseconds |
| --- | ---: |
| Hash the candidate | 448.087 |
| Build independent input, including snapshot verification | 406.015 |
| V1, V3, V4, V5 assignments, calendars, windows and qualifications | 369.806 |
| V2, V9 precedence and parts | 143.329 |
| V6, V7, V8 duty, capacities and activation | 136.788 |
| E_ECONOMICS | 102.798 |
| E_INVENTORY | 99.842 |
| E_CAPABILITY | 15.147 |
| E_CS | 2.868 |
| E_COMMITMENT | 0.161 |
| E_LINEAGE | 0.036 |
| Other work including receipt creation | 5.285 |

## Reproduce

Run from `focus-app` on Linux with the project virtual environment. This replaces `volume.json` with a new measurement.

```bash
. .venv/bin/activate
PYTHONHASHSEED=0 python -m evidence.18.volume.bench
```

The [wrapper](bench.py) calls the same `load_position_cut` helper and workload profile as the Stage 17 trial. It runs one solve with ordinary slot reuse enabled, a 180-second solver budget, zero optional moves and repairs and the optional solver disabled. Its observer calls the real validator and confirms that the solver reuses one validation input for its three calls. A fourth validation rebuilds indexes from the immutable snapshot. Receipt equality is measured against the exact candidate in the same process. New solves may include different timestamps or timings.

This test covers one synthetic aircraft under high load. It omits publication, readback, dispatch and display. No live throughput or whole-fleet timing follows from this measurement.
