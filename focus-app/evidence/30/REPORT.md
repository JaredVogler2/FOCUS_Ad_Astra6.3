# Fleet scale and performance engineering

**Normal pre-shift timing** runs from the earlier of first pull or cutoff through the first verified lead board. The target is 900 seconds. [Initial construction, exceptional recovery and the delivery forecast](shift_refresh/README.md) are timed separately. The 20-minute operating window remains a separate check. The full-size normal cycle is unverified.

**In progress · Synthetic data only · December 20, 2026**

Read the [scale report](../../docs/execution/SCALE_REPORT.md) for the gap to 900 seconds and the [CS722 risk view](https://focus-ad-astra.vercel.app/#risk) for workload and forecast coverage.

## Latest checks

[All 212 Chromium tests](role_matrix/README.md#clean-browser-run) passed on clean `802f0c7`. Across 760 signed-in visits, the same 95 role and view combinations agreed at four widths in iOS and Classic. These synthetic checks include delayed job details and revoked access. The full-fleet display timing targets remain open.

The [offline scheduling study](algorithm_discovery/README.md) rechecked 220 plans across 50 alternating pairs and their controls and replays. The candidate ranked work differently but selected the same decisions. Three of ten timing gates passed. Neither primary forecast qualified. The incumbent stays in place.

[Six SQL display trials](resident_cut/README.md#six-sql-trials-on-december-20) reduced app reconstruction from three calls to one on a 2,897-job demonstration. All 12 deadline stops and two distinct forecast decisions remain visible. Lead displays took 343.773–397.270 s and management took 516.525–585.817 s. Both experiments remain disabled.

The [150,000-job upper bound](scale_recheck/README.md#released-volumes) finished file scheduling after 3,445.284 s. It retained all 103,598 blocked jobs, 40 unknown executable deliveries and conditional forecasts for all 50 lines. Both searches ran out of time before a move. All required validation ran. Keep this result outside speed baselines. The [clean calibration check](floor_admission/README.md#clean-recheck) reproduced the original 42 team observations and rejected six corrupted copies.

The [released 135,000-job trial](released_fleet/README.md) missed the lead target during SQL admission. Storing the snapshot alone took 517.562 s. A separate configured file worker completed in 1,882.604 s with both searches out of time. The independently checked scheduling results have no violations or required skips. Neither run qualifies for speed comparison. The [35-table trial](checked_jobs/README.md) and [verified refresh](verified_refresh/README.md) remain disabled.

[The verification index](../../docs/execution/SYNTHETIC_INDEX.md) connects 70 requirements and 183 cases (182 in the source plus approved A148) to source, test files, reports and remaining checks. This is a structural check, with no automatic promotion of fixture claims.

[Pull-to-display verification](pull_to_display/README.md) adds a clean SQL Server 2022 and Chromium control, an offline interval audit and the optional lead observer for pipeline workloads. The 135,000-job policy baseline remains unverified.

**December 20, 2026 · A69 browser regression.** Draft PR #1 and the clean remote branch agreed at 2f87078. GitHub UI job 155905896592 failed, its paired job passed and the failing log download was denied. The parity readers could capture different loading states. Chromium passed 20 checks including the four-width matrix, delayed rows, stale data, denial and retry. Three delayed or cancelled reads passed separately. No scoring or scheduling changes. Run `python -m pytest -xq tests/ui/test_layout_parity.py tests/ui/test_views.py tests/ui/test_pooled.py` with locked Playwright Chromium. [Regression test](../../tests/ui/test_layout_parity.py) and [matrix](../../tests/ui/check_workflows.py). Scope is the closed fixture. Full role and scale coverage remains open.

[Released workloads and paired timing](released_fleet/README.md) cover four 50-aircraft cuts, two 135,000-job file runs, an input profile and three series comparing repeated scheduler passes. The default search timed out during forecasting. A fixed-work diagnostic finished both validations in 1,334.182 seconds, before publication or display. Retain the current scheduler. The new file-capture and scheduling experiments operate only on synthetic inputs.

* [The signed-in lead and manager screens](board_time/README.md) showed **44 crew assignments in 1.424 s** and **50 aircraft in 3.241 s** from navigation. From the data cut, those screens were verified at 296.420 s and 453.339 s. This synthetic cycle covered 11,588 released jobs, including 1,646 dated shortages. The full-density deadline remains open.

* [120 signed-in browser visits](browser_overlap/README.md) on 375,000 synthetic SQL outcomes put the median grade at 0.693 s, first 50 jobs at 1.617 s, reload at 0.332 s, page two at 0.154 s and direct bookmark to page 7,500 at 1.576 s. Reusing the idle connection only for the current request cut openings from 210 to 55 over 20 visits. Showing the score first was faster at the median than starting both requests together.
* [Outcome filters and adjacent pages](filter_sql/README.md) preserved the same current attempts, including completed and excused minutes in the missed view. Four SQL API requests took 0.936–1.852 s versus 11.768–17.564 s for the former complete stream. The [earlier signed-in study](browser_sql/README.md) illustrates how much cold timing can vary under host contention.
* [One-aircraft insert trials](write_sql/README.md) verified both snapshots and the prior table while the writer held uncommitted changes. Keep the regular writer until table locks have been exercised with multiple writers and cleanup.
* [Crew transfer checks](ledger_fast/README.md) used 9.5% less placement CPU on 6,000 jobs in a shared team. [Grouped canonical plan reads](publication_frame/README.md) reduced parser CPU by 24.2–32.6%, with mixed complete-reader results. No combined fleet speedup is inferred.

* [Dependency records in SQL Server](edge_sql/README.md) took 47.7% fewer JSON bytes with shared evidence. Median time rose from 2.356 to 2.809 s for 22,004 edges. All 16 independent readbacks matched. Keep the existing writer.

* [First useful screen](dashboard_speed/README.md) measured cold p95 of 0.631 s to a grade, 0.964 s to the first 50 historical job and aircraft groups and 0.477 s after a page change. The [SQL comparison](dashboard_sql/README.md) separately covers 30 teams over 92 production days. Neither includes the pre-shift solve.
* [Local incremental history](refresh_next/README.md) matched an independent export of 213,897 active orders on 50 aircraft. The change exchange used 94.66% fewer bytes. Median apply and verification took 1.164 s after the initial snapshot. Producer confirmation generation cost another 8.007 s in a separate measurement.
* [Checked bulk copy](bcp_sql/README.md) failed to establish a writing advantage. Keep the existing writer. [Assignment decoding](incumbent_decode/README.md) roughly halved CPU in the incumbent reader on reduced synthetic publications.
* [Five grading splits](weights_next/README.md) changed two of 271 scored synthetic team-shifts. In 432 constrained windows, the highest-scoring choices under 70/30 and 75/25 gave the same modeled cost in 416 cases with equal tie handling. The owner subsequently chose 60/40 for the demonstration. All five missed some economically critical work.
* [23,176 jobs on two fresh SQL instances](double_sql/README.md) reached the manager in 630.347 and 689.377 s. The second run resumed an interrupted signer. All 16 validation records showed zero violations and zero required skips. Both forecasts covered every released job. This is 11.3% of the full CS722 release count.
* [Typed candidate reads](plan_decode/README.md) reduced median in-memory CPU by 24.6–36.9% on smaller candidates. [Paged historical job results](job_pages/README.md) handled 375,000 generated pairs at 28,816 KiB peak process RSS, excluding SQL retrieval.
* [Two six-shift simulations](binding_next/README.md) retained 372 team-shift results. Replacing historical priority with the latest label would misstate 75 earlier units. [Priority review](priority_view/README.md) exposes misses under a high demonstration score.
* [Two SQL reads by one staging worker](stage_sql/README.md) preserved identical plan decisions and reduced the second snapshot check to 3.275 s including retrieval. Manager display took 442.989 s with 11,588 jobs.

* [Event replay and approved relief](credit_next/README.md) took a median 17.145 s across 375,000 frozen units. Previous median 26.730 s. Identical team components, job evidence and pooled scores in all comparisons.
* [Dependency reuse](edge_next/README.md) reconstructed 22,387 edges using 97.16% fewer raw JSON bytes on a second offline cut. [Smaller SQL batches](typed_sql/README.md) offered limited improvement. Neither changes the current SQL writer.

* [50 aircraft, two independent SQL publications](repeat_sql/README.md) reached both views in 562.861 and 450.575 s. An interruption followed by replay preserved evidence. [Two feasible scheduling passes](feasible_next/README.md) retained $115,937.58 of modeled forecast improvement. The [stager study](stager_next/README.md) checks safe reuse on a small file cut only.
* [One management score](grade_view/README.md) is visible across both layouts. [Quarter-scale SQL reads](grade_sql/README.md) checked minutes and revised scores across 30 teams. [Shared QA repair](points_next/REBOOK.md) matched 145 full inspection solves and 200 random small calendars.

* [11,588-job SQL cycle](denser_sql/README.md) showed the approved executable board after 273.147 s and both plans after 446.470 s. The conditional forecast covered every released job. The [previous-day recovery trial](seal_sql/README.md) verified two committed source versions and rejected partial writes.
* [Scoring at scale](points_next/SCALE.md) matched the full recount after each revision batch across nine trials. [Verified milestones](points_next/CHECKPOINTS.md) protected the order of 10,083 different-price pairs. The [placement test](placement_next/README.md) cut reserve adjustments from 72,828 to 18,458.

* [Overlapping snapshot preparation with SQL writes](parallel_sql/README.md) gave the same synthetic snapshot and projection manifest across four rollbacks. Mean paired elapsed time fell 5.837 → 3.998 seconds. The serial commit reconciled 30,732 records.

* [Same aircraft across shifts](points_next/RECURRING.md) gave 1,533 strict comparisons with no cost reversal for the joint score. [Explore both job explanations](points_next/CREDIT.md) in 57 possible histories.
* [Consecutive SQL cuts](reuse_sql/README.md) advanced the source head and read back both snapshots. Direct writes were faster across five tables. The [source reference](admit_next/README.md) and [crew qualification](solver_next/README.md) studies include paired checks.

* [Complete CS722 source](storage_sql/CAPACITY.md) committed and verified all 204,675 released jobs with a longer test lease and 8.32 GiB or more sampled free space. Source worker time was 1,140.253 s. Scheduling and publication remain outside this diagnostic.

* [Shared mechanic](points_next/LOAN.md) and [disjoint period](points_next/PERIOD.md) studies evaluated one joint score. Averaging the two independent results reversed 11,323 unequal-cost pairs. The [offline viewer](points_next/crew.html) covers 189 crew assignments.
* [Page compression](storage_sql/README.md) saved 42.6% of used pages in the five-aircraft test. [SQL insert order](index_next/README.md), [break-aware placement](slot_next/README.md) and [tuple encoding](cut_next/README.md) include matched checks and timing limits.

* [Shared QA across two teams](points_next/JOINT.md) explains why team contributions and grades must be distinguished. All 423 unequal-cost pairs favored the lower projected penalty.
* [SQL rollback and retry](recovery_next/README.md) verified both five-aircraft input recoveries. [Immediate booking](immediate_next/README.md) and [cyclic collection](collection_next/README.md) compare scheduling CPU and decisions.

* [Full CS722 attempt](board_next/README.md#full-cs722-deadline) reached the deadline and ran out of disk during reporting writes. No plan was issued.
* [Generic Rust validation](fragment_next/README.md), [time conversion](times_next/README.md) and [one indexed insert](set_insert/README.md) compare matched inputs. Only the first two showed substantial improvements.
* [Read-only additional forecasts](tail_next/README.md) preserved the issued schedule and all known finishes. They restored 671 deferred job occurrences. One undated shortage remained on each affected shift.
* [Team points lab](../../docs/execution/dashboard/README.md#compare-team-points) compares nine hypothetical shifts. The current score and all historical results are unchanged.

## Measuring shift readiness

[Lead and manager timing](board_next/README.md) records both authorized displays, the assignment checks and an interrupted publication on each of two reduced 50-aircraft workloads. [Shift readiness](https://focus-ad-astra.vercel.app/#readiness) shows the aggregate results. Separate engineering studies cover [SQL parameter integrity](binary_next/README.md), [sharing dictionary entries in Rust](window_next/README.md) and [crew ranking](rank_next/README.md). Each measures its own operation.

## Delivery horizon and changing work

- [Two and three weeks](horizon/README.md) reduced planning and validation times on 3,040 jobs but left 41 and 36 aircraft without projected finishes. [Concurrent plans](horizon/PARALLEL.md) preserved complete decisions and proofs with higher memory use.
- [CS722 at position 2](horizon/CS722.md) covers four repair distributions and five disruption forecasts. [Six successive shifts](horizon/SHIFTS.md) covered 497 frozen units. Only 28 lines retained a finish in every forecast.
- [The third reduced SQL trial](dated/README.md#sql-trial-with-rust-and-verified-input-reuse) used Rust and reused validated input. Three authenticated displays took 196.006–239.011 seconds. Separate tests cover [SQL transfer and transactional rollback](transport_next/README.md), [crew search](crew_next/README.md) and [order changes between cuts](delta_next/README.md).

The goal is 50 aircraft with all released work at each cut, from the earlier of first pull and cut to a verified, authorized display in 900 seconds. The scheduler starts once, 20 minutes before the shift. Preserve approved work, clock boundaries, unknown delivery outcomes, shared resources, qualifications and all independent checks.

## Complete-date through-delivery forecast and SQL deadline tests

The [complete-date forecast](dated/README.md#full-density) placed 214,697 released jobs with named people, independently validated every line and produced 50 prices. Thirty-three projected late finishes cost $12,533,252.70. The file worker took 5,199.561 s. [All three cold SQL attempts](dated/README.md#sql-deadline-at-full-density) stopped in acquisition at the 900 s limit. In the [third run](dated/README.md#where-the-third-full-sql-run-stopped) the input worker timed out with 1,057,445 SQL rows acknowledged inside an unfinished transaction. SQL driver calls took 210.637 of the 257.932 measured seconds writing reporting rows. The [public preview](https://focus-ad-astra.vercel.app/#fleet) displays a separate audited forecast. Full-volume acceptance remains open.

## Preparing dense SQL batches

[Schema-ordered binding](bind_next/README.md) reduced median CPU by 16.4% across 42,688 records and yielded identical SQL, parameters, row counts and byte boundaries. This measurement uses a capture cursor. The SQL Server trials above this volume require separate execution.

## Matched SQL trials and shift changes

The [next SQL run](dated/README.md#repeat-after-optimization) preserved all decisions and proofs for 3,040 jobs. Scheduling took less time in all three samples. Cold elapsed time to the authorized display increased 28.733 s, while the recovered and warm samples fell 80.652 and 42.819 s. Shared-host timing varies. A [separate three-shift case](dated/shift_changes.md) preserved frozen work and forecast reservations even after early kit receipt. The [full-density executable](dated/50/executable.json) passed validation in 2,752.662 s of measured intervals from first pull, excluding publication.

## Dated SQL fleet

All three [reduced 50-aircraft cycles](dated/README.md#published-50-aircraft-study) delivered 50 verified manager rows within 900 seconds and before the simulated shift. All 3,040 jobs had priced conditional outcomes at aircraft level. The executable held 741 jobs. One first-pass warning and the separate SQL and simulated dates are recorded. The same timing target at full density remains unmet. The [full input](dated/50/replay.json) needed 1,256.334 s to promote and 624.913 s to reconstruct.

The [initial JSON producer](encode_next/README.md), [single-source-revision read](ingest_next/README.md), [scalar manifest](manifest_next/README.md) and [publication proofs](receipt_next/README.md) have paired component trials and tests. Preserve all independent checks when measuring the combined path.

## Expected parts and release forecasts

The [dated study](dated/README.md) requires all released jobs to receive a conditional placement, plus a finish and cost on each aircraft. It keeps actual receipt checks on the executable plan. The 50-aircraft reduced study forecast 3,040 jobs. The one-aircraft SQL trial passed cold, recovered and repeated manager display checks. The [public dashboard](https://focus-ad-astra.vercel.app/#forecast) is a separate synthetic export.

[Private page synchronization](storage_next/README.md) improved local page persistence. [Exact seat counts by minute](solve_next/README.md) changed search CPU and wall time in both directions. The full-density dated run was already past 900 s while storing the input snapshot. The complete 50-aircraft SQL target remains open.

## Validated released-work plans

The [completed 50-aircraft trial](staggered/README.md#both-plans-validated-on-50-aircraft) passed independent FINAL for executable and forecast with every released job accounted for. Of 214,697 jobs, the executable placed 70,143 and the forecast placed 202,805 conditionally. The [receipt](staggered/50/native.json) records 4,550.856 seconds including setup and 6,030 MiB peak worker RSS. Neither purpose met its internal first-pass budget. The 900-second target remains open, and this file-backed study omits acceptance and display.

## Job arrival and scheduling

The [staggered source and scheduler experiment](staggered/README.md) follows D-39. Only source-visible jobs enter the plan. A future control-station load limits when a job can start. Unfinished work carries forward. The 325,000–375,000 lifetime volume remains an upper-volume stress case.

The [released-work measurement](staggered/README.md#full-50-aircraft-pre-shift-timing) took 1,933.050 seconds before scheduling on the 214,697-job file-backed source. After promotion, [reconstruction](staggered/50/replay.json) verified all 956,932 edges and 467,005 phases in 587.414 seconds. The [released executable](staggered/50/executable.json) passed FINAL at 2,609.991 seconds with zero violations, zero required skips and complete inventory. This checkpoint excludes forecast validation, signing, publication and display. See the [technical README](../../../README.md#technical-optimization-and-performance) for the workload comparison and the scope of each optimization. A [single-aircraft SQL and Chromium test](staggered/pipeline/1/python.md) reached display in 289.679–367.088 seconds for 4,688 jobs, including a recovery case. The profiles, coverage and limitations are recorded separately. [Fixture seal](fixture_seal/README.md) and [source decoding](fixture_decode/README.md) trials target repeated verification costs in the synthetic journal.

The [reproduction guide](../../README.md#technical-optimization-and-performance) includes an [offline check](check_performance.py) and two fresh trials at `35ea4a6` with local documentation changes. The [4,688-job fixture](readme/python.json) repeated both earlier decision hashes in 75.807 s. The [reporting trial](readme/range.json) matched all five reference cases, with 42,876 KiB peak RSS for 400 days. Both ran while the fleet benchmark was active.

The [dashboard query comparison](../../docs/execution/dashboard/ranges/README.md#recorded-query-performance) records 20 warm reads per scope. The [technical section](../../../README.md#performance-reporting-and-the-dashboard) keeps these SQLite prototype results separate from application aggregation, role access and browser timing. The prototype's 12 tests passed again.

## Latest full-density result

The [sealed 375,000-job trial](production/50/python.aa2143e.failure.json) ended during forecast scheduling at the 7,000-second process limit. Peak scheduler RSS was 5,962 MiB. The failure receipt preserved the previous executable result exactly. No completed forecast, acceptance or display is claimed from this stress trial. The [staggered generator comparison](staggered/README.md#selecting-inputs-before-scheduling) measures a separate input preparation change.

The [sealed executable checkpoint](production/50/executable.json) passed on all 375,000 jobs with zero violations and zero required skips. The decision digest agreed with the separate diagnostic. The measured 4,458.811 seconds to FINAL exceeds the 900-second target before publication. The independent [forecast diagnostic](decoder/README.md#economic-forecast-pass) reached the end of both placement passes and stopped at its two-hour limit before FINAL.

The [executable FINAL receipt](decoder/README.md#executable-final) covers 375,000 jobs on 50 synthetic aircraft. The independent gate passed with zero violations and zero required skips. The plan schedules 90,456 jobs with 2,835 named people. It preserves 179,544 blocked jobs and 105,000 already completed jobs. All 50 aircraft have a rate. Forty finishes and their penalties remain unknown. The first pull through FINAL took **2,485.968 seconds** before publication or display. The isolated [readback rehearsal](staging50/README.md#specialized-typed-reader) took another 670.634 seconds to hydrate the same snapshot in a different process. These are separate experiments. The 900 second goal remains open.

The [independent fixture CLI](production/50/admitted.json) at `aa2143e` **promoted a 50-aircraft, 375,000-job source snapshot** after 2,002.323 s from the start of acquisition. Its temporary journal used paged projections and the shared snapshot format. Peak RSS at the checkpoint was 5,704 MiB. Snapshot storage took 702.781 s and projection verification took another 187.004 s. The 65.296 s fixture generation was separate. This checkpoint precedes independent replay and scheduling. The earlier payload failure below belongs to a different revision.

The [next CLI record](production/50/replay.json) confirms independent reconstruction of the sealed cut and comparison with stored projections in 972.136 s. It retained 375,000 jobs, 270,000 open, 1,194,604 edges and 691,165 phases at 5,846 MiB peak RSS. The two consecutive intervals total **2,974.459 s before scheduling**. See the [timing breakdown](../../docs/execution/PERFORMANCE.md#where-time-went). The subsequent [page measurements](page_speed/README.md) and [dense reader trial](reader_speed/README.md) cover individual components only.

In the separate unsealed diagnostic, [neutral forecast decoding](decoder/README.md#intermediate-forecast) took 2,436.988 s. No final forecast or publication is claimed from that intermediate record. These two runs overlap in time on the same four-vCPU host. Do not combine their durations to estimate end-to-end latency.

An [experiment with mixed-aircraft duties](mixed_shift/README.md) preserved all 26,750 crew probes across both purposes but increased the median CPU for both on the two-aircraft sample. The change stays outside the scheduler. The frame encoder is now a pure module usable by the domain without importing any data access code. The schedule test double supplies the same 512 MiB bound as the repository. Both earlier failures reproduced locally and passed on the corrected version. A combined 242-test run with the optional wheel also passed.

## Dependency refresh and crew travel

The [upstream producer](pnet_export/README.md) and [confirmation tests](pnet_reuse/README.md) preserve the owner's `FINISH <= START` convention. Two synthetic local volumes, 46,227 and 294,941 pairs, took 11.369 and 104.606 seconds to export. Later local checks took a median 49.55 and 229.51 milliseconds with simulated source confirmation. Independent readback remains mandatory. The 284-test combined suite and nine selected SQL Server tests passed, including a changed offset at the same row count.

[Within-run template reuse](template_reuse/README.md) preserved 277,362 ordered edges across 18 aircraft per case. Median CPU fell 50.6% with common job IDs and 14.3% with model-specific IDs. Rework and exception paths retain per-aircraft resolution. [Onward travel](outgoing/README.md) reduced probes from 23 to six in one crowded different-aircraft case. The unchanged probe counts on two controls came with slightly higher CPU. The placement suite passed 154 tests. Neither experiment establishes the overall fleet deadline.

The [exact boundary check](pnet_reuse/README.md#finish-to-start-at-the-exact-minute) exercised the model 9 pair format in executable and forecast plans. A model 10 control used the complete projection. Line 1301 stayed blocked. On 1302, A finished and B began at 00:15. Changing B to 00:14 failed independent validation. The GitLab producer job passed locally without ODBC.

For [fully activated shifts](saturated/README.md), repeated searches skipped workers whose longest possible gap was shorter than the requested duration. The packed synthetic case reduced lookups from 4,000 to 1,200. The lightly loaded case had higher median CPU. All 2,000 measured start sequences matched. The combined regression run passed 469 checks, including the optional Rust differential tests.

[Two complete 15,000-job plans](saturated/README.md#full-schedule-comparison) matched the pre-filter control including PATH and FINAL receipts with no violations or required skips. The [Rust transport check](restore/README.md#all-47-fleet-frames) matched all 47 synthetic fleet frames and all three document hashes in 127.938 seconds. The Python scheduler remains the reference.

## Workloads

| Workload | What it checks |
| --- | --- |
| [Earlier 50-aircraft publication](../26/fleet/README.md) | 5,000 jobs across 50 aircraft. Shared resources, role separation, validation, pricing, publication, recovery and browser reads. |
| Template | 51, 100, 150 and 300 aircraft with 14 jobs each. Used for repeatability, timeout and coverage tests. |
| [Full-density source](../../focus/data/fullscale_fixture.py) | 4,500 baseline jobs and 3,000 line-specific rework jobs per aircraft, 30% of rework open. The 50-aircraft source has 375,000 jobs, of which 270,000 are open. |
| Production-shaped SQL | The same dense profile with fresh SQL queries, a separate process and principal for each role, both plan purposes, independent checks and a restricted browser. Each size uses a new disposable SQL Server. |

The default owner profile uses four workdays per position, synthetic station codes 700, 9901, 9902 and 9903, then CS744. Interwoven baseline networks are templates instantiated separately for each line. Rework keys are specific to a line. The 22,000-link reference profile is a separate experiment. Source data simulates clustered late kits and some individual shortages. Of the 50 aircraft, ten have no direct parts delay in this workload. The roster is sized against synthetic demand. A fixed-size control is available for overload tests. These assumptions need verification against the plant roster and production mix.

## Fifty aircraft at full density

**Failed before schedule creation.** The [clean Python run](production/50/python.failure.json) on `c4c8b75` used the owner profile with 4,500 baseline and 3,000 rework records per aircraft, seed 2601027. The runner had a four-vCPU quota, 16 GiB and an 8 GiB process address limit. The parent stopped after 886.547 seconds including fixture setup. A 1,200 second safety timer did not fire.

| Completed work | Seconds |
| --- | ---: |
| Fixture preparation outside the pull | 25.966 |
| Capture | 127.740 |
| Readback | 48.243 |
| Admission | 324.557 |
| From first pull through rejection | 859.462 |

The remaining 358.922 seconds include snapshot processing and rejection. The last reported peak was 5,638 MiB. The system returned `PAYLOAD_TOO_LARGE` before storing the snapshot. The failure receipt does not identify which of the encoded or logical size guards triggered. There is no solver time, accepted plan, validation result or dashboard timing for this trial. The failure is a defect against the 240 second acquisition target. It cannot qualify as one of the two 900 second end-to-end demonstrations.

The subsequent [row experiment](rows/README.md) reduced the per-row container from 504 to 224 bytes without loss of evidence. Source readback rows are now released after their final built-in admission consumer. The [Rust trial](../../docs/execution/NATIVE_DECISION.md) demonstrates codec parity and speed on isolated records. This code was absent from the failed benchmark.

### Full-density storage diagnosis

The [47-frame experiment](snapshot50/README.md) measured the entire 375,000-job snapshot, with 4,699,515,131 logical bytes. V2 crossed the stored 512 MiB cap at block 44 and would have required 550.25 MiB. The new V3 format used **374.87 MiB**. All frames round-tripped and an independent encoder matched both wire hashes. The memory and expansion limits stay in effect. This is a diagnostic through serialization. The 50-aircraft SQL and scheduling run still needs to pass.

The [new quality checks](quality/README.md) matched the original admission facts and reduced function calls on a single dense aircraft. [Crew and slot search trials](exact3/results.json) matched decisions across alternating pairs on the same 7,500-job input. Median elapsed first decoder time moved from 0.865 to 0.570 seconds executable and from 3.861 to 3.068 seconds forecast. These are isolated decoder passes without economic redispatch, validation or publication.

### Whole-fleet solver input

The clean [in-memory scheduling diagnostic](decoder/README.md) built the whole 375,000-job snapshot in 815.931 seconds from first pull. It accounted for all jobs and matched the V3 digest. The executable engine received 691,165 phases and 1,194,604 edges after fixture cleanup. The first decode began outside the 900 second window. The test bypasses source sealing, storage and publication. It cannot establish end-to-end performance.

A separate [4 GiB staging trial](staging50/README.md) failed at the original dictionary verifier on block 32. The [revised block verifier](blocks/README.md) independently passed all 47 frames at 688 MiB peak RSS. The full typed staging read needs additional memory to retain job and constraint facts. Its census now builds immutable typed rows in batches.

The [Rust interval sweep](native/SWEEP.md) agreed with exhaustive Python across 1,800 ledger operations. Python still performs qualification, booking and final validation. The trial is restricted to differential and timing tests.

[Component measurements](../../docs/execution/PERFORMANCE.md#component-measurements) include the six complete [sweep comparisons](native/PLANS.md), bounded graph and typed row work, and canonical serialization. On the [dense scheduling trial](decoder/neutral50.jsonl) the neutral executable decode took 541.915 seconds on its own. It placed 194,585 phases and deferred 391,580. These are intermediate counts for one alternative before the economic and independent acceptance gates.

### Publication and independent readback

The [complete typed replay](staging50/verified.jsonl) at `d77b36b` survived the original 4 GiB limit. Loading still took 1,054.691 seconds. This exceeds the full shift target before checking a published plan.

The [single-aircraft diagnostic](artifact/README.md) identified 23,740,281 duplicate graph bytes in a 31,978,889-byte executable publication. Operational V2 replaces those two arrays with counts and canonical SHA-256 digests. Independent readers derive both values again from the scoped snapshot. [Adversarial tests](../../tests/integration/test_graph_publication.py) include altered evidence, removed rows with new hashes, wrong types and a restarted stage. The SQL role test exercised publication and commitment checks across a V1 to V2 change for both purposes. All 120 publication and validation tests and eight SQL tests passed. This was a small fixture.

The same one-aircraft forecast still used 17,901,444 bytes with graph references. Multiplying that by 50 would exceed the 512 MiB document limit. The separate frame experiment restored all logical bytes. It did not prove a full-fleet stored plan.

The [new plan format](../../docs/execution/PERFORMANCE.md#large-candidate-and-publication-records) passed 221 combined tests including the native wheel and nine SQL Server tests including mixed-version retries and commitment changes. The [two-line placement test](placement/README.md) preserved all 33,057 crew choices or failure reasons with lower median CPU time. Forecast elapsed time increased under concurrent load. [Typed hydration](hydration/README.md) reduced CPU time by 21.53% in a seven-batch sample and [optional Rust frame checks](restore/README.md) matched seven Python restores. None of these results measures a full, signed 50-aircraft publication.

### Fixture memory and schedule controls

[Three alternating pairs and a separate allocation pair](projections/results.json) used one synthetic 7,500-job cut forced into the shared format. Both paths hashed 93,541 rows in 35 tables identically. V3 now streams jobs, edges, phases, role demands, requirements and rework links. Other providers still retain rows. Peak additional traced Python allocations for composing and hashing fell from 77,445,853 to 27,799,036 bytes. Median elapsed times were 2.669 and 2.737 seconds. Insertion, replay, full process RSS and SQL timing are outside this comparison. Run `PYTHONHASHSEED=42 .venv/bin/python -B evidence/30/projections/compare.py` in a checkout containing commit `1968100`.

[Fixture storage](gzip/README.md) streams gzip from 8 MiB up, authenticates compressed and raw bytes and verifies the temporary file before publishing the artifact directory. The prior inline representation remains readable. At 8,388,623 bytes, peak additional traced Python allocations fell 87% on write and 70% on read. Readers still return the full wire. Eight tests passed on disposable SQL Server 2022 covering storage, replay, projection readback and expected performance teams.

The [ledger differential controls](../../tests/native/test_ledger.py) compare all duties, bookings, decisions and rejection details after four seeded sequences of 450 operations. The exhaustive and optimized Python implementations agreed on inserts, removals, swaps and slot searches. Deliberately losing a booking or changing a search reason failed the comparison. Native scheduling parity remains open.

### Performance coverage

The dashboard now uses the accepted executable plan to identify teams with work due, including approved additions. Once the credit window closes, including approved overtime, a missing evaluation withholds official group results. Access checks include missing teams. Older fixture projections without overtime evidence use the scheduled end. A missing retained owner prevents superintendent attribution. Business units remain distinct from verified physical position and building history.

Eight [SQL integration tests](../../tests/integration/test_performance_obligations.py) across three modules passed on a disposable SQL Server 2022 instance, including the reader's team scope, V1, V2 and V3 interrupted writes, rollback, replay and projection checks. The [scoring laboratory](scoring_lab/README.md) replayed nine reduced executable plans, 117 team-shifts and 156 units. Both runs produced identical database and fact hashes. This leaves the production scoring policy unchanged.

## One aircraft at full density

These [three SQL receipts](pipeline-1/1/python.json) cover 7,500 jobs and 23,846 dependencies. A 4-vCPU, 16 GiB host ran the Python reference implementation and local SQL Server. The trial used a synthetic shift clock anchored to elapsed time. Each sample starts at the earlier of first pull or cut. The final column includes both plan purposes and first observation in authorized Chromium. Executable finalization occurred earlier.

| Sample | Acquisition and admission | Executable finalized | Manager display |
| --- | ---: | ---: | ---: |
| Cold | 58.988 s | 144.944 s | 279.993 s |
| Interrupted and recovered | 55.587 s | 142.097 s | 276.926 s |
| Repeat | 52.969 s | 135.919 s | 279.831 s |

Of 5,400 open jobs, 974 were planned, 1,165 lacked parts and 3,261 had a predecessor that could not execute. The other 2,100 jobs were complete at cut. The forecast contained 5,400 conditional jobs. Both decision fingerprints repeated exactly. Both independent validations found zero violations and zero required skips in each sample. A same-key retry after recovery left committed results unchanged. Peak scheduler RSS was 488 MiB. The source process reached 703 MiB and the stager reached 669 MiB.

Limitations matter for interpreting these measurements.

- With zero improvement moves, each executable sample reported `NO_COST_STEERING`. The recovered forecast also reported `FIRST_PASS_OVER_BUDGET`. No economic optimality claim follows.
- Every internal shift window flagged `ACQUISITION_CLOCK_MISMATCH`. The benchmark measured its own first pull and displayed results separately. The internal overhead calculation is unavailable in these samples. The recorded first-pull time is later than the cut for every run.
- This development run records parent `7cc17b4` with local changes. The [original report](pipeline-1/1/python.md) and raw receipt are preserved. The fingerprint of the measured Python application is `d93989c24b4813cbc93fc24d7022a96e01889209ff8b7034bf7d714a059476b3`.
- This establishes a one-aircraft reference. It cannot establish scaling across 50 aircraft or readiness for production.

## Five aircraft at full density

The [five-aircraft receipt](production/5/python.json) covers **37,500 jobs, 119,495 edges, 69,126 phases, 297 people and 90 forecast-only virtual people**. This Python measurement includes fixture acquisition, admission, persistence, independent replay, scheduling and FINAL validation of both purposes. It excludes SQL publication, role-separated readback and display. It ran on 4 vCPU and 16 GiB with zero improvement moves. The executable and forecast first passes both exceeded the research budget share. Other development tests shared the host. The source fingerprint records a development tree based on `59d0a95`.

| Result | Executable | Forecast |
| --- | ---: | ---: |
| Already complete | 10,500 | 10,500 |
| Scheduled or conditional jobs | 9,055 | 23,945 |
| Blocked jobs | 17,945 | 3,055 |
| Assignments | 12,433 | 32,095 |
| Work duties | 19,325 | 45,575 |
| Travel duties | 415 | 7,048 |
| First pass | 82.141 s | 342.718 s |
| FINAL validation | 11.982 s | 12.145 s |
| Violations / required skips | 0 / 0 | 0 / 0 |

The executable has one known finish and four unknowns. The forecast has four conditional finishes and one unknown. A missing finish stays unknown in pricing. A conditional assignment cannot authorize dispatch.

The overall elapsed time was **860.984 seconds** with 2,286 MiB peak RSS. Acquisition and admission took 228.800 seconds, including 89.557 seconds to store the snapshot and projections. The verified rebuild took another 126.480 seconds and is included in each plan's reported load. Add neither load twice. The forecast alone spent 142.100 seconds on the neutral seed and 200.390 seconds on economic redispatch. The five-aircraft result leaves inadequate room for a 50-aircraft, 900-second cycle. It establishes no full-scale timing pass.

## Larger template fleets

The [100](template/100/python.md), [150](template/150/python.md) and [300](template/300/python.md) aircraft cases on clean commit `c4c8b75` covered 1,400, 2,100 and 4,200 jobs. All twelve plans across six runs passed independent checks with complete inventories, zero violations and zero required skips. The executable and forecast decisions matched in pairs when the optional solver was requested. That solver was unavailable, so these pairs demonstrate the Python fallback. They do not measure solver performance. The runs used a 3 GiB address-space limit, a 1,800 second guard, and no neighborhood moves. Each receipt includes the hardware and configuration. Other work shared this machine.

## Memory controls

Dense fixture projections use immutable, hash-checked pages shared between display and revision storage. Each page holds at most 256 rows or 8 MiB. The [paging tests](../../tests/unit/test_dense_fixture_pages.py) cover torn writes, older readers, corrupted pages, ordering and retention. Building the typed projections and sorting references still consume memory proportional to row count. [Identity and time reuse](reuse/README.md) reduced repeated work in isolated checks and slowed some cold lookups. Payload hashing reuses the digest only for the same verified immutable bytes. Replacement bytes, changed externally supplied digests and foreign wrappers remain checked.

## Additional evidence

- The [clean one-aircraft fixture](production/1/python.md) at `59d0a95` matched both SQL decision digests. The [51-aircraft template](template/51/python.md) and [solver request](template/51/python-solver.md) both covered 714 jobs with zero violations and required skips. The latter recorded the optional solver as unavailable.
- The [compression experiment](snapshot/result.json) reduced 114,251,902 bytes to 6,850,611 including the envelope. Every canonical byte and the typed views agreed on the earlier synthetic 7,500-job, 25,874-edge line. This workload differs from the SQL profile above. [Format and limits](../../docs/execution/PERFORMANCE.md).
- The [storage rehearsal](sql-1.json) independently compared 56,021 rows in seven tables against the current schema. Separate SQL Server tests forced chunked writes, interrupted the transaction after writing projections, verified zero surviving rows and replayed both V1 and V2 successfully.
- [Crew ledger probes](exact2/README.md) checked eligibility and booking decisions against full replay. A same-aircraft shortcut applies only under the tested travel and availability conditions.
- The [simulation](simulation/trial.json) covered three aircraft, 24 initial jobs per aircraft and six consecutive shifts. Twelve independently validated plans had zero violations and required skips. Two runs produced identical research databases across 68 tables. The study used zero moves and zero repairs. It preserved 92 frozen goal units and 42 team-shift results, including 24 neutral evaluations. The [scoring lab](scoring_lab/README.md) has no approved policy change.
- View [team performance](simulation/team-performance.png), the [mobile view](simulation/team-performance-mobile.png), [crew timeline](simulation/timeline.png) and [local setup](../../README.md#replay-six-synthetic-shifts).

## What to measure

- [Exact scheduling optimizations](exact/README.md) compare the same job set before and after the change, including the decision fingerprint.
- [Projection checks](projection/README.md) compare SQL input values and independently recomputed hashes. The offline times exclude network and server work.
- [Benchmark CLI](../../focus/simulation/benchmark.py) records commit, environment, policy, experiment, fleet counts, resources, timed stages and validation. A failed run writes a separate failure record. Partial timings cannot establish successful scheduling.
- [Search budget study](../../tools/search_budget_study.py) compares exact controllable costs. Changing the shipped search budget remains an owner decision under DEC-34.
- [Regression checks](../../focus/simulation/benchmark_receipts.py) require matching workload, environment and policy to compare timings. A repeatable decision change is an error. No new baseline is approved by this experiment.

## Reproduce

Use the [local verification environment](../../README.md#install-from-this-directory). The SQL check requires a loopback disposable SQL Server 2022 instance and local headless Chromium. The source replica is seeded before the trial clock starts. The clock includes producer checks and the actual pull into the application. Database setup and synthetic source generation are reported separately. The executable finalize time and first authorized browser observation are different measurements.

```sh
python -m focus.cli benchmark --suite template --sizes 51 --engine python --solver both --max-moves 1 --out /tmp/template-51
python -m focus.cli benchmark --suite production --sizes 1 --engine python --max-moves 0 --out /tmp/dense-one --runtime-limit 350
(ulimit -v 8388608 && python -m focus.cli benchmark --suite production --sizes 5 --engine python --max-moves 0 --out /tmp/dense-five --runtime-limit 1200)
python -B -m evidence.30.snapshot.compare
python -m pytest tests/integration/test_fleet_simulation.py tests/scoring_lab -q
(
    source tools/disposable_sql.sh
    bash tools/verify_sql_server.sh
    export FOCUS_CONTRACT_SQL=1
    python -m focus.cli benchmark --suite pipeline --sizes 1 --max-moves 0 --out /tmp/sql-one
)
```

These limited search settings isolate the cost of computing a feasible plan, verifying it and publishing it. They leave economic optimization quality and the final production budget open. The Python engine is the reference. The [optional Rust wheel](../../docs/execution/NATIVE_DECISION.md) accelerates selected operations in explicitly requested synthetic scheduler benchmarks. The SQL pipeline uses Python. The CLI records fallback explicitly. The optional order proposer requires OR-Tools. A missing solver is recorded and cannot alter the baseline.

## Remaining

Measure the full global path, finalization, readback, signed publication, authorized display and retry at 50 dense aircraft. Quantify CPU and memory by role. Complete the larger templates, simulator, score calibration and policy experiments. Real rosters, plant calendars, producer contracts, access controls, company network latency and deployment are unverified.
