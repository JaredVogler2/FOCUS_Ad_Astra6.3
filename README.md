# FOCUS Ad Astra 6.3

FOCUS plans aircraft final assembly across a shared workforce. A planner should be able to select any aircraft and see which jobs can start, who can perform them, what is blocking the rest and how a delay changes the expected delivery cost. The performance service compares verified work with the frozen plan crews received.

**Development checkpoint · December 13, 2026**

[Open the dashboard](focus-app/README.md#open-the-dashboard) · [Dashboard verification](focus-app/evidence/27/REPORT.md) · [50-aircraft timing and recovery](focus-app/evidence/26/fleet/README.md)

The [24 operational views](focus-app/evidence/27/REPORT.md) passed 220 automated checks across iOS and Classic layouts. Explore [shift performance](focus-app/evidence/27/screenshots/manager-performance-ios-1280.png), [parts and flow impact](focus-app/evidence/27/screenshots/manager-supply-ios-1280.png), [shift handoff](focus-app/evidence/27/screenshots/manager-turnover-classic-1280.png) and [a mechanic’s day](focus-app/evidence/27/screenshots/mechanic-a05-mechanic-ios-390.png). These screens use the six-aircraft demo. Position and building attribution and specialist queue ownership remain open.

The optional [team league](focus-app/evidence/28/REPORT.md) lets a reviewer open a [revised week](focus-app/evidence/28/screenshots/gridiron-league-ios-1280.png), inspect a [team card](focus-app/evidence/28/screenshots/gridiron-team-ios-390.png) and replay a [specific game](focus-app/evidence/28/screenshots/gridiron-game-ios-1280.png). All 64 layout and width checks passed. Individual leaderboards are blocked. The game runs separately from scheduling and shift grading.

The [digital twin](focus-app/evidence/29/REPORT.md) reconciles earned minutes, planned work and forecasts separately. [Test a staffing change](focus-app/evidence/29/screenshots/Scenario-desktop.png) without moving a commitment, or [see why a job ranks first](focus-app/evidence/29/screenshots/Explanation-desktop.png). The closed six-aircraft trial preserved the accepted plan and evaluation history.

On **50 synthetic aircraft with 5,000 jobs**, the manager saw all 50 lines in Chromium **243.04 seconds** after the cut. A second full run recovered from an interrupted publication and took **203.61 seconds**. The team lead saw 24 dispatchable assignments and 12 held assignments with reasons. Independent planning checks found zero violations and zero required skips.

[One aircraft with 7,500 jobs](focus-app/evidence/30/REPORT.md) reached the authorized dashboard in **277–280 seconds** across cold, recovered and repeat SQL runs. The reference run used zero improvement moves. The report details search and clock warnings.

[Five aircraft with 37,500 jobs](focus-app/evidence/30/REPORT.md#five-aircraft-at-full-density) passed independent executable and forecast validation with zero violations and zero required skips. The fixture took **860.984 seconds** before SQL publication and display. [Replay six shifts](focus-app/README.md#replay-six-synthetic-shifts) or inspect the [team scorecard](focus-app/evidence/30/simulation/team-performance.png) and [crew timeline](focus-app/evidence/30/simulation/timeline.png).

**The 325,000–375,000-job target remains open.** At 375,000 jobs the measured 182.538 seconds covers input acquisition and readback only. The full scheduler, publication and authorized display still need a compact input format and an end-to-end trial at that density. All current evidence is synthetic.

[Manager view](focus-app/evidence/26/fleet/results/cold/management.png) · [Team Lead](focus-app/evidence/26/fleet/results/cold/team-lead.png) · [Performance over time](focus-app/evidence/26/screens/rollups.png) · [Mobile schedule](focus-app/evidence/26/screens/my-day-mobile.png)

A [two-shift trial](focus-app/evidence/19/REPORT.md) kept eight start times after a mechanic became unavailable. Eight [observation feeds](focus-app/evidence/21/REPORT.md) track actual work, reviewed exceptions and changes to a frozen goal. The [performance service](focus-app/evidence/22/REPORT.md) stores versioned results and computes comparisons from exact work quantities.

A [completed synthetic season](focus-app/evidence/25/REPORT.md) recorded 31 played games and two held for uncertain evidence. Corrected Week 8 results updated the standings through Week 10 and preserved the original revisions. [Seven SQL integration checks and the upgrade through version 11](focus-app/evidence/25/sql-checks.txt) passed. The separate [50,000-game calibration](focus-app/evidence/25/calibration.md) passed. Gridiron has no effect on manufacturing decisions or the scheduling clock.

[Weekly team game](focus-app/evidence/24/REPORT.md) compares six synthetic teams over a separate 12-week history. It carries forward ratings for a week with no planned work and withholds them if an input is missing or minutes fail reconciliation. The restricted SQL reader matched all nine input views before and after a correction. League results never drive manufacturing decisions.

In the [offline dashboard](focus-app/docs/execution/dashboard/index.html), choose **Recognition → Team game** as the building director. Select Week 8 and switch between Original and Revised to see a late completion restore 60 planned minutes. [The browser test](focus-app/docs/execution/dashboard/game-browser.json) verified eight weeks at seven widths including the revision. It made no network requests. The role selector demonstrates the interface only.

[Weekly readback](focus-app/evidence/24/parity.json) matched every rating and receipt in weeks 1–6. Only Steel differed in weeks 7–8, as expected from the deliberate discrepancy in its file history. The [retention test](focus-app/evidence/24/store.json) removed 3,028 synthetic player records and preserved all six team ratings and their 30 measures.

A [single synthetic pull](focus-app/evidence/20/pull/README.md) captured and checked 2,225,310 rows, including all 375,000 jobs, in 182.538 seconds after optimization and a JSON depth correction, down from 302.642 seconds. All 46 dataset receipts matched. Two [5,000-job plans](focus-app/evidence/20/dynamic/README.md) tested a change in fleet membership. Each produced 48 delivery forecasts and two blocked aircraft. The full cut still exceeds the V1 snapshot limit before scheduling.

Two [fixture benchmarks](focus-app/evidence/20/fixture_speed/README.md) reduced CPU time to prepare 23,714 projection rows by 71–82%. The stored bytes and verification hashes matched in both runs. SQL timing needs a separate test.

A [standalone compression test](focus-app/evidence/20/sections/README.md) reconstructed a 114.25 MB aircraft section from 7.16 MB. The isolated reader peaked at 78,252 KiB. Serial processing of 50 similar sections could consume the entire 900-second allowance. This format remains experimental.

[Fleet observation replay](focus-app/evidence/21/fleet/README.md) tracked all 14 units on 12 aircraft during the first shift. The final repeat admitted zero duplicate credits. [Snapshot replay](focus-app/evidence/20/replay_optimization/README.md) on one 7,500-job aircraft fell from 26.69 to 13.46 seconds and peak memory dropped by about 120 MiB. [Hashing 20,000 synthetic assignments](focus-app/evidence/20/candidate_hash/README.md) used 49,260 KiB at peak, down from 214,876 KiB. These isolated measurements exclude full-fleet scheduling and display.

[Run the application](focus-app/README.md) · [Work completed and next steps](focus-app/docs/execution/PROGRESS.md) · [Planning assumptions](focus-app/docs/execution/GOALS.md) · [Role dashboards](focus-app/docs/execution/ROLE_DASHBOARDS.md) · [Reports and workbooks](focus-app/docs/reports/README.md)

## Explore the dashboard

Download [the interactive preview](focus-app/docs/execution/dashboard/index.html) and open it locally in a browser. The [walk-through](focus-app/docs/execution/dashboard/README.md) covers the 14 roles, date controls, missed work, shared reports and QA handoffs. Start as building director, select a position and team, then compare two periods. For support queues try **Supply chain** and inspect Kit K4 alongside Tag T9. Use **Fleet delivery** to inspect the two SQL runs and select an aircraft for pricing evidence. Open **Shift evidence** to trace progress on an independent six-aircraft plan. All data is synthetic. Choosing a persona changes the demonstration only.

Select **Shift results** as the building director. The [first example](focus-app/evidence/22/receipt.json) tracks 242 credited minutes, 240 excused minutes and 766 minutes still missed. An unclassified sequence event holds back the combined score. The [50-aircraft example](focus-app/evidence/22/fleet.json) shows the single team with work scheduled that shift. All grades are demonstrations.

[![FOCUS archived shift results](focus-app/docs/execution/dashboard/results.png)](focus-app/docs/execution/dashboard/README.md)

Select **Recognition** to trace an event back to its aircraft, job and verified shift result. The [team recognition replay](focus-app/evidence/23/REPORT.md) tests how a late void changes one team's points while preserving its earlier evidence. The [50-aircraft example](focus-app/evidence/23/fleet.json) reversed 104 minutes and 20.8 points exactly once. Points have no influence on staffing, eligibility, pay or grades.

A [400-day synthetic read](focus-app/evidence/22/range/README.md) across 32 teams used 36,600 KiB of peak memory. The application computed results in 5.104 s, excluding generation and SQL retrieval. A [separate historical query trial](focus-app/docs/execution/dashboard/ranges/README.md) covers four years of synthetic data. It measures pooled counts, query time, scoped access and memory independently of scheduling and rendering.

[Position ownership](focus-app/evidence/22/ownership/README.md) reconciled jobs split across stations and a mid-shift transfer using synthetic assignments. A [four-year worker](focus-app/evidence/22/long_range/README.md) covered 140,256 team-shifts in four windows with 40,032 KiB peak process memory. The [direct encoding experiment](focus-app/evidence/20/direct/README.md) recovered all 114,237,609 bytes from a 6,766,576-byte representation on one aircraft. All three remain isolated experiments.

[The full-density storage trial](focus-app/evidence/20/scale/README.md) packed **375,000 jobs on 50 aircraft** in 322.89 MiB. Reconstructing each line verified every original byte. Of these jobs, 755 were blocked and stayed visible. All aircraft had a daily rate, including 16 clearly marked minor-model estimates. The two workers took 951.76 seconds including a 62.17-second stagger. They processed separate synthetic captures before any global solve. The 900-second target remains open.

[Reusing qualification checks](focus-app/evidence/20/hotpath/README.md) cut the scheduler’s qualification table from 4.38 MB to 0.88 MB in a 7,500-job overload test. The repeat used 7% less solve CPU. The first timing pair had competing work. Both pairs returned identical schedules and all 15 required validation groups passed. The roster covered 2,146 jobs and left 5,354 deferred, so delivery remains unknown.

[The calendar and staffing trial](focus-app/evidence/20/horizon/README.md) found that the calendar ended before 49 deadlines. Adding five explicit synthetic work dates cleared those warnings without changing due dates. Three ordinary dense aircraft alone needed 1,544,340 mechanic minutes. The entire extended roster could supply at most 678,840. Keep this case for overload testing. A representative shift also needs a mix of completed, started and remaining work and a dated roster.

## What has been measured

Each row describes a separate synthetic workload. The timing clock and the amount of completed work differ between rows.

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

The engineering target is **900 seconds from the earlier of the first pull or data cut to an accepted plan visible to an authorized user**. It includes readback, independent checks, signing, publication and recovery. Unfinished work and unknown costs must stay visible. The [timing review](focus-app/docs/execution/END_TO_END_PERFORMANCE.md) and [profiling results](focus-app/evidence/16/profiling/README.md) explain where more testing is needed.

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
| What the owner asked for | [Dated instructions](focus-app/docs/execution/OWNER_REQUIREMENTS.md), [decisions](focus-app/docs/execution/DECISIONS.md), [specification review](focus-app/docs/execution/SPEC_CONFLICTS.md) |
| Schedule rules and priorities | [Constraints](docs/reference/06_SCHEDULING_CONSTRAINTS.md), [eligibility](docs/reference/07_CERTIFICATION_AND_ELIGIBILITY.md), [late-cost objective](docs/reference/05_ECONOMIC_OBJECTIVE.md), [rate fallback](focus-app/evidence/14/d36/REPORT.md) |
| Source data and storage | [GitLab and Python](focus-app/docs/execution/GITLAB_DATA_PIPELINE.md), [queries](focus-app/queries/), [application schema](focus-app/schema/), [SQL guide](focus-app/docs/sql/INDEX.md) |
| Implementation and evidence | [Engine](focus-app/focus/engine/), [tests](focus-app/tests/), [stage reports](focus-app/evidence/), [machine-readable status](focus-app/docs/execution/STATUS.json) |
| Shift performance | [Grading requirements](focus-app/docs/execution/PERFORMANCE_GRADING.md), [scoring policy](docs/reference/15_SCORING_POLICY_DECISION.md), [Gridiron](docs/reference/12_GRIDIRON.md) |
| Remaining work | [Delivery plan](focus-app/docs/execution/SCHEDULING_DELIVERY.md), [ordered stages](prompts/README.md), [acceptance cases](docs/reference/13_ACCEPTANCE_CATALOG.md) |

The application lives in **`focus-app/`**. Run application commands there and change its schema through its generators. The top-level [original specification](SPECIFICATION.md), reference documents, prompts, SQL, fixtures and tools preserve the starting requirements. Later owner decisions and reviewed corrections are recorded under `focus-app/docs/execution/`. Read [the development brief](AGENTS.md) and the latest progress entry before resuming work.

GitHub Actions and [GitLab CI](.gitlab-ci.yml) verify synthetic inputs. There is no scheduled production connection or deployment in this repository. Keep workplace data, employee records, private queries and credentials in approved company storage.
