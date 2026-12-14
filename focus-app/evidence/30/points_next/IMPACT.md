# When a delay appears to save money

**Withhold economic points for this experiment.** The FOCUS scheduler found a cheaper conditional forecast after we restricted the availability of two repairs. It could have used that sequence in the unrestricted case. A reviewer should send this example to the planning team. Giving mechanics credit for the apparent savings would encourage them to bypass the plan.

## Equal effort, different effects

[The study](impact.py) runs the FOCUS optimizer and independent validator on a reduced synthetic fleet. We selected three first-shift repairs from one production team's 2,798 standard person-minute goal. Each is worth 104 standard person-minutes and appears in both first-shift plans. The [receipt](impact.json) binds their executable goal, units and phases. Slack here means time between the end of the repair and the earliest scheduled hard finish-to-start successor after accounting for lag, including links through release milestones.

| Repair | Aircraft | Frozen tier | Free slack in executable plan |
| --- | ---: | --- | ---: |
| A · R-1202-00005 | 1202 | MUST | 0 min |
| B · R-1202-00002 | 1202 | FILL | 2,978 min |
| C · R-1203-00005 | 1203 | MUST | 0 min |

The base forecast had 40 late aircraft and $17,812,191.40 in modeled penalties. We set the selected jobs' earliest availability to the start of shift 2, re-admitted the source and rebuilt the full forecast for each of the seven combinations. Other aircraft means lines outside the set with a new availability restriction. A phase counts once when any segment's timing or crew membership changes. QA is a subset of these phases.

| Jobs held | Other aircraft rebooked | Changed phases there | QA phases there | Fleet finishes changed | Change in forecast cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 49 | 735 | 85 | 22 | −$497,676.03 |
| B | 6 | 17 | 2 | 0 | $0.00 |
| C | 49 | 728 | 80 | 22 | −$497,676.03 |
| A and B | 49 | 747 | 89 | 22 | −$497,676.03 |
| A and C | 48 | 817 | 91 | 27 | −$975,849.27 |
| B and C | 27 | 241 | 52 | 1 | $0.00 |
| A, B and C | 48 | 822 | 93 | 27 | −$975,849.27 |

Holding A and C changed the crew sets of 728 phases on other lines. The two affected aircraft retained their original projected delivery times. Across the rest of the fleet, 24 aircraft finished earlier and three later. Increases of $22,884.06 offset reductions of $998,733.33. Adding the two separate dollar effects would overstate the combined reduction by $19,502.80, calculated before rounding.

## What to use for scoring

These runs deliberately disable improvement moves and repairs. All plans passed the required feasibility checks. None proves the global minimum. Because a later availability floor only removes options, the minimum attainable fleet cost cannot fall under that restriction. The negative differences reveal search sensitivity. Even a positive difference from this same heuristic would need a stronger comparison before a team could be held responsible.

As a diagnostic, for each set of restrictions we take the cheapest result observed among that set and its supersets. Any stricter schedule also satisfies the weaker availability limits. Compare that price with the best price across the eight forecasts. The cheapest schedules here were AC and ABC, so this limited comparison shows zero excess cost in each case. It cannot establish that these jobs have zero economic impact. The comparison bounds each cost from above and gives no bound on the difference between the true optima. The raw differences remain visible. We do not issue any of these alternative schedules or grades.

## Configuration and checks

- The [CS722 fixture](backfill.py) uses 50 aircraft, 16 baseline and 10 potential repair jobs per aircraft, a 30-day release lead, 70-day horizon and dated eTRAC shortages. To stress contention we use one production team of ten per shift, a separate QA pool, and multiply source flow-budget minutes by ten while adjusting total labor. The duration estimator still uses its usual rules, including NC repair standards. These are artificial loads.
- Every case has the same cut, 728 open jobs, 2,320 phases and 3,286 graph edges. We fingerprint every source dataset's rows before varying only FIRST_AVAILABLE. Eligibility, calendars, rates, due instants and dependencies stay fixed. There is no earlier plan to defend. No prior-shift work or live attendance is inferred. Actual disruption, recovery and whether the team could have changed its choices remain unmeasured.
- All nine plans passed independent FINAL validation with no violations or required skips. The executable plan has 35 unpriced finishes. Only the eight forecasts, each with all 50 lines priced conditionally, enter the dollar comparison. Each line uses its daily rate times minutes past the CS744 grace deadline divided by 1,440. The receipt stores exact fractions of cents. The [tests](test_impact.py) reconstruct all totals independently from the base finish, due, daily rate and signed finish changes.
- Two runs reproduced all nine decision digests and proof hashes. The recorded study took 65.84 seconds wall time and 63.71 seconds CPU with 255 MiB peak RSS on a 4-vCPU, 16-GiB runner. Its [receipt](impact.json) includes version, package, policy, machine and timing details. These offline solves use a fixed internal accounting clock. The measurement includes recapturing fixtures, solving, comparison and validation. It excludes SQL Server publication and display. It provides no full-density deadline evidence.

Run in the project environment from the application root. Temporary fixtures, snapshots and goal records are isolated from operational stores.

```sh
python -m evidence.30.points_next.impact > /tmp/impact.json
python -m pytest -q evidence/30/points_next/test_impact.py
```
