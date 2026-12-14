# Running a shift with FOCUS

**Current implementation · December 14, 2026**

The [v2 demonstration](PERFORMANCE_GRADING.md) gives 60% to throughput and 40% to adherence. It grants relief automatically from verified evidence. Mechanics can flag problems on My Day. The [support inbox](../../focus/web/support_inbox.py) routes issues to authorized teams including ME and fulfillment, with IE timing comparisons. The [performance dashboard](../../evidence/30/dashboard_speed/README.md) presents the grade before the job list loads. The earlier design below records the original manual process and proposed screens.

**Earlier design brief · December 13, 2026**

The [connected synthetic workspace](../../evidence/27/REPORT.md) has 24 operational views. The shift dashboard includes frozen goals, score components and independent claim decisions. The IE, Supply Chain and QA screens use scoped data, with team, superintendent and business unit rollups for performance. Position and building attribution, manager hierarchy assignments, liaison and LSCC incident ownership, and longer history checks remain open.

The updated [Performance Over Time view](../../evidence/30/grade_view/README.md) puts one pooled demonstration grade above the details. Managers can expand the calculation, excused-minute causes and ownership. [SQL checks](../../evidence/30/grade_sql/README.md) covered 30 teams and three shifts per day for a quarter. The lead could see only the authorized team. Physical building and position membership still need a verified history.

The [optional team league](../../evidence/28/REPORT.md) adds eight views. Only the synthetic player and that team's lead can see a private card. Corrections link back to earlier weeks and evidence receipts. A missing input can withhold the game entirely. No game awards feed staffing, production priorities or official evaluation.

With the [digital twin](../../evidence/29/REPORT.md), a manager can pin a revision, filter by line, team and shift, and compare the impact of staffing or calendar changes in an isolated scenario. The team lead can inspect the evidence for an action's rank. Explanations expire with the dispatch evidence. Prices require separate access.

The [owner's dashboard request](OWNER_REQUIREMENTS.md) calls for one place to answer three questions. **What can I do now? What is holding up the line? How did the work compare with the plan crews received?** Open the relevant answer first for each role. Keep the same job, aircraft, shift and evidence links across views.

This is a forward design. It extends the [workspace specification](../../../docs/reference/11_UI_AND_API.md), [operational views](../../../prompts/27_OPERATIONAL_DASHBOARDS.md) and [reviewed corrections](SPEC_CONFLICTS.md). [Build status](STATUS.json) records what has actually passed. The examples below use invented data.

The [interactive preview and test guide](dashboard/README.md) demonstrate role defaults, drill-down, same-line reporting, joint blockers and QA readiness. The [range experiment](dashboard/ranges/README.md) tests indexed retrieval with missing and revised data across four years. Both are isolated synthetic examples. Neither grants operational access.

## Checking a station load

The [aircraft detail view](../../focus/web/static/js/views/project.js) groups the released orders a viewer may see by exact station identifier. It shows each scheduled load alongside the accepted plan cutoff. Load reached means the clock has passed that scheduled threshold. Awaiting load marks a future threshold. Missing or unresolved station facts stay unknown. The counts include completed orders that remain in scope. They do not measure remaining work or prove that the crew can start. For authorization, use the executable assignment and current restrictions. [Browser tests](../../tests/ui/test_management_views.py) cover the display.

## A supervisor's first screen

Use a short heading, persistent scope and date controls, one line of results, then the work requiring attention. Selecting a row opens its evidence beside the list on desktop or on a separate page on mobile. Back restores filters, focus and scroll position.

```text
Shift performance                             Demonstration · Closed
[Building A › Position 2 › Team A ▾]    [Oct 26 ▾] [Shift 1 ▾] [Compare]

Planned     Added     Verified on plan    Unfinished    Relief    Score
600 min     60 min    540 of 660 min      120 min       0 min     81.8

Why work is unfinished                       [All owners ▾] [Open only]
Line   Job    Cause                     Owner           Review      Min
1301   B42    Waiting on A17            IE              Pending      75
1301   C08    Kit K4 incomplete         LSCC + Supply   Pending      45

[Show calculation]  [Compare shifts]  [View plan of record]  [History]
```

The example uses standard person-minutes, no off-plan credit and no sequence charge. If a reviewer later approves the 45 minutes for the kit, expected effort becomes 615 and the demonstration score becomes 87.8. The physical backlog remains 120 minutes until verified completion. Keep **unfinished**, **excused** and **still expected** distinct. Show the original result in History.

Put source time, plan purpose, finalize time, plan of record, evaluation revision, coverage and policy beside the result. Label each time in the site's time zone. On a live shift show pending work and observation coverage. Withhold a closed-shift grade until the credit window closes and the required receipts cover it. Preserve separate states for loading, ready, certified empty, unknown, blocked, stale and error.

## Start with the user's decision

| Role | First view and decision | Evidence and next step |
| --- | --- | --- |
| Production mechanic | **My Day** · Which assigned job is ready? | Own ordered work, line, location, crew, travel, break, inspection and overtime windows. Open a job to see why it is waiting, report a blocker or report completion for verification. |
| Team lead | **Team Lead** · Which crew can start next? | Use the stored dispatch rank, check time, full crew and reasons. Request a current recheck, review reports, submit supported claims and hand off remaining work. |
| First-line manager | **Shift performance** · Where does my team need help? | Default to the assigned team. Compare original obligations, additions, current progress, unfilled work and aged support requests. Open the missed unit and its evidence. |
| Senior manager | **Teams** · Which teams share a bottleneck? | Show all authorized teams, pooled components, team spread, coverage, repeated causes and cross-team handoffs. Group incidents by common blocker. |
| Superintendent | **Position flow** · Which handoff is at risk? | For each position show jobs due out, completed, awaiting quality, held and carried over. Expand by team and aircraft to see the blocking chain and owner. |
| Building director | **Building** · Where will intervention protect delivery? | Show building results, trend, position exceptions, known and unknown finishes, threatened commitments and authorized cost exposure. Drill down without changing the selected dates. |
| Supply chain | **Shortages** · What should be expedited? | Group by item, kit and shortage record. Compare need time, expected date, confirmed receipt, root job, affected aircraft, distinct blocked descendants, next gate and modeled impact. Link the recovery owner. |
| LSCC | **Tool and kit requests** · What must reach which station? | Tool or kit ID, location, quantity, needed-by time, affected jobs, availability, delivery status and confirmation. Share the same parts incident with Supply Chain. |
| Liaison engineering | **Rework tags** · Which disposition releases critical work? | Tag, defect evidence, aircraft, affected operations, age, latest needed release, remaining engineering steps and blocked work. Link to the authoritative disposition and track release confirmation. |
| Quality assurance | **Inspection call board** · Which calls are ready and where is the next demand? | Separate ready calls from projected arrivals, active inspections, holds and completed releases. Show location, inspection type, readiness evidence, qualified capacity, downstream work and elapsed wait. |
| Industrial engineering | **Process review** · Is the dependency or standard wrong? | Group recurring reports by line, job, predecessor, station and revision. Compare observed and modeled relationships, approved relief and frequency. Propose a correction for future planning. |
| Independent reviewer | **Claim review** · Which missed units qualify for relief? | Show claim, evidence, cutoff, cause, affected units and duplicate coverage. Record a separate reasoned decision. Block self-review. |
| Staffing and training | **Capacity** · Which qualification limits coverage? | Show demand, effective rosters, known absences, expiring qualifications, activation cap and shared inspector demand. Keep any additional virtual person in an isolated scenario. |
| Planning and data owners | **Objective and readiness** · Can crews rely on this cut? | Show publication time, verification, unsupported facts, unplaced work and stale sources. Link to the receipt and responsible data owner. |

A job title selects a starting view. Server grants and effective scope authorize every read and action. The current broad `manager` grant opens the fleet. Introduce narrower team, group, position and building assignments before using those personas. LSCC and liaison engineering need explicit permissions. Keep cost details behind economics authorization. Give Supply Chain authorized cost visibility through a separate limited grant if adopted. Exclude hidden amounts and derived rate fields from responses, downloads and caches. Never grant fleet-wide scheduling power just to show cost.

## Follow a blocker to resolution

**Report → Route → Acknowledge → Act → Verify → Close or reopen**

1. Start from the mechanic's assigned phase. Bind the report to its line, job, phase or segment, team, position, shift, plan, observed time and reporter. Record what happened and when it became known. Preserve changes after the cut even if the condition clears before shift end.
2. For **Predecessor unfinished**, require the specific predecessor job on the same aircraft. Offer authorized alternatives from the dependency network. If a dependency is missing from the model, require its same-line task reference and flag it for IE verification. A different line's identical task cannot satisfy the requirement. Avoid exposing another team's personnel.
3. Create one incident with a separate acknowledgment and owner for each required queue. A retry returns the same incident. Show its history to the reporter and lead. Track owner, age, next update, evidence, resolution and reopening. Acknowledge once per destination. Count each affected unit once across destinations.
4. A verified adverse change blocks the affected action. Refresh current facts and require a fresh dispatch check before work can proceed. Preserve the frozen baseline. Track repair for the next pre-shift cycle. Reports and dashboard refreshes do not run the production scheduler.

| Report | Destination | Closure evidence |
| --- | --- | --- |
| Predecessor unfinished or link disputed | IE and affected lead, with the originating team's lead when verified | Correct same-line release or reviewed link correction, followed by a fresh readiness check |
| Missing tool | LSCC | Required tool and availability confirmed for that job |
| Missing part, kit shortage or late delivery | LSCC **and** Supply Chain | Confirmed issue or receipt and cleared shortage for the affected work |
| Defect requiring disposition | Liaison engineering, with QA where required | Authorized disposition, resulting rework status and required releases |
| Inspection requested or blocked | QA | Verified readiness, required buyoffs and hold status |
| Standard, duration or crew mismatch | IE and lead | Reviewed evidence and disposition of the proposed correction |

The mechanic report now stores the blocker and routing destinations. Separate queue acknowledgment, ownership and closure still need implementation. Preserve the [eight grading causes](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md) separately. A missing tool can trigger assistance even when no grading category is established. A lead or authorized manager can submit a supported claim. A separate reviewer decides relief for eligible missed units. Keep the original cause, pending review, decision and any superseding decision visible. An acknowledgment, a claim or a resolved ticket alone grants no credit or relief.

## Explain why an item is urgent

For specialist queues, separate **actionable now**, **awaiting a prerequisite** and **missing evidence**. Surface safety and release holds explicitly. Within a queue, show the threatened handoff, time to need, shared-resource conflict, distinct downstream jobs, protected commitments, available cost evidence and age. Use stable identifiers to break ties. Supply the ordering and its reasons from the worker. The lead still uses the authorized dispatch order.

- **Parts and engineering.** If kit K4 and tag T9 both block job C08, show both causes and count C08 once. Clearing K4 alone may release zero jobs. Show the remaining hold. Trace indirect dependencies through release and inspection nodes.
- **Quality.** A projected 10:15 inspection stays in *Expected* if production finishes late. Show the updated estimate separately. Move it to *Ready* only on verified prerequisite completion and applicable checks. A reported finish, expired certificate or open hold cannot release the job.
- **Cost.** The accepted forecast's [one-day aircraft exposure](../../../docs/reference/05_ECONOMIC_OBJECTIVE.md) is context. To attribute a fleet change to a specific intervention, compare two validated, isolated scenarios on the same cut with shared resources and commitments preserved. Report delay minutes, displaced work, unknown lines and changes in coverage. Withhold a fleet savings figure for incomparable results. Never add overlapping part or tag exposures. For an already late aircraft at $72,000 per day, a 40-minute improvement reduces modeled cost by $2,000 if all other finishes stay fixed. Use the approved CS744 grace rule and identify exact versus same-model estimated rates.

## Performance over any retained date range

- Offer shift, production day, ISO week, rolling 30 days, month, quarter, year and inclusive custom dates. Attribute overnight shifts to their local start day. Compare with the previous matched period or a selected range. Show coverage, shift counts, team changes and differences in period length.
- Anchor each shift to the last covering executable plan finalized by shift start. Flag a first covering stand-in and distinguish no plan. Keep verified additions, off-plan work, reported completion, actual labor, standard effort, pre-existing blockers and work missed on shift separate. Show every recorded cause, including missing reasons. Preserve prior revisions.
- Use one [canonical evaluation](../../../prompts/22_SCORING_AND_ROLLUPS.md). Pool exact original, amended, excused, expected, completed, off-plan, credited extra and sequence-charge components before calculating once. Show attainment and adherence beside the result. Withhold the official result when coverage or components are incomplete. Label any permitted partial. Keep incompatible policies separate and suppress misleading comparisons.
- Preserve organizational ownership at shift start. Add effective-dated mappings for team to management and building, plus job or phase to physical position. A team may work across positions. Count each unit once in its attributed position, including off-plan units and charges. Require the exact components to reconcile to team and building totals before showing a position score. Keep unmapped work visible as unassigned. Use independently supported position flow counts while attribution is incomplete.
- Existing levels cover team, superintendent and business unit. Verify a business unit actually corresponds to a building. Enforce complete scope for every team in a group. Keep one revision-consistent aggregate over the requested period. The current custom request limit is 400 days. For longer periods, add an authorized worker that combines exact components across bounded, nonoverlapping windows under one revision, preserving missing members and policy boundaries. Show progress, allow cancellation and restart on revision drift. Do not truncate the selection.
- Read compact team-shift rows first. Open current job outcomes on demand. Where the evidence retention window has elapsed, label details expired while retaining the compact history. The present detailed evidence policy is 90 days with a current job record required before purge.

## Keep the screen fast and usable

Use indexed summaries for the first view. Compute blocked descendants, overlapping causes, prioritization and twin cells in workers. Enforce scope inside each query before returning any row. Use the verified publication projections with clean readback and matching manifest. No web request decodes a plan, raw dataset or snapshot. Use signed, revision-bound keyset cursors on paged lists. Keep the existing top-job query bounded. Fetch expanded detail only on request. Bound cache bytes as well as entries, partition by subject, scope, grants, filters and revision, and discard stale responses when filters change.

Use one API for Classic and iOS. Support keyboard and touch, a visible focus ring, screen-reader announcements, text alternatives for every chart, 200% zoom and reduced motion. Pair labels with colors and meet WCAG 2.2 AA. Show no unexplained zeroes. An unavailable feed differs from a certified empty queue.

**Proposed synthetic targets for measurement.** Aim for p95 under 2 seconds to useful results for a warm scope or date change, under 5 seconds for cold entry, and under 2 seconds to acknowledge a longer analysis request. Record time to completed results separately. Test the documented web host allocation with 20 simultaneous users. Target peak web process memory below 75% of allocated RAM and less than 5% retained growth after warm-up across 1,000 mixed requests. Record peak and settled browser memory, database reads, response bytes, query plans and cache evictions. These are engineering hypotheses. The [900-second pre-shift goal](GOALS.md) still includes the first usable authorized display.

## Verification plan

The identifiers below are proposed dashboard tests. Run them against the [ordered build gates](../../../prompts/README.md) and [acceptance catalog](../../../docs/reference/13_ACCEPTANCE_CATALOG.md).

| Test | Stage and existing checks | Proof to collect |
| --- | --- | --- |
| RD1 · Safe shift handoff | 19–20 · A51–53, A81 | Interrupt acceptance, recover once and verify the visible plan. Reopen a shortage and revoke a qualification. Verify blocked actions and unchanged goals. |
| RD2 · Correct owner | 21, 26–27 · A54–55, A68 | Try a missing predecessor, a wrong-line reference and a valid one. Verify IE routing. Replay a kit report and see exactly one incident in both queues. Deny self-review. |
| RD3 · Pooled performance | 21–22, 26–27 · A59, A82–86 | Verify 200/400 and 100/100 pool to 60%. Reconcile split-position work, overnight shifts, transfers, corrections, pending relief, absent feeds and expired detail. |
| RD4 · Priorities and releases | 19, 21, 27, 29 · A53, A166 | Rehearse overlapping shortages, engineering tags and late quality calls. Compare readiness and scenario deltas. Hide restricted economics. |
| RD5 · Scope and usability | 26–27 · A63, A68–69, A87, A95, A161–162 | Exercise each persona, role change and stale cursor. Deny cross-scope reads before fetch. Test both layouts at 375, 390, 820 and 1,280 pixels. |
| RD6 · Long history and load | 22, 26–27, 30 | Use 50 aircraft with up to 375,000 inventory jobs and distinct historical team-shift revisions. Compare single-day, quarter, 400-day, 401-day and multi-year results with a full reference calculation. Test cold, repeated, concurrent and interrupted reads. |
| RD7 · Twin and Gridiron | 23–25, 28–29 · A65, A91–95, A167 | Show observed, planned and conditional forecast layers with timestamps. Require reconciliation. Keep team recognition optional and individual cards policy-gated. Changing game state must leave schedule, qualifications and grades unchanged. |

Live use needs authoritative mappings, event and release feeds, scoped access and reviewer assignments. Synthetic measurements must be labeled separately. The [intraday evidence design](PERFORMANCE_GRADING.md) describes the remaining collection and reconciliation work.
