# FOCUS Ad Astra 6.3

**Normal pre-shift timing** runs from the earlier of first pull or cutoff through the first verified lead board. The target is 900 seconds. [Initial construction, exceptional recovery and the delivery forecast](focus-app/evidence/30/shift_refresh/README.md) are timed separately. The 20-minute operating window remains a separate check. The full-size normal cycle is unverified.

FOCUS plans aircraft final assembly across a shared workforce. It assigns qualified crews, shows which jobs are blocked and why, and estimates how delays affect delivery cost. After the shift, teams can compare verified work with the plan crews received.

**December 20, 2026** · [Stage 30 verification](focus-app/evidence/30/REPORT.md) continues on draft PR #1. The browser checks now distinguish an early grade from the complete job list. [Pull-to-display checks](focus-app/evidence/30/pull_to_display/README.md) cover fresh and interrupted synthetic controls. A [135,000-job file run](focus-app/evidence/30/released_fleet/README.md) finished in 31 min 23 s with the configured policy. Both searches hit their deadline before making a move. The initial 135,000-job SQL build stopped at its 900-second observer limit during admission. [Scale checks](focus-app/evidence/30/scale_recheck/README.md) preserve both the 120,000- and 150,000-job bounds and all 32 template plans, including different decisions at the deadline. Full-size signed-in timings and release acceptance remain open.

[Restricted SQL checks](focus-app/evidence/30/access_recheck/README.md) on `3ba0b1e` confirmed that all nine non-signer roles were denied both plan acceptance steps. The same reader login that received four payload denials served all 54 registered GETs for authorized demo identities. [Both engines](focus-app/evidence/30/scale_recheck/README.md) agreed on 25 aircraft with five unknown forecast finishes. This file run supplies no display timing.

[Gridiron verification](focus-app/evidence/30/sql_recheck/README.md#gridiron-grading-policy-regression) now checks all nine rating digests against the current grading v2 fixture. The six teams retained their exact scores. The old v1 receipts remain available.

[All 212 Chromium tests](focus-app/evidence/30/role_matrix/README.md#clean-browser-run) passed on clean `802f0c7`. Across 760 signed-in visits, the same 95 role and view combinations agreed at four widths in iOS and Classic. These synthetic checks include delayed job details and revoked access. The full-fleet display timing targets remain open.

[Six SQL Server trials](focus-app/evidence/30/resident_cut/README.md#six-sql-trials-on-december-20) reached both signed-in displays in under ten minutes for 2,897 jobs. All searches stopped at their deadlines and forecast decisions varied. The current worker stays in use.

The [private handoff](starter-kit/kiro/05-govcloud-handoff.md) assigns proposed owners for Oracle and Teradata discovery, shadow replay and each live gate. Generate a blank worksheet for all 54 registered datasets and 521 projected fields without a database connection.

[Synthetic calibration](focus-app/docs/execution/CALIBRATION.md) now checks the shift calendar, linked FINAL validations, and the frozen work behind each team result. The 60/40 demonstration and the 80/20 historical control remain separate. [Matched SQL studies](focus-app/evidence/30/verified_refresh/README.md) agreed on all 46 feed records. Neither order changes nor single-pass capture improved median combined time on that control. Both stay off by default.

[Try the application](#try-it-on-synthetic-data) · [Explore the dashboard](#explore-the-dashboard) · [Technical optimization and performance](#technical-optimization-and-performance) · [Development status](focus-app/docs/execution/PROGRESS.md)

## Codex and Kiro handoff

**Using Kiro Crew in GovCloud?** Start with the [GovCloud setup and copyable prompts](starter-kit/guides/FOCUS-Kiro-GovCloud.md) or the [four-page PDF](starter-kit/guides/FOCUS-Kiro-GovCloud.pdf). The first exercise reviews dashboard speed and usability on synthetic data without database access.

[General Kiro and Codex guide](starter-kit/guides/FOCUS-Kiro-Codex.md) · [General PDF](starter-kit/guides/FOCUS-Kiro-Codex.pdf) · [Download the complete starter kit](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/raw/refs/heads/main/starter-kit/FOCUS-starter-kit.zip)

[Full technical results and run commands][study] · [Kiro handoff][handoff] · [All Codex and Kiro prompts](starter-kit/README.md) · [Draft PR #1](https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/pull/1)

**December 19, 2026 · Stage 30 in progress.** Codex tested 135,000 released jobs across 50 synthetic aircraft on `codex/focus-fleet-benchmarks`. The default run timed out during forecasting at 15 minutes. A separate run with additional search moves and repairs disabled finished in **22 min 14 s**, excluding publication and display. Both plans in that run passed independent validation. The executable plan scheduled 42,963 jobs and kept 92,037 blocked. The conditional forecast placed all 135,000. The current scheduler remains in use.

| Workstream | Status | Next action |
| --- | --- | --- |
| Codex | No tested replacement met the speed requirement. | Reduce [input verification and forecast time][timing]. Test [candidate algorithms](starter-kit/codex/02-algorithm-discovery.md) on the full workload. Require [faster, deterministic results](starter-kit/codex/03-deterministic-replay.md) with every constraint satisfied and no higher late-delivery cost. |
| Kiro IDE | Internal mapping pending. | Start with [shift discovery](starter-kit/kiro/01-discovery.md) and the [Oracle review](starter-kit/kiro/04-oracle-technical-review.md). Use approved read-only MCP connections to map Oracle and Teradata fields to the [source contracts](docs/reference/09_DATA_SOURCES.md). Check whether the daily count of about 2,000 jobs measures completions after required QA. |
| Kiro CLI | Follows review of the mappings. | [Replay one completed shift offline](starter-kit/kiro/02-replay.md). Reconcile the full job inventory at cutoff and measure extraction through validation. |
| Kiro Crew | Can run in parallel. | [Test constraints and penalty calculations](starter-kit/kiro/03-crew-tests.md) with synthetic cases and database access disabled. |

Keep real mappings, data, credentials and replay results in approved company storage.

[study]: https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/351c5420c6a1414498b4117fc3818cef4974035a/focus-app/evidence/30/released_fleet/README.md
[handoff]: https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/351c5420c6a1414498b4117fc3818cef4974035a/focus-app/evidence/30/released_fleet/README.md#kiro-handoff
[timing]: https://github.com/JaredVogler2/FOCUS_Ad_Astra6.3/blob/351c5420c6a1414498b4117fc3818cef4974035a/focus-app/evidence/30/released_fleet/README.md#input-performance

## Earlier benchmarks and demonstrations

**December 14, 2026 · Synthetic data only.** FOCUS forecast **all 214,697 released jobs across 50 aircraft** when every material shortage had an expected delivery date. Both the executable plan and the through-delivery forecast passed independent validation with zero violations and zero required checks skipped. The forecast assigned 2,852 named people and projected 33 late aircraft with $12,533,252.70 in conditional cost.

**The normal pre-shift target remains unverified.** The following initial-load diagnostics are separate. The file run took 45 minutes 53 seconds of measured work through executable validation and 86 minutes 40 seconds for both plans including setup. [Three full-volume SQL runs](focus-app/evidence/30/dated/README.md#sql-deadline-at-full-density) reached the 900-second limit during input preparation. A [fourth attempt with CS722 at position 2](focus-app/evidence/30/board_next/README.md#full-cs722-deadline) hit the deadline and ran out of disk during reporting writes. Only smaller trials have reached an authenticated display before shift start.

[Download the shift review workbook](focus-app/docs/reports/FOCUS-Shift-Review.xlsx) · [View the management grade](focus-app/evidence/30/grade_view/team-1280.png)

[The signed-in lead and manager screens](focus-app/evidence/30/board_time/README.md) showed **44 crew assignments in 1.424 s** and **50 aircraft in 3.241 s** from navigation. From the data cut, those screens were verified at 296.420 s and 453.339 s. This synthetic cycle covered 11,588 released jobs, including 1,646 dated shortages. The full-density deadline remains open.

**Dashboard speed after publication.** In [120 signed-in Chromium visits](focus-app/evidence/30/browser_overlap/README.md) across three approaches, the selected design showed the quarter grade in **0.69 s**, the first 50 jobs in **1.62 s** and page two in **0.15 s** at the median. The slowest of ten first visits took 0.97 s for the grade and 2.04 s for the rows. This was one local SQL Server with 375,000 synthetic outcomes on 50 lines. Production latency and simultaneous distinct users remain unmeasured.

**Incremental data loading.** One full master-order snapshot followed by 9,225 inserts, 500 updates and three removals matched an independent full export of 213,897 orders. [Three local trials](focus-app/evidence/30/refresh_next/README.md) cut exchange bytes by 94.66%. The opt-in history keeps prior versions. Production feeds still need reliable change and removal evidence.

**Three shifts, one execution grade.** The active [60/40 demonstration](focus-app/docs/execution/PERFORMANCE_GRADING.md) recognizes verified blockers automatically. A reported problem routes to the appropriate support teams. Managers can see the share of promised jobs touched separately from standard minutes earned. [Compare twelve examples](focus-app/evidence/30/grade_examples/shift-score.html) by downloading and opening the HTML file.

[Two larger SQL runs](focus-app/evidence/30/double_sql/README.md) placed **23,176 released jobs across 50 aircraft** in each conditional forecast. The lead saw checked assignments in **6 min 20 s** and **7 min**. The manager saw both plans in **10 min 30 s** and **11 min 29 s**, including signing recovery on the second run. The executable plan kept 8,724 holds. This cut reached 11.3% of full CS722 volume.

[Two 50-aircraft SQL runs](focus-app/evidence/30/repeat_sql/README.md) reached the manager in **9 min 23 s** from a fresh server and **7 min 31 s** on a repeat with an interrupted signer. Each forecast placed all 11,588 released jobs. The executable plans held 3,203 jobs. The reduced volume is 5.66% of the full CS722 cut. [An earlier single run](focus-app/evidence/30/denser_sql/README.md) took 7 min 26 s.

[Performance over time](focus-app/evidence/30/dashboard_sql/README.md) uses the latest authorized shift revisions. The quarter benchmark covers 8,280 team-shifts in SQL Server. No request runs a fleet solve. [Earlier baseline](focus-app/evidence/30/grade_sql/README.md).

[One formula, different shift plans](focus-app/evidence/30/binding_next/README.md). A job can have 431 minutes of slack on one shift and none on the next. Reading the latest priority would mislabel 75 earlier units in two six-shift simulations. The [dashboard](focus-app/evidence/30/priority_view/README.md) highlights missed MUST work without a recorded reason, even when the team earns an A. The [formula](focus-app/docs/execution/PERFORMANCE_GRADING.md#how-the-grade-is-calculated) gives **60% to throughput and 40% to plan adherence**, less any sequencing deduction. [Find a job behind the grade](focus-app/evidence/30/job_pages/README.md).

[A fresh SQL trial](focus-app/evidence/30/stage_sql/README.md) showed the lead board in **4 min 47 s** and both plans to management in **7 min 23 s**. A dedicated staging worker rechecked the entire SQL input before reusing the decoded snapshot. The 11,588-job forecast matched both previous runs. The full-volume deadline remains open.

[From 364,138 events to one grade](focus-app/evidence/30/credit_next/README.md) took a median **17.145 s** for 375,000 frozen units, down from 26.730 s. Six synthetic runs agreed on every credit record, the review evidence and the pooled 93.2 demonstration score. This includes resolving corrections and reopenings in memory. It excludes data retrieval and publication. Grading never calls the fleet scheduler.

[Scoring at 7,500 jobs per aircraft](focus-app/evidence/30/points_next/SCALE.md) took **2.108 s** for 375,000 synthetic unit facts and **0.171 s** for 3,713 revisions, measured separately from scheduling and SQL. [Try partial work](focus-app/evidence/30/points_next/checkpoints.html) to see how another 20 minutes on the right job can protect an inspection slot. Economic comparisons remain offline.

[Full SQL input now verified](focus-app/evidence/30/storage_sql/CAPACITY.md) for 50 aircraft with CS722 at position 2. One extended diagnostic committed and checked 204,675 released jobs, 445,949 phases and 930,452 edges. Replay wrote zero additional rows. The source step took **19 minutes and 0.253 seconds** with a longer test lease. The run ended before scheduling. The normal 900-second lease remains in place.

[Try the fleet points lab](https://focus-ad-astra.vercel.app/#choice). Select **AB**, then **ACF**. Both complete 60 planned minutes. Sharing QA makes the first choice $1,425.12 less expensive across 50 aircraft. The [candidate score and tests](focus-app/evidence/30/points_next/DECISION.md) explain the difference and allocate each result to the jobs completed. This synthetic test leaves stored team scores unchanged.

**When two teams share QA**, the best choice for one team can change with the other's work. [Try the offline comparison](focus-app/evidence/30/points_next/joint.html) or [see the results](focus-app/evidence/30/points_next/JOINT.md). One joint score favored the lower fleet penalty in all 423 unequal-cost pairs. Sixteen of 60 team evaluations needed review. This remains a research proposal.

[Try sharing a mechanic](focus-app/evidence/30/points_next/crew.html) or [view the result](focus-app/evidence/30/points_next/crew-1280.png). At five minutes of travel, the [lower-cost plan](focus-app/evidence/30/points_next/LOAN.md) completes five fewer standard minutes while protecting $7,916.47 in forecast value. [Pooling two independent groups](focus-app/evidence/30/points_next/PERIOD.md) avoided all 11,323 cost reversals found when averaging their scores. Both are experiments. D-27 remains the stored demonstration.

[Try the team points lab](https://focus-ad-astra.vercel.app/#points) · [Compare team and manager readiness](https://focus-ad-astra.vercel.app/#readiness) · [Explore CS722 and six shifts](https://focus-ad-astra.vercel.app/#risk) · [Open the 50-aircraft forecast](https://focus-ad-astra.vercel.app/#fleet) · [Trace an eTRAC shortage](https://focus-ad-astra.vercel.app/#forecast) · [Explore performance by role](https://focus-ad-astra.vercel.app/)

The public preview uses anonymized synthetic summaries. Select **Late only**, then open an aircraft for its station loads, delivery calculation and pricing basis. **Processing time** separates the file trial from the SQL deadline tests. A forecast can include late work. Crews still need actual release evidence before dispatch.

**CS722 is position 2.** In [six simulated shifts](focus-app/evidence/30/horizon/SHIFTS.md) at reduced volume, all 12 plans passed validation. Only 28 of 50 aircraft had a projected finish at every shift. The dashboard shows the missing dates and withholds a fleet cost when coverage is incomplete. [Why the horizon matters](#why-keep-the-full-horizon) · [Work toward 15 minutes](focus-app/docs/execution/SCALE_REPORT.md)

## How the fleet is planned

- **Use the work the source has released.** The first [50-aircraft simulation](focus-app/evidence/30/staggered/README.md) contained 189,000 baseline orders and 25,697 written repairs. Of these, 141,750 awaited station load. Early visibility lets the scheduler reserve future capacity. Each job must wait for its own aircraft and station to load. The simulated 30-day lead estimates visibility only.
- **Keep dependencies local and resources global.** Reuse [job pairs by minor model](focus-app/docs/execution/GITLAB_DATA_PIPELINE.md#model-level-job-dependencies) on each aircraft. A predecessor can finish at the exact minute its successor starts. Crew availability, certifications, travel, parts, tooling and inspection capacity still constrain the fleet.
- **Separate commitments from forecasts.** The executable plan requires verified readiness. A forecast can assume future releases and receipts. Late cost accrues by minute after planned CS744 unload plus two calendar days. A missing airline rate uses the [same minor model’s average](focus-app/evidence/14/d36/REPORT.md) for models 8, 9 and 10. A known rate alone cannot price an unknown finish.
- **Protect shift history.** [Six simulated shifts](focus-app/evidence/30/staggered/README.md#six-shifts-with-new-work) on 50 aircraft at reduced volume produced 12 independently checked plans. All decision hashes matched on replay. Of 536 frozen work units, 302 were earned, 165 missed and 69 completed before the shift.

[Run the application](focus-app/README.md) · [Planning assumptions](focus-app/docs/execution/GOALS.md) · [Role dashboards](focus-app/docs/execution/ROLE_DASHBOARDS.md) · [Reports and workbooks](focus-app/docs/reports/README.md)

## Explore the dashboard

[Open the dashboard on Vercel](https://focus-ad-astra.vercel.app/) or download [the standalone preview](focus-app/docs/execution/dashboard/index.html). The [walk-through](focus-app/docs/execution/dashboard/README.md) covers the 14 roles, date controls, missed work, shared reports and QA handoffs. Start as building director, select a position and team, then compare two periods. For support queues try **Supply chain** and inspect Kit K4 alongside Tag T9. Use **Fleet delivery** to inspect the full forecast. Choose **eTRAC forecast → SQL timing & recovery** for the reduced database runs. Open **Shift evidence** to trace progress on an independent six-aircraft plan. All data is synthetic. Choosing a persona changes the demonstration only.

[Manager view](focus-app/evidence/26/fleet/results/cold/management.png) · [Team Lead](focus-app/evidence/26/fleet/results/cold/team-lead.png) · [Performance over time](focus-app/evidence/26/screens/rollups.png) · [Mobile schedule](focus-app/evidence/26/screens/my-day-mobile.png)

The [24 operational views](focus-app/evidence/27/REPORT.md) passed 220 automated checks across iOS and Classic layouts. Explore [shift performance](focus-app/evidence/27/screenshots/manager-performance-ios-1280.png), [parts and flow impact](focus-app/evidence/27/screenshots/manager-supply-ios-1280.png), [shift handoff](focus-app/evidence/27/screenshots/manager-turnover-classic-1280.png) and [a mechanic’s day](focus-app/evidence/27/screenshots/mechanic-a05-mechanic-ios-390.png). These screens use the six-aircraft demo. Position and building attribution and specialist queue ownership remain open.

The [digital twin](focus-app/evidence/29/REPORT.md) reconciles earned minutes, planned work and forecasts separately. [Test a staffing change](focus-app/evidence/29/screenshots/Scenario-desktop.png) without moving a commitment, or [see why a job ranks first](focus-app/evidence/29/screenshots/Explanation-desktop.png). The closed six-aircraft trial preserved the accepted plan and evaluation history.

[Replay six shifts](focus-app/README.md#replay-six-synthetic-shifts) or inspect the [team scorecard](focus-app/evidence/30/simulation/team-performance.png) and [crew timeline](focus-app/evidence/30/simulation/timeline.png).

Select **Shift results** as the building director. The [first example](focus-app/evidence/22/receipt.json) tracks 242 credited minutes, 240 excused minutes and 766 minutes still missed. An unclassified sequence event holds back the combined score. The [50-aircraft example](focus-app/evidence/22/fleet.json) shows the single team with work scheduled that shift. All grades are demonstrations.

[![FOCUS archived shift results](focus-app/docs/execution/dashboard/results.png)](focus-app/docs/execution/dashboard/README.md)

An [earlier test of two consecutive shifts](focus-app/evidence/19/REPORT.md) kept eight start times after a mechanic became unavailable. Eight [observation feeds](focus-app/evidence/21/REPORT.md) track actual work, reviewed exceptions and changes to a frozen goal. The [performance service](focus-app/evidence/22/REPORT.md) stores versioned results and computes comparisons from exact work quantities.

Select **Recognition** to trace an event back to its aircraft, job and verified shift result. The [team recognition replay](focus-app/evidence/23/REPORT.md) tests how a late void changes one team's points while preserving its earlier evidence. The [50-aircraft example](focus-app/evidence/23/fleet.json) reversed 104 minutes and 20.8 points exactly once. Points have no influence on staffing, eligibility, pay or grades.

The optional [team league](focus-app/evidence/28/REPORT.md) lets a reviewer open a [revised week](focus-app/evidence/28/screenshots/gridiron-league-ios-1280.png), inspect a [team card](focus-app/evidence/28/screenshots/gridiron-team-ios-390.png) and replay a [specific game](focus-app/evidence/28/screenshots/gridiron-game-ios-1280.png). All 64 layout and width checks passed. Individual leaderboards are blocked. The game runs separately from scheduling and shift grading.

<details>
<summary>Team game, corrections and replay history</summary>

A [completed synthetic season](focus-app/evidence/25/REPORT.md) recorded 31 played games and two held for uncertain evidence. Corrected Week 8 results updated the standings through Week 10 and preserved the original revisions. [Seven SQL integration checks and the upgrade through version 11](focus-app/evidence/25/sql-checks.txt) passed. The separate [50,000-game calibration](focus-app/evidence/25/calibration.md) passed. Gridiron has no effect on manufacturing decisions or the scheduling clock.

[Weekly team game](focus-app/evidence/24/REPORT.md) compares six synthetic teams over a separate 12-week history. It carries forward ratings for a week with no planned work and withholds them if an input is missing or minutes fail reconciliation. The restricted SQL reader matched all nine input views before and after a correction. League results never drive manufacturing decisions.

In the [offline dashboard](focus-app/docs/execution/dashboard/index.html), choose **Recognition → Team game** as the building director. Select Week 8 and switch between Original and Revised to see a late completion restore 60 planned minutes. [The browser test](focus-app/docs/execution/dashboard/game-browser.json) verified eight weeks at seven widths including the revision. It made no network requests. The role selector demonstrates the interface only.

[Weekly readback](focus-app/evidence/24/parity.json) matched every rating and receipt in weeks 1–6. Only Steel differed in weeks 7–8, as expected from the deliberate discrepancy in its file history. The [retention test](focus-app/evidence/24/store.json) removed 3,028 synthetic player records and preserved all six team ratings and their 30 measures.

</details>

## Technical optimization and performance

**The normal pre-shift deadline covers the whole lead path.** Start the clock at the earlier of the data cutoff and first pull for that shift. Stop when the authorized lead can use the verified board. Include retrieval, admission, scheduling, independent validation, staging, readback, signing, publication, recovery when needed and browser rendering. The 900-second engineering target leaves five minutes before the shift.

[SQL page compression](focus-app/evidence/30/storage_sql/README.md) reduced storage by 42.6% in the five-aircraft test. Worker memory remained at 777 MiB and elapsed time rose by 8.4 s. [Insert order and table locks](focus-app/evidence/30/index_next/README.md) were tested separately. No default SQL settings changed. [Crew availability across breaks](focus-app/evidence/30/slot_next/README.md) and [input encoding](focus-app/evidence/30/cut_next/README.md) had mixed effects depending on the workload.

### One pre-shift cycle and one performance grade

Run once before each of three shifts. Preserve the accepted plan while collecting changes throughout the day. Reconcile completions, blockers, additions and corrections against the original promise. [The daily test](focus-app/docs/execution/PERFORMANCE_GRADING.md#a-complete-production-day) combines 32.9, 60.0 and 100.0 into 51.7 by pooling minutes before scoring. Missing required evidence withholds the result.

### Time from publication to a usable screen

1. Read the published, permission-filtered assignments and team-shift results. Keep the planning network, full artifact and evidence bodies off the summary request.
2. Show the grade first and load job detail separately. Only combine a matching revision, grading policy and team-shift count. When a correction changes the revision, invalidate the mixed view. A detail request can be retried independently.
3. Reuse dated reads in a [bounded application cache](focus-app/focus/web/serializers.py) keyed by viewer, grants, scope, filters, policy and revision. Retained response bytes and keys are capped at 16 MiB per application cache. This cap excludes worker memory and browser use.
4. Measure from navigation through a drawable result. Our proposed p95 targets are under 2 s for useful data and under 1 s for page changes. In the [SQL-backed browser comparison](focus-app/evidence/30/browser_overlap/README.md), the score took 0.97 s and the next 50 jobs took 0.25 s at p95. Each has ten observations, so p95 is the slowest visit. A [separate API trial](focus-app/evidence/30/dashboard_sql/README.md) with 8,280 team-shifts still needs work.

**SQL Server and large histories.** [Five paired trials](focus-app/evidence/30/dashboard_sql/README.md) over 8,280 team-shifts reduced the median uncached quarter-grade request from 5.072 s to 3.354 s. A repeat took 66 ms. In a [375,000-outcome test](focus-app/evidence/30/dashboard_jobs/README.md), the first 50 job and aircraft groups took 1.469 s, down from 13.309 s. All eight outcome filters now select matching groups in SQL while preserving every attempt and exact totals. [Four filtered requests](focus-app/evidence/30/filter_sql/README.md) took 0.936–1.852 s, down from 11.768–17.564 s. These measurements exclude browser rendering.

**Signed-in navigation.** A single HTTP request can reuse its own idle connection between transactions. The [controlled comparison](focus-app/evidence/30/browser_overlap/README.md) cut SQL logins from 210 to 55 over 20 visits. Waiting for the score before requesting jobs gave the fastest median grade. For adjacent 50-row pages, one 100-group query supplies both pages and the browser gets just the selected half. A quarter's first screen used 81,805 decoded API bytes. A direct bookmark to page 7,500 took 1.576 s at the median. The [IE repeat-miss query](focus-app/focus/data/repeat_pages.py) counts distinct team-shifts over 14 production dates, returning at most 50 job numbers plus a count.

**Simultaneous opens.** Identical in-flight requests in the same application worker can share a result only under the same viewer, grants, scope, filters, policy and revision. A waiting reader checks freshness again. In [20 cold four-session trials](focus-app/evidence/30/dashboard_speed/BURST.md) the median time until the last response fell from 1.509 s to 0.360 s. These were separate sessions for one synthetic manager. Distinct authorized users still require separate work.

### Source refresh and validation

[Two successive SQL snapshots](focus-app/evidence/30/write_sql/README.md) passed all 35 table checks with no new writes on replay. A separate reader could still verify the first snapshot during all eight experimental writes to the second. A table lock saved 21.9% across two insert operations on one aircraft. The regular writer remains in use pending multi-writer tests.

[Worker transfers](focus-app/evidence/30/ledger_fast/README.md) now skip calendar searches for gaps too short even with zero travel. Median placement CPU fell 9.5% on a 6,000-job case, with unchanged crew and tool reservations. [Grouped JSON validation](focus-app/evidence/30/publication_frame/README.md) reduced isolated parser CPU by 24.2–32.6%. Full-reader results varied, including two slower Python forecast tests. These percentages cover separate operations and cannot be added to estimate end-to-end time.

The [local order history](focus-app/tools/order_history.md) accepts trusted, contiguous cuts keyed by aircraft line and shop order. It records when each version became active and when it left the current set. Each refresh validates all active bytes locally before commit. The median was **1.164 s** to apply and check changes versus **17.633 s** for reimport. Generating the independent producer check cost **8.007 s** separately. Neither time includes workplace extraction. Reconcile periodically against independent complete data. Recover missing changes or reseed if the source loses its change history.

[SQL bulk-copy trials](focus-app/evidence/30/bcp_sql/README.md) found unsafe text conversions and no repeatable benefit from guarded copies. The existing writer stays in place. [Assignment decoding](focus-app/evidence/30/incumbent_decode/README.md) reused the schema per publication and reduced median CPU for the incumbent section by roughly half. Whole-document improvements were smaller.

[In two 11,588-job runs](focus-app/evidence/30/repeat_sql/README.md), scheduling workers took 116.521 s and 72.884 s. Staging with readback took 146.326 s and 116.617 s. The lead saw checked actions in 343.620 s and 274.821 s. The internal 15 s first-pass target was exceeded on both plans in each run. Both forecasts matched the same independent calculation of $6,774,996.32 across 28 late lines. Ten lines use a same-model mean. [Economic redispatch](focus-app/evidence/30/feasible_next/README.md) reduced the conditional forecast penalty by $115,937.58 compared with the first feasible pass. No proof of global optimality is required for the execution score.

[Rebooking changed inspections](focus-app/evidence/30/points_next/REBOOK.md) matched all 145 exact alternatives in a reduced shared-QA study. Fixed slot prices alone reversed 352 comparisons. Keep economic attribution in the lab. [Reusing staging inputs](focus-app/evidence/30/stager_next/README.md) reduced a second file load to 12.954 ms in a six-aircraft trial. Full SQL and memory effects are unmeasured.

### What reached the dashboard

**Full volume.** [Three cold SQL attempts](focus-app/evidence/30/dated/README.md#sql-deadline-at-full-density) each stopped in acquisition at the 900-second limit. The first timed out. The second reported `SQL_UNAVAILABLE` and preserved 615.499 s of completed source steps. Just 77.822 s went to capture and readback. Admission, snapshot construction, reporting rows and completing the source record took 537.677 s. The [third run](focus-app/evidence/30/dated/README.md#where-the-third-full-sql-run-stopped) recorded 444.324 s before storage and 196.655 s to check, compress, upload and recheck the snapshot manifest. SQL acknowledged 1,057,445 reporting rows in another 257.932 s, including 210.637 s in driver calls. The transaction was still open when the clock expired. None of these attempts published a plan. The Vercel preview displays an audited file export independently of those trials.

**Reduced workloads.** These trials used synthetic data, local SQL Server 2022, Python and authenticated Chromium sessions. Elapsed seconds include both executable and forecast work. The recovery sample repeats a run with an interrupted publication. Each column is a separate observation. Database setup and source seeding are outside the clock.

| Workload | Cold | Recovery | Warm repeat |
| --- | ---: | ---: | ---: |
| [50 aircraft, 23,176 released jobs and early dispatch](focus-app/evidence/30/double_sql/README.md) | 630.347 s | 689.377 s | — |
| [50 aircraft, 11,588 released jobs and early dispatch](focus-app/evidence/30/repeat_sql/README.md) | 562.861 s | 450.575 s | — |
| [50 aircraft, 3,040 jobs with all eTRAC dates](focus-app/evidence/30/dated/README.md#published-50-aircraft-study) | 288.217 s | 343.077 s | 307.940 s |
| [50 aircraft, same 3,040 jobs after changes](focus-app/evidence/30/dated/README.md#repeat-after-optimization) | 316.949 s | 262.425 s | 265.120 s |
| [50 aircraft, 3,040 jobs with Rust and input reuse](focus-app/evidence/30/dated/README.md#sql-trial-with-rust-and-verified-input-reuse) | 196.006 s | 201.173 s | 239.011 s |
| [50 aircraft, 3,040 jobs including early lead checks](focus-app/evidence/30/board_next/control/native.md) | 217.307 s | 247.394 s | 217.546 s |
| [50 aircraft, 2,897 jobs with CS722 at position 2](focus-app/evidence/30/board_next/cs722/native.md) | 217.228 s | 197.431 s | 197.255 s |
| [1 aircraft, 4,688 jobs with all eTRAC dates](focus-app/evidence/30/dated/README.md#published-one-aircraft-control) | 227.320 s | 330.579 s | 273.210 s |
| [50 aircraft, 5,000 jobs total](focus-app/evidence/26/fleet/README.md) | 243.041 s | 203.609 s | — |
| [1 aircraft, 4,688 released jobs](focus-app/evidence/30/staggered/pipeline/1/python.md) | 289.679 s | 291.434 s | 367.088 s |
| [1 aircraft, 7,500 lifetime jobs](focus-app/evidence/30/REPORT.md#one-aircraft-at-full-density) | 279.993 s | 276.926 s | 279.831 s |

**How soon can a crew act?** The [earlier 50-aircraft trials](focus-app/evidence/30/board_next/README.md) measured a separate authenticated lead before forecasting. The table gives the later manager view. For CS722, the lead saw 14 ready and 22 waiting assignments for eight mechanics after 149.998 s cold, 131.294 s with recovery and 131.857 s on repeat. The executable scheduled 2,207 jobs and held 690. With dates for all 405 shortages the forecast covered all 2,897 jobs. Its decisions matched the [CS722 control](focus-app/evidence/30/horizon/CS722.md) with 18 late aircraft and $4,364,175.69 in conditional cost. Replaying publication preserved 906 units across 89 frozen goals. The 80% share of potential rework at positions 2 and 3 is a test assumption.

The earlier 5,000-job test put **100 jobs on each aircraft**. A manager saw all 50 lines. The lead saw 24 dispatchable assignments and 12 held with reasons. The one-aircraft released test placed 442 jobs, with 891 waiting for parts and 3,355 waiting for predecessors. Its forecast placed all 4,688 conditionally. Treating those as dispatchable would overstate capacity.

In the [released-work SQL runs](focus-app/evidence/30/staggered/README.md#how-much-elapsed-time-did-scheduling-use), the two scheduling workers used **16.8%–22.6%** of elapsed time. In the cold run, scheduling took 56.371 s, independent validation 61.498 s and staging with readback 62.803 s. The shares at 50-aircraft density remain unknown.

**With all eTRAC dates supplied**, the one-aircraft control forecast all 4,688 released jobs. Each SQL sample froze 555 units against 12 shift goals. The first sample spent 45.124 s in the two scheduler processes, 46.302 s acquiring inputs, 47.098 s validating and 53.233 s staging and checking stored data. A warm forecast exceeded its first-pass budget share. The accepted executable retained 4,246 holds. All three authenticated views were ready by the simulated shift start.

**The dated 50-aircraft SQL test** matched the [independently audited file decisions](focus-app/evidence/30/dated/README.md#published-50-aircraft-study) and all 24 validation records. It froze 1,074 work units in 92 shift goals each time. Managers saw all 50 lines before the simulated shift. Together, the two scheduling workers used 19.7%–23.5% of elapsed time. The executable first pass exceeded its budget share on recovery. SQL logged real dates while the simulation tracked elapsed time from the synthetic cutoff. These runs use only 1.4% of full released volume.

**What changed in the second trial?** All 12 decisions and 48 validation records across both builds agreed with the [reduced file study](focus-app/evidence/30/dated/README.md#repeat-after-optimization). Combined scheduling fell from 60.675 to 53.710 s on the cold run. Slower retrieval, validation and staging contributed to an overall **28.733 s increase**. Recovery was **80.652 s faster** and the warm repeat **42.819 s faster**. The host was shared and each condition has one observation per build. No individual optimization can claim the total difference.

**The third reduced trial** used Rust for start searches and some JSON encoding. Scheduling and independent validation could reuse one verified input under separate leases. Each display matched the same decisions, 1,074 frozen units and 92 goals. The worker spent 18.0%–19.3% of elapsed time on scheduling. The synthetic cut and actual SQL clock still differed. Multiple changes and variable host load prevent attributing the improvement to Rust alone.

**When a part arrives early**, the executable can release work that was previously blocked. In the [three-shift test](focus-app/evidence/30/dated/shift_changes.md), repair preserved a feasible accepted forecast slot. Its projected $83,388.35 in penalties was avoidable. A separate full solve found an on-time finish. Frozen performance goals stayed intact.

**Why inputs merit attention.** In the second cold SQL run, storing the snapshot used 59.373 of 99.686 acquisition seconds. Inside storage, writing [90,514 roster pool memberships](focus-app/evidence/30/dated/README.md#what-costs-time-in-acquisition) took 21.526 s. That workload exists even with only 3,040 jobs. In a [separate SQL transport test](focus-app/evidence/04/PERSISTENCE.md), sharing the snapshot ID and compressing JSON reduced the transfer to 433.83 MB from 1,202.54 MB. Total time rose from 350.37 to 351.87 s. Smaller transfers alone did not shorten the run.

A [further reduced CS722 trial](focus-app/evidence/30/board_next/README.md#three-reduced-cycles-with-a-resident-app-process) reused one reconstruction per cut inside the restricted app process. Lead views arrived in **131.781, 125.295 and 123.331 seconds**. The manager saw both plans in **205.065, 185.903 and 189.605 seconds**. All 24 validation records passed. The trial preserved both plan decisions and the 906 frozen work units. These times cover 2,897 released jobs, with seeded input, a separate SQL clock and no workplace data.

**Testing a failure during acquisition.** In [two disposable SQL instances](focus-app/evidence/30/recovery_next/README.md), an interruption after 280,140 reporting inserts left no snapshot rows. Both retries verified the original 21,376 jobs and promoted the source once. Accelerated database recovery reduced the sampled log allocation from 1,096 to 328 MiB on this five-aircraft fixture. Total time including recovery was about 199 seconds in each instance. Scheduling and display were outside this test. Reading jobs, phases and edges in index order preserved the stored checks and produced mixed timings.

### Where the full fleet spent time

All three file runs passed independent executable validation with zero violations and zero required skips. Each column adds four consecutive measurements starting at first pull. The times exclude fixture generation, forecast, signing, publication and display. The shared host had different competing workloads during the trials.

![All three 50-aircraft tests exceeded 15 minutes during input promotion. The full eTRAC case reached executable validation in 45 minutes 53 seconds.](focus-app/evidence/30/readme/fleet-timing.svg)

| Elapsed time | [214,697 jobs, all dates](focus-app/evidence/30/dated/50/executable.json) | [214,697 jobs, five dates missing](focus-app/evidence/30/staggered/50/executable.json) | [375,000 lifetime jobs](focus-app/evidence/30/production/50/executable.json) |
| --- | ---: | ---: | ---: |
| First pull through input promotion | 1,256.334 s | 1,345.636 s | 2,002.323 s |
| Independent input replay | 624.913 s | 587.414 s | 972.136 s |
| Executable scheduling after replay | 831.684 s | 646.098 s | 1,378.128 s |
| Independent plan validation | 39.731 s | 30.843 s | 106.224 s |
| **Total through executable validation** | **2,752.662 s** | **2,609.991 s** | **4,458.811 s** |

**Preparing and verifying inputs took 68.3% of the elapsed time through executable validation with all dates and 74.1% with five dates missing.** In the earlier missing-date test, [writing the snapshot and reporting tables](focus-app/evidence/30/staggered/README.md#full-50-aircraft-pre-shift-timing) took 515.499 s within promotion. This step and independent replay alone consumed 1,102.913 s, already more than the entire 900-second budget.

- **Released work.** [Replay](focus-app/evidence/30/staggered/50/replay.json) recovered 956,932 dependency edges and 467,005 phases. This profile conservatively leaves every released job open. Peak worker memory reached 4,377 MiB through executable validation. Rust performed 215,268 candidate-start searches for the executable plan.
- **Upper-volume stress test.** On 50 aircraft with 4,500 baseline and 3,000 rework jobs each, the [validated executable](focus-app/evidence/30/decoder/README.md#executable-final) assigned 90,456 jobs to 2,835 people, preserved 179,544 blocked and counted 105,000 complete. All required checks ran with zero violations. Forty finish dates and costs remained unknown. Peak scheduler memory reached 5,962 MiB. The [sealed run timed out](focus-app/evidence/30/production/50/python.aa2143e.failure.json) during forecast at 7,000 s.
- **Intermediate check.** [Five aircraft with 37,500 jobs](focus-app/evidence/30/REPORT.md#five-aircraft-at-full-density) passed both independent validations in 860.984 s. Publication and display would still have to fit within the deadline.

On the [full-density CS722 trial](focus-app/evidence/30/board_next/README.md#full-cs722-deadline) with 204,675 released jobs, preparing the input took 386.959 seconds before snapshot storage. SQL acknowledged 1,997,897 reporting rows before the deadline. The shared disk filled up. No commit or promotion was demonstrated.

A [read-only simulation](focus-app/evidence/30/tail_next/README.md) supplied 671 additional job estimates after missed starts while preserving the crew, duty and release records on every previously scheduled job. Across six reduced cuts, 48 aircraft retained a finish throughout, up from 28. The remaining undated parts still prevent a complete fleet price. These estimates have no effect on the issued plan, frozen goals or scores.

### Why keep the full horizon

Use **14 or 21 days for reviewing workload**. Plan released work through delivery. Limiting new starts in the [3,040-job comparison](focus-app/evidence/30/horizon/README.md) cut combined scheduling and validation time by 28.2% and 16.7% respectively. It left 41 and 36 aircraft without finishes. The first shift held steady in this test. The shorter window changed 75 shared forecast phases within three days. At full density, $8.69 million of the original forecast penalty accrued after day 21.

In a [follow-up across five CS722 scenarios](focus-app/evidence/30/horizon/README.md#cs722-and-shorter-windows), the first shift matched at both limits for each set of inputs. A 14-day limit kept only seven of 50 forecast finishes. A 21-day limit kept 14. All 30 plans passed validation, including the checks on deferred jobs.

[Running the two complete plans concurrently](focus-app/evidence/30/horizon/PARALLEL.md) preserved every decision and proof in a reduced test. Each process still assigned the entire fleet against its own shared resources. Overlap used more memory. Variable host load prevents a reliable speed estimate. The original full forecast alone took 2,404.488 seconds, so concurrency by itself cannot meet the shift window.

[CS722 experiments](focus-app/evidence/30/horizon/CS722.md) vary repair arrivals independently of baseline work. The illustrative 80% share at positions 2–3 leaves 204,675 jobs visible at the cut. Another 42,300 repairs could appear over 14 days, 33,600 at CS722 or later. These are synthetic counts only. In a separate reduced forecast, adding 60 written repairs changed the assigned crew on 275 first-shift phases and added 113.75 person-hours. One aircraft finished 495 minutes later and stayed on time. A projected penalty alone would miss this disruption.

### What the validated fleet forecast covers

#### Complete eTRAC dates

The [full-density file study](focus-app/evidence/30/dated/README.md#full-density) put a conditional slot on every released job. Forty aircraft used matched rates. The other ten used a flagged average for their own minor model. Across 33 late aircraft, 264,590 late minutes cost **$12,533,252.70** in the synthetic scenario. The other 17 finish on time.

| Plan | Placed | Held | Named people | Priced finishes |
| --- | ---: | ---: | ---: | ---: |
| Executable | 70,143 | 144,554 | 2,646 | 10 of 50 |
| Forecast | 214,697 conditional | 0 | 2,852 | 50 of 50 conditional |

The executable plan held 35,427 jobs for parts and 109,127 for predecessors. An aircraft with blocked work retains an unknown executable finish and cost. Both plans checked all 956,932 edges. There were no prior commitments on this cut and no source for physical tool overlap. Neither plan used virtual workers.

The additional forecast took **2,404.488 s**, including 81.222 s of independent validation. The whole worker took **5,199.561 s**, including 19.814 s of fixture setup and 22.597 s of other overhead. Peak RSS reached 6,154 MiB. Rust enumerated 215,268 candidate start searches for the executable and 658,541 for the forecast. Zero improvement moves were enabled and both first passes exceeded budget. The cost is a projection of this plan, with no claim of optimality.

#### Earlier study with five missing dates

The [completed released-work run](focus-app/evidence/30/staggered/README.md#both-plans-validated-on-50-aircraft) took **4,550.856 seconds** including 21.013 s for fixture setup. Peak worker memory reached 6,030 MiB. Both plans accounted for every released job with zero violations and zero required checks skipped.

| Plan | Jobs placed | Jobs blocked | Named crew | Aircraft with estimated finishes |
| --- | ---: | ---: | ---: | ---: |
| Executable | 70,143 | 144,554 | 2,646 | 10 of 50 |
| Forecast | 202,805 conditional | 11,892 | 2,854 | 45 of 50 conditional |

Parts blocked 31,090 executable jobs directly. Predecessors held up 113,464 others. All 50 aircraft had a daily rate. Of 45 conditional finishes, 29 were late, with a combined **$10.79 million** in simulated penalties. Five aircraft still had unknown finishes and costs, so the fleet total remains unknown.

The forecast added **1,908.443 seconds** including independent validation. It was the longest planning step. Rust performed another 628,765 start searches. Both plans exceeded the configured 30-second first-pass budget. These tests used zero improvement moves and establish no optimality guarantee.

**Timing context.** The file benchmarks predate the latest SQL binding and source storage changes. The [28-page trial](focus-app/evidence/30/page_speed/README.md) reduced median writer preparation CPU from 105.970 to 82.938 ms on a fleet sample. It excluded disk writes. The earlier incomplete forecast spent 758.936 s on the neutral order and 839.693 s on economic reordering, including their checks. Preserve every row, hash and independent check. Then repeat the 50-aircraft SQL test at released-work density through authenticated display, including recovery. A faster scheduler alone cannot bring the measured input path under 900 seconds.

### Optimizations and measured effects

The comparisons below use matching inputs within each row. Wall time measures elapsed work. CPU measures processor use. Byte counts describe the stored or transmitted representation. Peak RSS measures resident memory for one process. These experiments differ in scale and timing boundaries, so their savings cannot be added.

| Change | Synthetic comparison | Before → after | Correctness check |
| --- | --- | ---: | --- |
| [Track overlapping qualification needs](focus-app/evidence/30/placement_next/README.md) | 50 aircraft and 30 teams, median neutral forecast placement CPU | 2.203 → 2.002 s | 6,891 bookings matched. Complete solve timings were mixed |
| [Read plan records by schema once per batch](focus-app/evidence/30/plan_decode/README.md) | Median CPU, 860-job executable and forecast candidates in both wire formats | 24.6–36.9% lower | Exact plan and content hashes. In-memory only, measured after the 23,176-job trials |
| [Page job and aircraft pairs](focus-app/evidence/30/job_pages/README.md) | First and last pages from 375,000 generated outcomes | 2.819 s and 2.937 s | 28,816 KiB peak resident memory in the generation and aggregation process. SQL and browser excluded |
| [Recheck identical SQL input for the forecast](focus-app/evidence/30/stage_sql/README.md) | First and second snapshot reads within one 11,588-job cycle, including verification | 34.599 → 3.275 s | 229,344,942 bytes read twice, eight independent checks passed. Staging peak rose to 1,470 MiB |
| [Resolve verified completions and review claims](focus-app/evidence/30/credit_next/README.md) | 375,000 frozen units on 50 synthetic lines, median in-memory event replay | 26.730 → 17.145 s | Identical job evidence, approval records and pooled totals in six runs |
| [Share dependency evidence within each SQL batch](focus-app/evidence/30/edge_sql/README.md) | 22,004 dependencies, median of four writes per layout | 18.34 → 9.60 MB, 2.356 → 2.809 s | 16 matching typed readbacks and clean rollbacks. Keep direct inserts |
| [Reuse dependency structure with fresh evidence](focus-app/evidence/30/edge_next/README.md) | One synthetic line, second cut, JSON bytes | 18,710,268 → 530,662 | All 22,387 edges reconstructed, offline experiment |
| [Test smaller SQL array batches](focus-app/evidence/30/typed_sql/README.md) | One synthetic line, mean time to insert three tables | 5.676 → 5.422 s | All 24 readbacks matched. Driver time grew, so keep the current batch limit |
| [Update corrected scoring facts](focus-app/evidence/30/points_next/SCALE.md) | 375,000 reviewed synthetic units, median corrected rescan versus 3,713 updates | 1.887 → 0.171 s | All 30 exact team totals matched in every trial. No schedule search, evidence preparation or SQL in these times |
| [Overlap readiness writes and snapshot preparation](focus-app/evidence/30/parallel_sql/README.md) | One aircraft, mean elapsed time for both operations | 5.837 → 3.998 s | All four tests rolled back. The normal serial commit matched all 30,732 readiness records |
| [Reuse verified qualification intervals](focus-app/evidence/30/solver_next/README.md) | 5,794 jobs on 50 aircraft, median CPU for forecast placement | 3.034 → 2.150 s | Same crew, ledger, plans, economic outcomes and independent checks |
| [Validate exact source-reference types](focus-app/evidence/30/admit_next/README.md) | 32,927 references, median CPU | 248.885 → 136.400 ms | All snapshot bytes matched. Overall admission improvement was inconclusive |
| [Copy unchanged SQL rows](focus-app/evidence/30/reuse_sql/README.md) | Five tables on day two, mean combined write time | 5.193 → 5.688 s | Slower with 33.5% less JSON. Both days passed 35-table readback |
| [Bind a source ID once per batch](focus-app/evidence/30/recovery_next/README.md) | 118,132 readiness gaps, calculated vs repeated ID | 29,409,894 → 21,022,522 JSON bytes | 24 batches, no repeat write after a failed snapshot transaction |
| [Book the first qualified crew once](focus-app/evidence/30/immediate_next/README.md) | Forecast placement, 50 aircraft with 1,454 jobs, median CPU | 576.914 → 537.109 ms | Same order, assignments and duties on two reduced workloads |
| [Scan Python cycles less frequently](focus-app/evidence/30/collection_next/README.md) | Forecast through validation and cleanup, 11,588 jobs, median CPU | 36.907 → 27.117 s | Research workers only. All 50 conditional finishes and proofs matched |
| [Verify discarded JSON entries in Rust](focus-app/evidence/30/fragment_next/README.md) | Generic read of 375,000 lifetime jobs, one pair | 107.007 → 50.047 s | Same retained facts and document checks over 47 frames |
| [Reuse exact UTC text](focus-app/evidence/30/times_next/README.md) | Validate forecast hashes on 800 jobs, median CPU | 103.645 → 83.337 ms | Both hashes and FINAL receipt identical |
| [Try a single indexed insert](focus-app/evidence/30/set_insert/README.md) | Three SQL tables with 36,940 rows, median | 8.410 → 8.390 s | Twelve matching readbacks and clean rollbacks. No consistent benefit |
| [Reuse committed duty totals during crew ranking](focus-app/evidence/30/rank_next/README.md) | Forecast placement for 1,760 jobs on five aircraft, median CPU | 860.308 → 744.303 ms | Same checked workers, assignments, duties, decisions and costs. |
| [Read shared snapshot dictionaries in Rust](focus-app/evidence/30/window_next/README.md) | Two 96 MiB frames, median CPU to unpack both | 2,314.777 → 1,842.324 ms | Both frame hashes and all 388,309 dictionary entries matched. Opt-in. |
| [Bind large SQL parameters explicitly](focus-app/evidence/30/binary_next/README.md) | 42,688 rows across five tables, median summed inserts | 5.211 → 4.701 s | Same typed readback. Edge insertion alone was slightly slower. Separate snapshot upload fell from 593.820 to 87.107 ms. Opt-in. |
| [Send a verified order change file](focus-app/evidence/30/delta_next/README.md#updates-deletions-and-a-verified-file-for-staging) | 213,897 master orders, full file → changes, JSON bytes | 95,982,576 → 5,127,079 | All 9,225 inserts, 500 completions and three removals reconciled. Verification and writing took 8.358 s locally. |
| [Generate only released orders](focus-app/evidence/30/staggered/README.md#selecting-inputs-before-scheduling) | 214,697 orders, median fixture traversal CPU | 1,131.3 → 460.4 ms | Same tasks and lifetime order indices. This change followed the timed fleet cut. |
| [Reuse typed conversions and release decoded rows](focus-app/evidence/20/pull/README.md#follow-up-with-the-depth-check-restored) | 2,225,310 rows, local capture and readback wall time | 302.642 → 182.538 s | Same 46 receipts after restoring JSON depth checks. |
| [Reuse timestamps and time-zone rules](focus-app/evidence/30/admission/README.md) | 7,500 jobs, median admission CPU | 5.205 → 4.780 s | Same record and evidence checks. Sample ranges overlap. |
| [Process proven forward graphs once](focus-app/evidence/30/admission_next/README.md) | 4,688 released jobs, median admission CPU | 2,822.362 → 2,644.388 ms | Same snapshot and 30,733 readiness gaps in six paired runs. Graphs with backward edges retain the general checks. |
| [Compile common job pairs by minor model](focus-app/evidence/30/template_reuse/README.md) | 18 aircraft with common job IDs, median graph expansion CPU | 4.271 → 2.110 s | All 277,362 edges and evidence matched. Endpoints stayed on the same aircraft. |
| [Bind validated values directly and hash in schema order](focus-app/evidence/30/projection/README.md) | 9,338 rows, combined median CPU | 420.031 → 295.823 ms | Same manifest and readback hashes using a simulated database cursor. |
| [Write dense rows in database column order](focus-app/evidence/30/bind_next/README.md) | 42,688 rows across five tables, median preparation CPU | 1,802.394 → 1,506.582 ms | 16.4% less CPU. Ten identical JSON batches using a test cursor. Database execution excluded. |
| [Prepare a batch ahead and compress dense JSON](focus-app/evidence/30/transport_next/README.md) | 42,688 rows on SQL Server, median summed insert time | 7.425 → 6.589 s | 75.58% fewer parameter bytes. All typed fields matched on readback. Opt-in trial. |
| [Check ordered rows during SQL upload](focus-app/evidence/30/transport_next/README.md#checking-the-manifest-during-upload) | Same shape, separate trial including the second digest check | 9.579 → 8.594 s | Corrupt digest detected with 20,112 rows in flight. Rollback left zero. |
| [Reuse digest dictionaries across snapshot blocks](focus-app/evidence/30/snapshot50/README.md) | 375,000 jobs, encoded bytes | 576,974,888 → 393,077,416 | All 47 blocks round-tripped below the 512 MiB limit, with the same logical SHA-256. |
| [Verify complete groups of snapshot values](focus-app/evidence/30/dense_next/README.md) | One aircraft, median CPU to verify and restore the dense snapshot | 6,905.510 → 5,588.660 ms | All 93,428,577 expanded bytes matched. Values split across fragments still receive individual checks. |
| [Specialize decoding of typed batches](focus-app/evidence/30/staging50/README.md#specialized-typed-reader) | Same 47 blocks, time to reconstruct objects | 1,054.691 → 670.634 s | Both hashes and all collection counts matched. Still above the 120 s staging allowance. |
| [Read a sealed revision once per fixture rebuild](focus-app/evidence/30/ingest_next/README.md) | 46 datasets, median CPU through input readback | 2,014.389 → 1,254.952 ms | Same source, restored settings and rebuilt snapshot. |
| [Detach scalar gap records directly](focus-app/evidence/30/ingest_next/README.md) | First write of 30,733 readiness gaps, median CPU | 608.668 → 361.878 ms | Same bytes in 266 files, including the current revision. |
| [Reuse unchanged validated fields](focus-app/evidence/30/manifest_next/README.md) | 42,688 rows, median CPU for in-memory and stored-page manifests | 734.873 → 654.574 ms and 1,563.132 → 1,432.747 ms | All 40 manifests matched, including type and ordering checks. |
| [Encode first-write JSON in Rust](focus-app/evidence/30/encode_next/README.md) | 64 batches and 42,688 scalar rows, median CPU | 271.915 → 209.938 ms and 622.072 → 477.079 ms | Identical inventory and manifests. Independent JSON readback stays in Python. |
| [Reuse the same candidate hash across adjacent proofs](focus-app/evidence/30/receipt_next/README.md) | 860 jobs, combined stager and signer hash passes across both plans | 10 → 4 | Same receipt IDs, decisions and corrupt-input rejections. Each worker starts fresh. |
| [Sync private page names together](focus-app/evidence/30/storage_next/README.md) | 56 pages, median persistence wall time in two trials | 139.006 → 83.169 ms and 147.115 → 81.325 ms | Identical files in all 16 pairs. Whole-transaction times were mixed. |
| [Count available crew with minute masks](focus-app/evidence/30/solve_next/README.md) | 15,000 jobs, one elapsed observation per variant with validation | Executable 26.337 → 28.934 s, forecast 65.847 → 53.587 s | Both decisions and full proofs matched. Some overloaded bookings slowed down. |
| [Skip closed shifts with binary search](focus-app/evidence/30/staggered/README.md#scheduling-checks) | 12,000 lookups on 120-day calendars, median CPU | 110.830 → 74.849 ms | Same search results with a test booking callback. |
| [Verify the first ranked crew together](focus-app/evidence/30/crew_next/README.md) | Three aircraft, 2,125 jobs, shift reconstructions | 581 → 393 | Bookings, duty and independently checked choices matched. Busy-pool CPU rose from 27.03 to 30.19 µs per request. |
| [Reuse each worker’s free intervals](focus-app/evidence/30/free_geometry/README.md) | 1,000 placement requests on one shared shift, median CPU | 596.052 → 393.941 ms | Same crew selection and placement traces. |
| [Skip workers whose remaining gaps are too short](focus-app/evidence/30/saturated/README.md#full-schedule-comparison) | 15,000 jobs, executable / forecast wall time including validation | 29.917 → 27.745 s / 54.742 → 50.932 s | Identical candidates and proofs. One pair per purpose, fixed decision clock. |
| [Reuse independently checked assignments and hash each new candidate once](focus-app/evidence/30/candidate_next/README.md) | 4,688 jobs, two paired runs per plan with full validation | 19.2–20.8% less executable CPU and 7.6–13.6% less forecast CPU | Same candidate, decisions and validation digests. The test forced the fleet encoding on one aircraft. |
| [Reference the sealed graph and frame the publication](focus-app/evidence/30/artifact/README.md#measured-forecast-and-representation-trials) | 7,500-job forecast, bytes before gzip | 41,641,544 → 2,720,779 | Exact reconstruction in a forced format trial. Signed publication timing excluded. |

Local capture and readback took **39.7% less elapsed time**. The 375,000-job snapshot became **31.9% smaller** and fit under the existing size limit. The two-aircraft scheduling comparison saved **7.3% on executable planning** and **7.0% on forecasting**, including validation.

The [storage design](focus-app/docs/execution/PERFORMANCE.md#graph-references-in-the-published-plan) preserves full values and rejects invalid lengths. It saves space by storing repeated values once and checking references against the immutable snapshot. Truncating job identifiers could make distinct orders indistinguishable.

### Performance reporting and the dashboard

[Try two shifts on one fleet](focus-app/evidence/30/points_next/period.html) or [see the walkthrough](focus-app/evidence/30/points_next/CREDIT.md). Across 57 synthetic work histories, adding repeated forecasts double-counted penalties in 45 histories. The [joint score](focus-app/evidence/30/points_next/RECURRING.md) priced each delivery once and preserved all 1,533 strict cost comparisons. Prerequisite and successor shares sum to their contribution within that one result. The scheduler sets priorities. Job credit is retrospective.

[Two teams sharing inspectors](focus-app/evidence/30/points_next/JOINT.md) had 30 feasible combinations of six ready jobs. Adding the teams' separate loss estimates overstated cost in 12 and understated it in eight. Price the work once across all aircraft. Allocate the resulting points to jobs only for explanation. In one case a team's allocated share rose while the forecast worsened by $1,509.11. Its own reviewed score correctly fell. The [offline example](focus-app/evidence/30/points_next/joint.html) shows both views.

The [fleet scoring experiment](focus-app/evidence/30/points_next/DECISION.md) evaluated 40 feasible work combinations competing for 50 aircraft’s inspection slots. Exact matching with independent cost bounds enabled 761 comparisons between choices with different costs. The candidate favored the less expensive choice in every pair. In 95 pairs, ignoring QA contention reversed the economic preference. Job contributions share the team total. Low slack helps [identify vulnerable handoffs](focus-app/evidence/30/points_next/SLACK.md).

The [single-delay test](focus-app/evidence/30/points_next/DECISION.md#what-if-the-pre-shift-assumptions-change) changed one prerequisite by 20 minutes for each of the 50 aircraft in turn. The full plan remained best in all trials. Seven changes reversed at least one comparison between partial outcomes. Review affected decisions before using forecast points for any team.

In a separate [728-job scheduling test](focus-app/evidence/30/points_next/RESCUE.md), a cheaper feasible sequence on the same cut reduced the conditional estimate by **$975,849.27 (5.48%)**. The comparison withheld the score. This deliberately congested study disabled improvement moves and measures a missed planning opportunity. It establishes no realized savings or labor grade.

The [team points lab](https://focus-ad-astra.vercel.app/#points) compares verified output, adherence and sequence charges across nine outcomes on the same 400-minute plan. A missed critical handoff replaced by 100 minutes of verified extra work currently scores 95.0. A [proposal under review](focus-app/docs/execution/dashboard/README.md#compare-team-points) scores that substitution at 82.5. Both award 100 for finishing the 300 remaining minutes after an approved kit delay. Effort alone earns no output points. Keep resource bottlenecks and fleet dollar estimates visible separately.

A [six-shift scoring replay](focus-app/evidence/30/points_next/README.md) found no off-plan substitutions. Of 23,448 frozen standard minutes, 68.4% were marked MUST. That exceeds the 35% pilot limit. Retain the current demonstration rule while checking the critical handoffs and excusal process.

The [browser test](focus-app/docs/execution/dashboard/hosted-browser.json) checked 98 layouts and seven widths for both the nine team scenarios and all 40 fleet choices. In-page queries on 15,912 synthetic team-shifts took a median 12.85 ms and p95 of 15.4 ms across 30 trials. These exclude SQL and network latency.

[Streaming team-shift results](focus-app/evidence/22/range/README.md) lets the service pool exact minutes in one pass. It no longer needs to retain every input row. These are historical application measurements on generated rows with matching response hashes. They exclude SQL, network and browser time.

| Report | Team-shifts | Peak process memory, before → after | Elapsed including row generation, before → after |
| --- | ---: | ---: | ---: |
| Quarter | 8,832 | 134,404 → 34,356 KiB | 15.048 → 9.020 s |
| Custom 400 days | 38,400 | 474,640 → 36,600 KiB | 61.381 → 36.651 s |
| Four-year summary | 140,256 | 220,908 → 39,544 KiB | 29.755 → 40.094 s |

The 400-day report used **92.3% less peak memory** and spent 5.104 s outside row generation, including result verification. The four-year summary used less memory but took longer. A [later run](focus-app/evidence/30/readme/range.json) reproduced the 400-day results in 19.427 s with a 42,876 KiB peak. This separate observation includes row generation.

**Interactive date ranges.** A [separate SQLite prototype](focus-app/docs/execution/dashboard/ranges/README.md#recorded-query-performance) read indexed summaries by building, position or team and production date. It kept a consistent revision across windows of up to 400 days. Summary requests avoided loading job details. These measurements include simulated access checks, SQL, pooling and serialization. They exclude grading, network traffic and rendering.

| Scope and range | Median of 20 warm reads | 95th percentile | Peak process memory |
| --- | ---: | ---: | ---: |
| Team shift | 0.126 ms | 0.429 ms | 15,104 KiB |
| Building day | 0.528 ms | 0.828 ms | 15,104 KiB |
| Building week | 2.478 ms | 3.324 ms | 15,104 KiB |
| Position 2 quarter | 9.833 ms | 12.574 ms | 15,488 KiB |
| Building quarter | 33.421 ms | 44.844 ms | 15,792 KiB |
| Building custom 400 days | 156.623 ms | 391.590 ms | 19,988 KiB |

A separate sequence of [1,000 mixed queries](focus-app/docs/execution/dashboard/ranges/results.json) peaked at 23,808 KiB. Production still needs scoped queries against the application database and verified team-to-position and building assignments.

**Browser rendering.** In a [six-aircraft dashboard trial](focus-app/evidence/27/REPORT.md), all 220 Chromium navigations passed. Median time from navigation to a ready view was **117 ms**, with **306 ms at the 95th percentile**. This excludes login, browser launch and the planning run.

### Test limits and reproduction

- [Python remains the reference](focus-app/docs/execution/NATIVE_DECISION.md). Optional Rust handles initial fixture JSON, single-role start searches and dictionary encoding and reconstruction in synthetic benchmarks. Python retains crew selection, booking and independent validation. On [one aircraft with released work](focus-app/evidence/30/staggered/README.md#scheduling-checks), both engines agreed on decisions. Python took 74.229 s and the native trial 139.568 s under different concurrent loads. A fleet speedup from Rust is unproven.
- The recent trials used a shared Linux host with four virtual CPUs, 16 GiB RAM and CPython 3.12.14. The released-work SQL test used a monotonic clock because real SQL timestamps differed from the synthetic shift clock. It disabled optional solver search and improvement moves and recorded cost-steering and forecast-budget warnings. These trials establish neither optimal cost nor production latency.
- [Check the saved results and repeat the tests](focus-app/README.md#technical-optimization-and-performance). See [full benchmark history](focus-app/evidence/30/REPORT.md), [detailed timing and memory limits](focus-app/docs/execution/PERFORMANCE.md) and the [GitLab data path](focus-app/docs/execution/GITLAB_DATA_PIPELINE.md) for the planned workplace trial.

## What has been measured

The following earlier trials isolate individual steps or use smaller workloads. The [timing review](focus-app/docs/execution/END_TO_END_PERFORMANCE.md) and [profiling results](focus-app/evidence/16/profiling/README.md) describe the measurement boundaries.

<details>
<summary>Historical planning, storage and dashboard trials</summary>

| Workload | Measurement | What it established |
| --- | --- | --- |
| [50 aircraft, 5,000 jobs, authorized browser](focus-app/evidence/26/fleet/README.md) | 243.04 s cold and 203.61 s with recovery | 2,354 complete, 2,644 scheduled and 2 held. First shift, no incumbent, improvement moves disabled. |
| [One aircraft, 2,400 open jobs, CPU profile](focus-app/evidence/20/profile/README.md) | Two samples through candidate validation | Reading the snapshot and rebuilding the cut took 31–39% of scheduling samples. Assignment decoding took 22%. |
| [50 aircraft, 800 jobs, two SQL runs](focus-app/evidence/20/fleet/README.md) | 76.007 s and 112.025 s including forecast verification | Matching assignments and costs. Replays using the same key reused the plans. Upstream source preparation and authorized display are outside these timings. |
| [50 aircraft, 375,000 jobs, compact projection](focus-app/evidence/20/packing/README.md) | 130.57 MB for jobs, phases and dependency links | 750,400 phases and 1,295,851 dependencies. Two methods produced identical hashes. Other inputs and scheduling remain outside this trial. |
| [One aircraft, 7,500 jobs, lossless storage](focus-app/evidence/20/packing/README.md) | 114.24 → 6.77 MB before gzip | Two byte-identical round trips. The approach would fit the current limit by multiplication. Fleet memory and performance remain open. |
| [50 aircraft, 800 jobs, publication and repair](focus-app/evidence/19/fleet/README.md) | 93.702 s and 79.702 s through verified executable publication | 105 named workers. The second cut took 167.047 s including the forecast. All 50 delivery projections priced, ten at same-model averages. Fixture sources, no web display. |
| [One aircraft, 7,500 jobs, format experiment](focus-app/evidence/19/manifest/CAPACITY.md) | Snapshot 114.24 → 23.99 MB, forecast 36.63 → 7.72 MB | Lossless experimental packing. Even the smaller snapshot would exceed the current limit at 50 times this density. |
| [50 aircraft, 800 jobs, three staffing scenarios](focus-app/evidence/18/fleet/README.md) | 12.140–30.371 s per cut through final validation | Twelve checks over two shifts and repeats, all 15 groups covered. Input work took 69% of total time. Eight finishes depended on a qualified substitute when a mechanic was absent. |
| [One aircraft, 7,500 jobs, 25,874 links](focus-app/evidence/18/volume/README.md) | 107.922 s including a 1.730 s independent recheck | Rebuilding from sealed inputs took 39.752 s. Crews were assigned to 2,146 jobs, with 5,354 deferred. Completion and cost remained unknown. |
| [50 aircraft, 800 jobs, two shifts](focus-app/evidence/17/fleet/README.md) | 15.612 and 17.046 s for shift 1, 15.915 and 14.521 s for shift 2 | Local inputs through candidate validation. Both inspector-absence runs kept all 50 delivery estimates. A mechanic absence left 42 known. [One additional qualified alternate](focus-app/evidence/17/fleet/Contingency.md) restored all 50. |
| [One aircraft, 7,500 jobs, paired comparison](focus-app/evidence/17/reuse/README.md) | 49.434 s without reuse, 17.328 s with reuse | Solve and validation only, same decisions. Input setup, admission and verification separately took 64.169 s. |
| [50 aircraft, 375,000 open jobs](focus-app/evidence/15/volume/REPORT.md) | 29.050 s | Census and dependency checks for 920,494 hard links. Zero cross-aircraft links or cycles. This trial stopped before assigning crews. |
| [One aircraft, 7,500 open jobs](focus-app/evidence/15/volume/REPORT.md) | 63.069 s | Input preparation through candidate validation. The scheduler placed 2,146 jobs and deferred 5,354. |
| [50 aircraft, 6,000 open jobs](focus-app/evidence/16/positions/README.md) | 65.926 and 70.955 s | Two runs through first-pass validation. Both placed 1,842 jobs, blocked 33 and deferred 4,125. All 50 delivery dates remained unknown. |
| [50 aircraft, 700 template jobs](focus-app/evidence/15/REPORT.md) | 14.389 and 15.263 s | Scheduling worker, candidate storage and checks. The runs agreed on 600 scheduled and 100 blocked jobs. |

Two [5,000-job plans](focus-app/evidence/20/dynamic/README.md) tested a change in fleet membership. Each produced 48 delivery forecasts and two blocked aircraft.

Two [fixture benchmarks](focus-app/evidence/20/fixture_speed/README.md) reduced CPU time to prepare 23,714 projection rows by 71–82%. The stored bytes and verification hashes matched in both runs. SQL timing needs a separate test.

A [standalone compression test](focus-app/evidence/20/sections/README.md) reconstructed a 114.25 MB aircraft section from 7.16 MB. The isolated reader peaked at 78,252 KiB. Serial processing of 50 similar sections could consume the entire 900-second allowance. This format remains experimental.

[Fleet observation replay](focus-app/evidence/21/fleet/README.md) tracked all 14 units on 12 aircraft during the first shift. The final repeat admitted zero duplicate credits. [Snapshot replay](focus-app/evidence/20/replay_optimization/README.md) on one 7,500-job aircraft fell from 26.69 to 13.46 seconds and peak memory dropped by about 120 MiB. [Hashing 20,000 synthetic assignments](focus-app/evidence/20/candidate_hash/README.md) used 49,260 KiB at peak, down from 214,876 KiB. These isolated measurements exclude full-fleet scheduling and display.

[Position ownership](focus-app/evidence/22/ownership/README.md) reconciled jobs split across stations and a mid-shift transfer using synthetic assignments. A [four-year worker](focus-app/evidence/22/long_range/README.md) covered 140,256 team-shifts in four windows with 40,032 KiB peak process memory. The [direct encoding experiment](focus-app/evidence/20/direct/README.md) recovered all 114,237,609 bytes from a 6,766,576-byte representation on one aircraft. All three remain isolated experiments.

[The full-density storage trial](focus-app/evidence/20/scale/README.md) packed **375,000 jobs on 50 aircraft** in 322.89 MiB. Reconstructing each line verified every original byte. Of these jobs, 755 were blocked and stayed visible. All aircraft had a daily rate, including 16 clearly marked minor-model estimates. The two workers took 951.76 seconds including a 62.17-second stagger. They processed separate synthetic captures before any global solve. The 900-second target remains open.

[Reusing qualification checks](focus-app/evidence/20/hotpath/README.md) cut the scheduler’s qualification table from 4.38 MB to 0.88 MB in a 7,500-job overload test. The repeat used 7% less solve CPU. The first timing pair had competing work. Both pairs returned identical schedules and all 15 required validation groups passed. The roster covered 2,146 jobs and left 5,354 deferred, so delivery remains unknown.

[The calendar and staffing trial](focus-app/evidence/20/horizon/README.md) found that the calendar ended before 49 deadlines. Adding five explicit synthetic work dates cleared those warnings without changing due dates. Three ordinary dense aircraft alone needed 1,544,340 mechanic minutes. The entire extended roster could supply at most 678,840. Keep this case for overload testing. A representative shift also needs a mix of completed, started and remaining work and a dated roster.

</details>

## Try it on synthetic data

Use CPython 3.12 from the repository root. The census checks the demo inputs. The CLI trial builds, publishes and verifies two small plans in temporary storage. The last command checks the archived 50-aircraft evidence.

```sh
cd focus-app
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[verify,dev]" -c requirements.lock
python -m focus.cli census --dry-run --mode fixture --scenario manufacturing_demo --cutoff 2026-10-26T10:00:00Z
python -m evidence.20.replay
python -m evidence.21.replay --out /tmp/focus-observations
python -m evidence.22.replay --out /tmp/focus-evaluations.json
python -m evidence.22.range.trial --check
python -m evidence.20.fleet.audit
python -m evidence.26.fleet.compare evidence/26/fleet/results
```

See the [application guide](focus-app/README.md) for Windows instructions, the demo web app, tests and database prerequisites. Use the [local workspace](focus-app/README.md#open-the-dashboard) to inspect planned and completed work. Each assignment requires a fresh dispatch decision.

## Continue development

| Need | Start here |
| --- | --- |
| Who does what next | [Codex and Kiro handoff](#codex-and-kiro-handoff), [performance implementation prompts](starter-kit/performance-10x/implementation/README.md) |
| What the owner asked for | [Dated instructions](focus-app/docs/execution/OWNER_REQUIREMENTS.md), [decisions](focus-app/docs/execution/DECISIONS.md), [specification review](focus-app/docs/execution/SPEC_CONFLICTS.md) |
| Schedule rules and priorities | [Constraints](docs/reference/06_SCHEDULING_CONSTRAINTS.md), [eligibility](docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md), [late-cost objective](docs/reference/05_ECONOMIC_OBJECTIVE.md), [rate fallback](focus-app/evidence/14/d36/REPORT.md) |
| Source data and storage | [GitLab and Python](focus-app/docs/execution/GITLAB_DATA_PIPELINE.md), [queries](focus-app/queries/), [application schema](focus-app/schema/), [SQL guide](focus-app/docs/sql/INDEX.md) |
| Implementation and evidence | [Engine](focus-app/focus/engine/), [tests](focus-app/tests/), [stage reports](focus-app/evidence/), [machine-readable status](focus-app/docs/execution/STATUS.json) |
| Shift performance | [Grading requirements](focus-app/docs/execution/PERFORMANCE_GRADING.md), [scoring policy](docs/reference/15_SCORING_POLICY_DECISION.md), [Gridiron](docs/reference/12_GRIDIRON.md) |
| Remaining work | [Delivery plan](focus-app/docs/execution/SCHEDULING_DELIVERY.md), [ordered stages](prompts/README.md), [acceptance cases](docs/reference/13_ACCEPTANCE_CATALOG.md) |

The application lives in **`focus-app/`**. Run application commands there and change its schema through its generators. The top-level [original specification](SPECIFICATION.md), reference documents, prompts, SQL, fixtures and tools preserve the starting requirements. Later owner decisions and reviewed corrections are recorded under `focus-app/docs/execution/`. Read [the development brief](AGENTS.md) and the latest progress entry before resuming work.

GitHub Actions and [GitLab CI](.gitlab-ci.yml) verify synthetic inputs. There is no scheduled production connection or deployment in this repository. Keep workplace data, employee records, private queries and credentials in approved company storage.
