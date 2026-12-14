# Getting a 50-aircraft plan to the floor before shift start

**December 14, 2026 · Synthetic engineering results · Stage 30 open**

FOCUS has scheduled every released job on a 50-aircraft cut with complete part estimates. It has yet to publish that workload before shift start. **Keep the full delivery forecast and show shorter windows for near-term decisions.** Two weeks of scheduling left 41 aircraft without finishes in the comparison. The largest opportunity to shorten the pre-shift path is to reduce repeated preparation and reconstruction of the same data. Both major scheduling passes also need to get faster.

[Explore the studies](https://focus-ad-astra.vercel.app/#risk) · [Technical README](../../../README.md#technical-optimization-and-performance) · [Evidence and reproduction](../../evidence/30/REPORT.md) · [Planning rules](GOALS.md)

## Latest controlled comparisons

* [The signed-in lead and manager screens](../../evidence/30/board_time/README.md) showed **44 crew assignments in 1.424 s** and **50 aircraft in 3.241 s** from navigation. From the data cut, those screens were verified at 296.420 s and 453.339 s. This synthetic cycle covered 11,588 released jobs, including 1,646 dated shortages. The full-density deadline remains open.

* [120 signed-in browser visits](../../evidence/30/browser_overlap/README.md) on 375,000 synthetic SQL outcomes put the median grade at 0.693 s, first 50 jobs at 1.617 s, reload at 0.332 s, page two at 0.154 s and direct bookmark to page 7,500 at 1.576 s. Reusing the idle connection only for the current request cut openings from 210 to 55 over 20 visits. Showing the score first was faster at the median than starting both requests together.
* [Outcome filters and adjacent pages](../../evidence/30/filter_sql/README.md) preserved the same current attempts, including completed and excused minutes in the missed view. Four SQL API requests took 0.936–1.852 s versus 11.768–17.564 s for the former complete stream. The [earlier signed-in study](../../evidence/30/browser_sql/README.md) illustrates how much cold timing can vary under host contention.
* [One-aircraft insert trials](../../evidence/30/write_sql/README.md) verified both snapshots and the prior table while the writer held uncommitted changes. Keep the regular writer until table locks have been exercised with multiple writers and cleanup.
* [Crew transfer checks](../../evidence/30/ledger_fast/README.md) used 9.5% less placement CPU on 6,000 jobs in a shared team. [Grouped canonical plan reads](../../evidence/30/publication_frame/README.md) reduced parser CPU by 24.2–32.6%, with mixed complete-reader results. No combined fleet speedup is inferred.

* [First useful screen](../../evidence/30/dashboard_speed/README.md) measured cold p95 of 0.631 s to a grade, 0.964 s to the first 50 historical job and aircraft groups and 0.477 s after a page change. The [SQL comparison](../../evidence/30/dashboard_sql/README.md) separately covers 30 teams over 92 production days. Neither includes the pre-shift solve.
* [Local incremental history](../../evidence/30/refresh_next/README.md) matched an independent export of 213,897 active orders on 50 aircraft. The change exchange used 94.66% fewer bytes. Median apply and verification took 1.164 s after the initial snapshot. Producer confirmation generation cost another 8.007 s in a separate measurement.
* [Checked bulk copy](../../evidence/30/bcp_sql/README.md) failed to establish a writing advantage. Keep the existing writer. [Assignment decoding](../../evidence/30/incumbent_decode/README.md) roughly halved CPU in the incumbent reader on reduced synthetic publications.
* [Five grading splits](../../evidence/30/weights_next/README.md) changed two of 271 scored synthetic team-shifts. In 432 constrained windows, the highest-scoring choices under 70/30 and 75/25 gave the same modeled cost in 416 cases with equal tie handling. The owner subsequently chose 60/40 for the demonstration. All five missed some economically critical work.
* [23,176 jobs on two fresh SQL instances](../../evidence/30/double_sql/README.md) reached the manager in 630.347 and 689.377 s. The second run resumed an interrupted signer. All 16 validation records showed zero violations and zero required skips. Both forecasts covered every released job. This is 11.3% of the full CS722 release count.
* [Typed candidate reads](../../evidence/30/plan_decode/README.md) reduced median in-memory CPU by 24.6–36.9% on smaller candidates. [Paged historical job results](../../evidence/30/job_pages/README.md) handled 375,000 generated pairs at 28,816 KiB peak process RSS, excluding SQL retrieval.
* [Two six-shift simulations](../../evidence/30/binding_next/README.md) retained 372 team-shift results. Replacing historical priority with the latest label would misstate 75 earlier units. [Priority review](../../evidence/30/priority_view/README.md) exposes misses under a high demonstration score.
* [Two SQL reads by one staging worker](../../evidence/30/stage_sql/README.md) preserved identical plan decisions and reduced the second snapshot check to 3.275 s including retrieval. Manager display took 442.989 s with 11,588 jobs.

* [Event replay and approved relief](../../evidence/30/credit_next/README.md) took a median 17.145 s across 375,000 frozen units. Previous median 26.730 s. Identical team components, job evidence and pooled scores in all comparisons.
* [Dependency reuse](../../evidence/30/edge_next/README.md) reconstructed 22,387 edges using 97.16% fewer raw JSON bytes on a second offline cut. [Smaller SQL batches](../../evidence/30/typed_sql/README.md) offered limited improvement. Neither changes the current SQL writer.

* [Fresh and repeat SQL cycles](../../evidence/30/repeat_sql/README.md) reached authorized manager views at 562.861 and 450.575 s on 11,588 jobs. A signer interruption on the second run recovered without revealing a partial plan. All 16 proofs passed. The independent reader reconciled 50 forecasts with 14,770 assignments and $6,774,996.32 of conditional penalties per run.
* [Quarterly performance](../../evidence/30/grade_sql/README.md) required 3.783 s on the first business-unit query and a median of 41 ms for identical repeats on 8,280 team-shifts. The [management view](../../evidence/30/grade_view/README.md) shows one pooled demonstration grade. [Repricing inspections](../../evidence/30/points_next/REBOOK.md) illustrates how fixed points can reverse economic preference.

* [Four times the earlier SQL demonstration volume](../../evidence/30/denser_sql/README.md) reached authorized views at 273.147 and 446.470 s. This test had 11,588 jobs on 50 aircraft, 5.66% of the full CS722 cut. [Crash recovery probes](../../evidence/30/seal_sql/README.md) used separate one-aircraft cuts. [Rare qualification coverage](../../evidence/30/placement_next/README.md) reduced median placement CPU by 9.1% in a 30-team study.
* [Scoring arithmetic](../../evidence/30/points_next/SCALE.md) streamed 375,000 facts in a median 2.108 s. No scheduler call is needed for a frozen-plan grade. The separate three-price experiment preserved cost order and lost useful execution distinctions when rounded. Keep economic investigations outside the shift window.

* [Parallel readiness writes](../../evidence/30/parallel_sql/README.md) reduced the combined preparation and write interval by 31.5% on one aircraft. Forced rollbacks and an ordinary serial commit checked the same input. Even eliminating all 91.475 s of readiness batch time on the full CS722 run would leave 1,048.778 s of acquisition before scheduling.

* [Qualification coverage and Rust start searches](../../evidence/30/solver_next/README.md) reduced median forecast placement CPU from 3.034 to 2.150 s for 5,794 jobs on 50 aircraft. The single executable solve took 19.832 s versus 19.727 s originally. The forecast took 27.107 s versus 46.733 s. All decisions matched. A full-density timing cannot be inferred.
* [Two source cuts](../../evidence/30/reuse_sql/README.md) demonstrate version advancement, no-op replay, retained readback and a slower copy alternative. The largest issue remains 16,444 changed edge values out of 22,004 older rows. Check the cost of preparing and validating evidence separately from storage. [Faster reference construction](../../evidence/30/admit_next/README.md) saved 45.2% of median CPU in that operation, with mixed results across full admission.
* [Two shifts sharing a delivery ledger](../../evidence/30/points_next/RECURRING.md) kept 50 aircraft in each downstream comparison with a same-line prerequisite. [Point allocation](../../evidence/30/points_next/CREDIT.md) is an offline explanation of a small verified outcome and adds no pre-shift work.

## What must be ready

One planning cycle starts 20 minutes before each shift. Track three milestones on a common clock.

1. For operations, the [20-minute publication rule](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#3-the-20-minute-window) measures cut to executable finalization. The signed read model and frozen goals must be current by shift start. A separate dispatch check still verifies readiness.
2. Aim for **900 s from the earlier of first pull and cut to an authorized, usable display**. Count queuing, the upstream loader, calculation, validation, staged readback, approval, publication, recovery and the first rendered view. Record the actual shift start independently.
3. Record through-delivery coverage, cost, validation and publication for the forecast from the same cut. The executable can publish first. Report both-ready time as well. The reduced SQL tests time a manager display after both plans. An old forecast must carry its original timestamp.

## Where the time goes

The [file run](../../evidence/30/dated/50/native.md) at `9e36c37` used CPython 3.12.14 and the optional Rust start search on a shared Linux Xeon Platinum 8573C host with 4 vCPU and 16 GiB. Peak worker RSS was 6,154 MiB. At 05:40 Eastern on October 26 the source had 214,697 open jobs, 467,005 phases and 956,932 edges across 50 aircraft. The scenario assumed all 34,394 shortages had eTRAC dates. It lacked individual tool records and a prior plan.

| Consecutive file intervals | Seconds | What the result means |
| --- | ---: | --- |
| First pull to promotion | 1,256.334 | Exceeded 20 minutes before any assignment |
| Independent reconstruction | 624.913 | Input total reached 1,881.247 s |
| Executable and final validation | 871.415 | 70,143 placed, 35,427 waiting for parts and 109,127 for predecessors |
| Additional forecast and final validation | 2,404.488 | All 214,697 placed conditionally with 2,852 named people |
| **First pull through both validations** | **5,157.150** | Excludes SQL, signing, acceptance and display |

The worker including setup took 5,199.561 s. On this run, meeting 900 s with the same sequence would require **at least 3.06×** acceleration through executable validation alone or **5.73×** through both validations. Even 1,200 s would require 4.30× for both. These ratios divide measured work by the entire allowance. Publication and display still need time. The file and SQL experiments use different storage paths.

The [three SQL Server attempts](../../evidence/30/dated/README.md#sql-deadline-at-full-density) at this density all exhausted 900 s before scheduling. At `00ac3a6`, capture and readback took 73.330 s within 444.324 s before storage. Another 196.655 s covered checks, compression and snapshot upload. Of the next 257.932 s spent writing reporting rows, 210.637 s elapsed in driver calls. SQL had acknowledged only 375,602 of 956,932 edges and the source transaction had yet to commit. These trials cannot identify production network or database throughput.

The [reduced SQL run](../../evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) at `3602dcf` used 3,040 jobs on 50 aircraft, about 1.4% of released volume. Cold, recovered and warm displays took 196.006, 201.173 and 239.011 s. Each reconciled 1,074 frozen units and 92 goals. Rust accelerated selected operations. One app process reused authenticated input under separate scheduling and validation leases. Synthetic and database clocks differed, upstream setup was outside the timer and the machine was shared. Do not extrapolate those times to a full fleet.

### CS722 at full volume

The [fourth SQL attempt](../../evidence/30/board_next/README.md#full-cs722-deadline) used 204,675 released jobs. It missed the 900-second deadline in reporting writes. Capture through sealed source took 386.959 s. Measured storage work before reporting inserts took 115.742 s. The host ran out of space during the writes. Acknowledgements for 1,997,897 rows do not prove commit. The SQL comparison on [36,940 rows](../../evidence/30/set_insert/README.md) showed no consistent benefit from a temporary heap. Prioritize reducing repeated preparation and providing space for the data and log on the next full trial.

On the separate lifetime sizing envelope an [independent Rust verifier](../../evidence/30/fragment_next/README.md) reduced generic read time 107.007 → 50.047 s. The next SQL experiment must separately time authenticated stored readback, the scheduling and validation workers, and both displays. Do not subtract the observed 57 seconds from the different full SQL workload.

The [full SQL source diagnostic](../../evidence/30/storage_sql/CAPACITY.md) completed with 204,675 released jobs. All 2,577,859 projection rows were committed, stored data verified, source version 1 promoted and the request replayed without duplicate writes. This used PAGE compression, accelerated recovery, checkpoints and a 1,860 s diagnostic lease. At 900 s, only 1,857,897 reporting rows were acknowledged in the open transaction. Sampled free disk remained above 8.32 GiB.

From the synthetic cut to source worker return took **1,140.253 s**, including 508.535 s in projection writes, 91.475 s in readiness gap inserts and 114.350 s in stored verification. Even if the two write costs vanished entirely, the same remaining work would take 540.243 s. The input allocation is 240 s. Test reuse of a verified prior cut together with fresh queries and a full inventory reconciliation. Report changes in data, calendars, dependencies and eligibility separately from SQL transfer improvements.

[Storage measurements](../../evidence/30/storage_sql/README.md) on five aircraft found 42.6% fewer used pages and an 8.4 s longer elapsed time with PAGE. [Ordering and locks](../../evidence/30/index_next/README.md) warrant testing for concurrent users. [Break-aware search](../../evidence/30/slot_next/README.md) preserved decisions and checks across eight reduced solves but had mixed performance with 30 teams. [Snapshot encoding](../../evidence/30/cut_next/README.md) preserved all canonical bytes and did not establish a wall-time improvement.

[SQL dependency evidence](../../evidence/30/edge_sql/README.md) took 47.7% fewer JSON bytes with a batch dictionary on one synthetic aircraft. Median time increased from 2.356 to 2.809 seconds across four writes per layout. Ordering the reconstructed rows gave 2.523 seconds. Retain the direct path. All 16 complete reads and rollbacks passed.

### Input recovery and scheduling cost

A [five-aircraft interruption trial](../../evidence/30/recovery_next/README.md) placed a failure between the last reporting insert and commit in two disposable SQL databases. The source remained sealed, all snapshot writes rolled back and both retries verified all 35 reporting tables. Accelerated database recovery reduced sampled log allocation from 1,096 to 328 MiB in this comparison. Total time through recovery was 198.486 s without it and 199.343 s with it. Measure the log, version storage, tempdb and space left during a larger run before extrapolating. Index-ordered verification saved time on edges and took longer on jobs and phases. The three combined averages differed by less than 2%.

[Immediate booking](../../evidence/30/immediate_next/README.md) removed repeated checks of the same first crew inside one placement transaction. Median placement CPU fell 6.9% on each of two small workloads. [Cyclic collection experiments](../../evidence/30/collection_next/README.md) covered 5,794 and 11,588 jobs on 50 aircraft. Raising one threshold only in disposable workers reduced forecast CPU by 13.3% and 26.5% respectively. The displayed peak resident memory rose by less than 0.5 MiB in each comparison. This result needs confirmation on full inputs and long-running workers. Do not add these separate measurements to estimate time to publication.

### Timing the earlier lead display

The [team board trials](../../evidence/30/board_next/README.md) started with the same 20-minute lead and recorded separate times through executable finalization, verified lead assignments and the manager view. In the cold CS722 case these were 127.135, 149.998 and 217.228 s. The manager display includes all team checks as well as the forecast. Across cold, recovery and repeat, the lead saw 14 ready assignments and 22 waiting for one or more reasons. The baseline covered 906 work units. The authenticated application and the [public summary](https://focus-ad-astra.vercel.app/#readiness) serve different audiences.

Only 2,897 jobs are in this trial. The [binary SQL transfer](../../evidence/30/binary_next/README.md), [duty ranking cache](../../evidence/30/rank_next/README.md) and [shared dictionary reader](../../evidence/30/window_next/README.md) have separate measured results. Only a full cut can establish how much the combined changes save.

A [third reduced run](../../evidence/30/board_next/README.md#three-reduced-cycles-with-a-resident-app-process) independently rechecked one reconstructed input across app steps. Lead displays took 131.781, 125.295 and 123.331 seconds. Both plans reached management in 205.065, 185.903 and 189.605 seconds. All 24 validation records were clean. This does not settle timing at the full CS722 volume.

## Why the last weeks still matter

| Experiment | Finding | Decision |
| --- | --- | --- |
| [Count all released work](../../evidence/30/horizon/README.md#full-density-release-census) | 72,947 had reached load. The remaining 141,750 were already visible. A 21-day load filter drops 50,625 jobs and 11 complete lines. | Use release to define inventory. Enforce station load at placement. |
| [Limit starts on the reduced cut](../../evidence/30/horizon/README.md#paired-scheduling-trial) | At 14 / 21 days, scheduling and validation fell from 20.329 to 14.598 / 16.938 s. Only 9 / 14 of 50 finishes remained known. | Use short windows for crew and supplier views. Preserve delivery outcomes and the shared resource ledger. |
| [Compare both purposes in parallel](../../evidence/30/horizon/PARALLEL.md) | Decision and validation hashes matched. Concurrent pairs took 17.678 and 18.753 s. Sequential pairs took 23.637 and 36.361 s with competing load on the last trial. | Repeat on isolated cores with aggregate memory limits. Keep executable publication first and every worker's authorization intact. |
| [Economic dispatch](SEARCH_BUDGET.md) | Neutral and economic forecast passes took 1,025.443 and 1,057.404 s. The second pass reduced projected cost by $369,908.68. | Preserve both passes. This first cut used no local improvement moves and proved no global minimum. |

The [CS722 follow-up](../../evidence/30/horizon/README.md#cs722-and-shorter-windows) tested the same limits on the five smaller scenarios below. Across 30 independently validated plans, a shorter horizon preserved the first shift for the same inputs. A 14-day limit left 43 aircraft without forecast finishes and changed 8–41 shared forecast phases in the first three local dates. A 21-day limit preserved those three dates and still left 36 aircraft without finishes. This single cut offers no guarantee of stability on subsequent shifts.

The historical [full forecast](../../evidence/30/dated/README.md#full-density) estimated $12,533,252.70 in conditional exposure on 33 late aircraft. Of this, $8,694,055.50 accrues after the 21-day boundary. It would be misleading to report a lower subtotal from an incomplete schedule as savings. A finish includes all required work that is visible at the cut. Charge each late minute at the applicable daily rate divided by 1,440 after the two full local calendar days following planned CS744 unload. Ten rates use a flagged same-model mean.

## CS722 and uncertainty

[Position 2 is CS722](DECISIONS.md). Preserve the original code 9902 only in older experiments. There is no measured rework mix. In the [full-density counts](../../evidence/30/horizon/CS722.md), shifting 60%, 80% or 90% of lifetime repairs to positions 2 and 3 leaves 211,350, 204,675 or 201,347 jobs visible today. The 80% case adds 42,300 possible repairs in the next 14 days, including 33,600 in those later positions. They are potential workload. The scheduler cannot give unwritten jobs a crew, completion, cost or credit.

[Five smaller forecasts](../../evidence/30/horizon/CS722.md#five-forecasts-at-the-same-cut) used the same 912 people, 405 dated shortages and no prior assignments. Adding 60 written repairs required 113.75 person-hours and changed 275 first-shift crew selections with no penalty change. A week of slippage on one kit changed 20 phases within 14 days. Raising later baseline duration standards 20% changed 36 finishes and increased exposure by $3,347.39. These are sensitivity tests. They cannot establish probabilities or grade mechanics.

[Six consecutive shifts](../../evidence/30/horizon/SHIFTS.md) used a separate reduced fleet with real feedback within the simulation. Two runs reproduced the same 12 plan decisions and 497 frozen unit results. Although all independent validations passed, only 28 aircraft retained a projected finish at every cut. The second shift had one new undated part hold, 12 blocked descendants, 51 deferrals where the earliest start moved past a protected start, and 206 dependent deferrals. The prior slot remains unsafe. Count coverage losses and compare costs only for aircraft known on both cuts. Keep original shift goals and any reviewed excuses separate from forecast revisions.

A [read-only follow-up](../../evidence/30/tail_next/README.md) reserved every previously placed phase and duty before looking for new feasible dates. It added 671 conditional job dates across the four affected cuts. Continuous finish coverage rose from 28 to 48 aircraft. The remaining undated parts left one aircraft unknown on each affected shift. This study did not replace an unsafe commitment, change a publication or grade a team on a revised plan.

For calibration, record each forecast as issued and compare it with subsequent releases and actual finishes by position, minor model and days ahead. Report late part arrivals, new repair hours including inspections, finish error, orders with no estimate and post-cut changes separately. Use representative completed histories before setting any capacity reserve. The [scoring study](CALIBRATION.md) has demonstration status.

## What can travel as changes

An [overnight master-order experiment](../../evidence/30/delta_next/README.md#updates-deletions-and-a-verified-file-for-staging) applied 9,225 inserts, 500 completions and three deletions. The local producer used 69 MiB peak RSS and rebuilt 213,897 typed rows with the same digest as an independently generated current list. The change file used 5.13 MB versus 95.98 MB for the new full list. Local verification and writing took 8.358 s versus 4.951 s to generate and hash the full reference. This is a reduction in transfer volume only. It leaves the larger SQL and scheduling costs intact.

## Next engineering tests

The approved step ceilings sum to 1,080 s before display. As an experiment only, divide the 900 s display target into **180 s** for the loader and verified input, **360 s** for loading and computing the executable, **60 s** for independent final checks, **120 s** for staging and readback, **60 s** for signing and publication, **30 s** for display and **90 s** for waits and recovery. These are targets, with no change to policy. Benchmark the additional forecast separately and test overlap on the same verified input.

1. **Reduce repeated SQL work.** Verify source revisions through each cut and reconcile all changes against a fresh census, including deletes, corrections and unchanged counts. Reuse immutable model-level graph definitions with [scope and revision checks](GITLAB_DATA_PIPELINE.md). Measure query, transfer, admission, projection, SQL logging, verification and commit separately. A gap requires a full read or a blocked promotion. Intraday collection must never start another scheduling run.
2. **Check one typed stream while writing it.** The [SQL trial](../../evidence/30/transport_next/README.md) saved 75.58% of parameter bytes and 11.26% of median insert time on 42,688 rows. The second experiment reduced median verification plus insert time by 10.3%. Retain the independent readback, digest, transaction boundary and corruption rollback. Measure larger indexed tables next. Compression alone is insufficient.
3. **Reuse verified inputs and exact crew checks.** Reuse a previously computed portion only after proving it unchanged. Rebuild affected work and recheck all shared resource conflicts. Keep line-specific dependency endpoints. Test invalidation when qualifications, kits, roster, clocks or calendars change. [Checking the first preferred crew together](../../evidence/30/crew_next/README.md) reduced duty reconstructions 581 → 393 with matching bookings. Profile full ledger and graph operations before moving more into [Rust](NATIVE_DECISION.md).
4. **Repeat under realistic change.** Include prior assignments, actual progress, roster losses, inspections, a tool feed, new defects, missing dates and shift transitions. Require zero violations, zero skipped required checks, complete inventory, like-for-like prices and authorized readback, including after interruption. Keep unresolved outcomes visible. Verify both full-density and smaller controls with aligned clocks on the intended runner.

The workplace still owns protected GitLab runners, source mappings, time semantics, identities and data access. No synthetic experiment establishes live readiness.
