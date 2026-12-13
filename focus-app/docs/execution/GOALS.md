# Planning goals and assumptions

This is the working brief for the December 13, 2026 checkpoint. It summarizes the [owner's instructions](OWNER_REQUIREMENTS.md), [implementation decisions](DECISIONS.md), [constraint catalog](../../../docs/reference/06_SCHEDULING_CONSTRAINTS.md) and [reviewed corrections](SPEC_CONFLICTS.md). See [progress](PROGRESS.md) and [status by stage](STATUS.json) for implemented scope.

## What qualifies as success

Run one coordinated planning cycle starting 20 minutes before each shift. Make the accepted executable plan available to the appropriate people by shift start. Measure at most **900 seconds** from the earlier of the initial data pull or cut to the first authorized, usable display. Count waiting, data transfer, calculation, scheduling, validation, staging, readback, signing, acceptance, recovery and display. Preserve a trace of every phase.

For the 50-aircraft test, include the dynamic set of aircraft with open work. Account for every relevant job through delivery, including jobs that cannot start. Publish only after independent reconstruction of checks G00–G32 with zero violations and zero required checks skipped. Record blockers and unknown completion dates so a partial result cannot look like a complete low-cost plan. [Acceptance cases](../../../docs/reference/13_ACCEPTANCE_CATALOG.md) define further gates.

## Scheduling assumptions

| Topic | Working rule and test implications |
| --- | --- |
| Aircraft and positions | Expect 4,000–4,500 baseline and 2,500–3,000 rework jobs per aircraft. The upper case is 375,000 jobs over 50 aircraft. Four positions use four working dates each. Position 0 uses 700 as a station hint. The remaining station codes in the test are synthetic. Open work varies by cut. |
| Dependencies | Reuse baseline definitions by applicable minor model. Resolve jobs and predecessors on the same aircraft line. For `FINISH <= START`, the successor starts at or after the local predecessor release (including required inspections) plus the signed offset. With zero offset, equality is valid. See [the model 9 boundary test](../../evidence/30/pnet_reuse/README.md#finish-to-start-at-the-exact-minute). Another aircraft cannot satisfy it. Preserve every typed source relationship. The test generator gives interior baseline jobs two to five predecessors and successors, with natural entry and exit jobs. This range is not a production limit. |
| Workforce | Use effective roster assignments before attendance marks are available. Exclude known absences. The assumed utilization cap is floor(0.85 × eligible team roster) distinct activated people per shift. Apply it once. Reconcile actual attendance separately. Check qualifications over the whole interval, crew size, calendar, breaks, overtime authorization, travel and simultaneous duties. |
| Global resources | Aircraft share eligible mechanics, inspectors, support and constrained resources. Reserve every assigned person on a single timeline. Verify tools against a real feed before claiming coverage of tool contention. |
| Work readiness | Respect release dates, holds, station restrictions, parts, in-progress work, rework links, quality inspections, signoffs and predecessors. Preserve the reason if a job cannot be placed. Separate an executable decision from a forecast assumption. |
| Late delivery | Allow two full local calendar days after the planned CS744 unload date using the site calendar. Charge the aircraft's daily rate × late minutes ÷ 1,440. Use exact arithmetic for comparisons. Known dates and unresolved dates stay separate. |
| Rate coverage | Honor overrides, contracts and exact customer-model matches first. For an absent pair use the mean of distinct operators for that same minor model, 8, 9 or 10. Label the estimate and keep its source and sample count. The current [pricing trial](../../evidence/14/d36/REPORT.md) covers 36 pairs. A missing entire model sample needs source resolution. |
| Stability | Keep safe prior commitments for days 0–2. Try the same time and crew, then an alternate qualified crew at that time. Record moves, deferrals and safety changes. Track delivery commitments separately using distinct accepted forecasts. Feasibility and protected commitments precede exact economic cost. |
| Technology | The current scheduler is Python. A native Rust component remains an option after profiling and decision-parity checks. For company pipelines prefer [GitLab, Python, JSON, pymssql and teradatasql](GITLAB_DATA_PIPELINE.md). The preferred path has no ODBC dependency. Production source access, infrastructure and credentials stay with the company. |

## Performance over time

Freeze the plan crews received before the shift. Collect changes throughout the day without launching another scheduling run. Retain completions, actual labor, added work, holds, shortages, changes in eligibility, reopenings and reviewed excusals with their timestamps and sources. Preserve the original baseline when late data arrives. Compare planned work, completed work, work added after the cut and reasons for misses across a shift, day, week, quarter or custom range. The [performance requirements](PERFORMANCE_GRADING.md) and [scoring policy](../../../docs/reference/15_SCORING_POLICY_DECISION.md) govern the later scoring and Gridiron views.

## Role dashboards and support queues

[Dashboard requirements and examples](ROLE_DASHBOARDS.md) trace the December 13 request to role-specific views, long-range comparisons, shared incident routing, bounded memory tests and access controls. Compare team, position and building performance using the original shift ownership. Keep projected QA calls separate from ready work. A reported predecessor must identify the actual job on the same aircraft. Route tools to LSCC and parts or kits to both LSCC and Supply Chain. Review relief separately. Keep scenario results and Gridiron separate from dispatch authority.

The [performance service](../../evidence/22/REPORT.md) supports team, superintendent and business-unit totals. Its [streaming trial](../../evidence/22/range/README.md) covered a 400-day request over 38,400 team-shifts. The [dashboard experiments](dashboard/README.md) now cover the interactive workflows and [historical queries](dashboard/ranges/README.md) separately. Neither changes operational data. Keep the work on authentication, reviewed claims, verification and scoring in the ordered build.

[The full-density storage trial](../../evidence/20/scale/README.md) packed **375,000 jobs on 50 aircraft** in 322.89 MiB. Reconstructing each line verified every original byte. Of these jobs, 755 were blocked and stayed visible. All aircraft had a daily rate, including 16 clearly marked minor-model estimates. The two workers took 951.76 seconds including a 62.17-second stagger. They processed separate synthetic captures before any global solve. The 900-second target remains open.

[The calendar and staffing trial](../../evidence/20/horizon/README.md) found that the calendar ended before 49 deadlines. Adding five explicit synthetic work dates cleared those warnings without changing due dates. Three ordinary dense aircraft alone needed 1,544,340 mechanic minutes. The entire extended roster could supply at most 678,840. Keep this case for overload testing. A representative shift also needs a mix of completed, started and remaining work and a dated roster.

[Restricted SQL and browser rehearsal](../../evidence/26/fleet/README.md) reached an authorized management display in 243.041 and 203.609 seconds on 50 aircraft with 5,000 jobs. The second run recovered after the signer was interrupted. Both schedules, projected crews, independent checks, economic bases, user access and screen contents reconciled. The clock started before receipt queries. These timings exclude creation of the source database and synthetic data.

The [24-view dashboard check](../../evidence/27/REPORT.md) passed 220 browser visits with the closed six-aircraft fixture, including separate personal and team scopes. It covers job drill-down, reviewed disruptions and role workflows. It leaves the full-density timing and memory targets open.

The separate [league interface](../../evidence/28/REPORT.md) reads frozen results through 11 authenticated operations. It preserves both revisions of a corrected week and shows why games were withheld. Its 64 browser cases were run on a separate synthetic season.

The [closed-shift twin](../../evidence/29/REPORT.md) reconciles across 18 checks. Six-aircraft scenario trials compare delivery changes and incremental cost where both outcomes are known. Job explanations draw only from authorized evidence and preserve the server's rank.

The [full-density admission diagnostic](../../evidence/30/snapshot50/README.md) fits 375,000 jobs into 374.87 MiB with lossless recovery of all 47 blocks. The [scale report](../../evidence/30/REPORT.md) distinguishes this storage result from the earlier 5,000-job pre-shift demonstration.

## Work still needed

1. Extend the [repair trials](../../evidence/17/REPORT.md) to larger sets of open work. Address the handoff when production is finished and inspection remains open. Keep unsafe commitments visible and never invent progress or qualifications.
2. Extend the [durable pre-shift pipeline](../../evidence/20/REPORT.md) beyond the isolated synthetic SQL replica. Repeat the cut-to-display measurement at full density with aligned producer and database clocks, and include upstream processing if it starts before the cut. Keep executable and forecast decisions separate. Preserve the [inspection handoff requirements](../../evidence/18/HANDOFF.md) and recheck current facts before dispatch.
3. Scale input storage and replay beyond the current 512 MiB raw snapshot bound. Test a representative roster, horizon and mix of open versus completed work. Keep an overloaded trial to check deferrals. In the [synthetic stress calculation](../../evidence/16/profiling/README.md), repair demand alone exceeded the test team's available minutes by 116.7 times. That ratio applies only to the synthetic test roster.
4. Verify the **same** 50-aircraft workload end to end on approved infrastructure. Record peak memory, elapsed time by step, coverage, completion, exceptions and recovery. Repeat under disruptions. The [two-shift publications](../../evidence/19/fleet/README.md) and [repeat SQL runs](../../evidence/20/fleet/README.md) covered 800 jobs each. Keep the clocks for the 20-minute operational window, 15-minute end-to-end target and display availability distinct.
5. Extend the [eight-feed observation trials](../../evidence/21/REPORT.md) to realistic history sizes. Verify producer completeness, performance grading, role-specific displays and operational readiness against the remaining [ordered stages](../../../prompts/README.md).
