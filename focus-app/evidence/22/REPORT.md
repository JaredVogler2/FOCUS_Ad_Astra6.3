# Stage 22 · What work counted, and why?

**Synthetic development checkpoint · 13 December 2026.** One pre-shift plan is the baseline. The evaluator runs separately as new evidence arrives. No grading formula can change the scheduler, crew qualifications, release conditions or delivery cost. Official grading requires a separate owner decision (OD-16). Individual grades are disabled.

[Shift results](../../docs/execution/dashboard/README.md) opens a dated, aggregate-only archive for the building director and planning roles. Select a team to see the original obligation, additions, excusals, credited work and missed work. The interactive role preview is a local HTML demonstration. Anyone with the file can inspect the embedded examples. Access control tests below exercise the Python service boundary separately.

![Six-aircraft shift results with evidence missing for one team](../../docs/execution/dashboard/results.png)

## Two distinct published plans

The [six-aircraft example](receipt.json) began at 10:00 UTC on October 26. The [observation replay](../21/REPORT.md) collected at 13:00, 20:00 and 20:05. Only the first two pulls preceded scoring. Figures below are standard person-minutes. Expected work equals the frozen goal plus approved additions less eligible relief. Excused work remains unfinished.

| Team | Frozen | Added | Excused | Expected | Verified on plan | Missed after relief | Reviews pending | Demo score |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| PROD-A | 550 | 180 | 240 | 490 | 240 | 250 | 1 | 49.0 |
| PROD-B | 408 | 0 | 0 | 408 | 2 | 406 | 2 | Withheld |
| QA | 110 | 0 | 0 | 110 | 0 | 110 | 3 | 0.0 |
| Total | 1,068 | 180 | 240 | 1,008 | 242 | 766 | 6 | Withheld |

An out-of-sequence event on line 1303 has no confirmed classification. PROD-B and the combined result have no score. The separately labeled partial result is 40.0 for PROD-A and QA alone. Of 766 missed minutes, 458 lack a recorded explanation. That flag and the six pending reviews do not excuse a minute. The [team drilldown](../../docs/execution/dashboard/results-team.png) shows how a known completion and an unknown sequence charge coexist.

The [50-aircraft replay](fleet.json) used the earlier [800-job plan](../20/fleet/README.md), with on-time synthetic progress following the assignments. One team held all 14 first-shift units on 12 aircraft. No evaluation was written during the open window at 13:10. At 20:00 the evaluator took 2.960 s to record 1,248 of 1,248 standard minutes credited. At 20:05 replay took 2.519 s and wrote no revision. All 14 stored priority tiers matched their frozen units. The goal digest and published head stayed unchanged. The 100.0 demonstration score applies to that one team-shift. It measures neither delivery performance nor the 38 aircraft with no first-shift units. The timings exclude the earlier pulls, schedule, publication and display.

## How corrections and scope work

* [Collection and evaluation](../../focus/pipeline_evaluate.py) verify the exact receipt for the request. A later head cannot replace it. Open windows earn no grade. An interrupted import cannot supply completion credit ahead of its receipt. Independently committed evaluator decisions can still change approved relief.
* [Evaluation](../../focus/performance/evaluation.py) joins work to the selected shift's plan and source. Labor is clipped to the wall shift and overlapping intervals for a person count once. The overtime credit rule still applies to delivery of a unit. A roster assumption cannot certify hours worked. The first stored organization survives later revisions.
* The [late correction test](../../tests/integration/test_shift_evaluation.py) voided A1 after the first evaluation. PROD-A's credit fell from 240 to zero. Revision 2 references revision 1 and the same frozen goal. All other team heads remained unchanged. [Additional tests](../../tests/unit/test_evaluation_attribution.py) remove stale off-plan credits, including work on a day without a plan.
* [The report service](../../focus/web/performance_api.py) accepts a trusted caller scope. It checks all group members before querying performance. A one-team caller could read five PROD-A units and was denied the building request. The demo uses the business unit as a stand-in for a building. Physical positions and building boundaries require historical attribution. The production web routes and authorized display are later stages.
* The [ledger](../../focus/performance/history.py) restores job records and shift rows from immutable evidence. Repeating the rebuild reviewed three rows, inserted zero jobs and updated zero rows. A stored report freezes a specific set of revisions. The [retention policy](../../focus/performance/details.py) keeps current summaries and job records after detail expiry.

## SQL parity and durability

The [fresh SQL comparison](sql.json) used a **09:40 UTC planning cut**, 20 minutes before the shift. The file plan at the same cut agreed on every team’s exact components, score, status, reasons and all 20 job outcomes after removing run-specific IDs. The 09:40 plan already contained B2. PROD-A had 910 frozen minutes, 240 relieved and 240 earned, giving 35.8. The distinct 10:00 demo above legitimately has a different baseline. Both kept PROD-B unknown. No second run wrote a duplicate evaluation.

The first rehearsal ran the scheduling SQL suite before a change to the purge procedure. Source discovery correctly detected that the installed procedure no longer matched the file. A new disposable instance passed the complete SQL smoke checks, migrations 1–9, source discovery, six-aircraft census and [19 focused integration checks](sql.json). It confirmed the current and original job-record retention conditions and rejected direct evidence deletion. The earlier SQL suite results do not certify the changed procedure. See [the focused runner](sql.sh) for the final comparison.

## Checks and expected results

The [stage corrections](../../docs/execution/spec_conflicts/corrections/prompts_22_SCORING_AND_ROLLUPS_md.md) assign A97 to the stage 30 simulator. A136 remains a read-only lab comparison. Neither approval of a proposal nor production deployment is implied.

| Case | Expected | Observed in synthetic tests |
| --- | --- | --- |
| A57 | Half of 200 on plan, with and without 100 eligible extra minutes, then no output | 50.0 without extra, 90.0 with extra, 0.0 with no output. All 25 vectors matched. |
| A58 | Retain the original 200 with 100 relieved, distinguish empty, all-excused and missing evidence | 100.0 with 100 earned. Empty and all-excused were neutral. Missing coverage withheld the score. |
| A59 | Pool 200/400 and 100/100 using exact effort | 300/500 gave 60.0 across group levels. |
| A60 | Charge a discretionary sequence violation on 200 minutes once | Credit stayed 200, charge 20, score 90.0. Discretionary off-plan work earned no extra credit or second charge. |
| A84 | Match the owner's ten-job scenarios and 1,000-minute example | 96.0, 100.0 with relief, 80.0 without extra work. The second example scored 87.1 B. |
| A85 | Use production days, exact pooled periods, explicit missing members and incompatible policies | All 24 group and period combinations tested. The incomplete ISO week withheld its total and showed 60.0 for the two scored members. Mixed policies produced MIXED_POLICY. |
| A86 | Expire old detail only after permanent jobs exist | At 91 days eligible detail showed DETAILS_EXPIRED. Components and job records survived. Missing current or original jobs protected the detail. |
| A123 | Abort a transaction with irreconcilable job totals | SQL error 51812 left no evaluation, head, shift, evidence or job residue. |
| A126 | Refuse incomplete projections and direct purge, prevent stale writers and replay duplicates | SQL errors 51809, 51821 and 51801. An identical evaluation returned the current version. |
| A128 | Copy frozen tier to job outcomes unchanged | 14 of 14 matched on the fleet shift. A null tier retained TIER_UNKNOWN. No tier reader in canonical scoring. |
| A129 | Sum within-shift overlaps only | 120 possible substitution minutes, 30% of eligible extra and 6% of expected, SWAP_WATCH. |
| A130 | Explain shortfall, approved loss, early work and consecutive exceptions | Adherence 33/38, shortfall 5/38, excused 6/25, early 1/25. Two adjacent shifts above 10% raised the alarm. A gap interrupted it. |
| A131 | Guard the single formula and incentive properties | SP-P1 through SP-P11 passed, including exact fractions, rounding and planned versus substituted effort. |
| A136 | Verify the proposed MUST adjustment outside the application | Lab values 95, 82.5, 87.5, 75, 67.5, 485/6, 57.5, 100 and 100. Flat settings matched the canonical result. |

## Historical read cost

[The benchmark](range/README.md) feeds deterministic projected rows into the actual read service. On 38,400 team-shifts over 400 days, streaming reduced process peak RSS from 474,640 to 36,600 KiB. Computation took 5.104 s and the synthetic producer took another 31.547 s. The response digest matched the earlier implementation. The 8,832-row quarter took 1.509 s of computation. Four annual queries processed 140,256 shifts. A separate 375,000-job read returned 50 groups and exact total counts. These tests exclude SQL latency, driver buffers, browser rendering and concurrency. They cannot establish a service-level response time. The file fixture still loads its scope journal, and the evaluator still reconstructs historical evidence.

## Reproduce

Use the [setup instructions](../../README.md) and Python 3.12 in `focus-app`. The test environment includes Hypothesis. The first command runs the full synthetic plan, three observation pulls, closed-shift evaluation, rebuild, report freeze, scoped reads and retention preview. The fleet command creates its own plan by default. The archived fleet run used a temporary copy of the pristine stage 20 fixture via `--copy-plan`.

```sh
python -m evidence.22.replay --out /tmp/focus-evaluations.json
python -m evidence.22.fleet --out /tmp/focus-fleet-evaluation.json
python -m evidence.22.range.trial --check
python docs/execution/dashboard/performance_data.py --check
python -m pytest -q tests/unit/test_score*.py tests/unit/test_scoring*.py tests/unit/test_diagnostics.py tests/unit/test_evaluation*.py tests/unit/test_goal_of_record_per_shift.py tests/integration/test_performance_rollup.py tests/integration/test_lifecycle_excusals.py tests/integration/test_shift_evaluation.py tests/integration/test_scoring_tools.py tests/integration/test_pipeline_evaluate.py
bash evidence/22/sql.sh
```

The SQL harness requires Docker and creates its own disposable loopback SQL Server 2022. It never connects to a workplace system. Review the [calibration tool](../../tools/calibrate_scores.py) and [alternative scoring tool](../../tools/right_work_score.py) separately. Their outputs are read-only and never feed an application grade. The 900-second, 375,000-job schedule through an authorized display remains unproven.
