# FOCUS decisions for the owner

**Should we release the build now or correct the specification first?** The [pause under A-07](DECISIONS.md) stays in force until you explicitly release the build. No specification edits are authorized.

- **Release now** means start stage 01 with the [recommended readings](SPEC_CONFLICTS.md) and the defaults below. If a [required check cannot pass as written](spec_conflicts/CANNOT_PASS.md), that stage stops and reports it.
- **Correct first** keeps stage 01 paused. Please say which [corrections](spec_conflicts/CORRECTIONS.md) you authorize in your own words. The build still needs a separate release afterward.

You can reply with the release choice and just the IDs you want to change. Unanswered items keep their defaults. Your [dated decisions](OWNER_REQUIREMENTS.md) stand until you explicitly change them. A default records what the build would do while a question is open.

## Shift readiness and performance grading

**Confirmed December 12.** Run one production planning cycle before each shift, with the executable plan ready at shift start. The current cut remains 20 minutes before start. BR-04 concerns only the exact lead. See [performance grading](PERFORMANCE_GRADING.md) for what the existing rules cover and how to collect changes during a shift without rerunning the scheduler. The proposed collector, its frequency and any change in evidence retention remain open.

The [GitLab pipeline proposal](GITLAB_DATA_PIPELINE.md) uses Python and JSON without requiring ODBC on the transfer runner. The dependency and default settings in prompts 01 and 03 need to be reconciled before an ODBC-free application install. BR-09 remains about who operates the loader.

## Timing before each shift

**The [timing review](OPTIMIZER_TIMING_REVIEW.md) finds no spare time in the 15-minute scheduling goal.** At 50 aircraft, [the step targets](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L104) total 15 minutes from data pull through validation and 18 through acceptance and dashboard data commit. Time the verified dashboard read separately. None of these times has been demonstrated in the rebuild. The full 15-minute publication goal in the December 4 brief needs at least three minutes of savings plus time for waits.

The [end-to-end performance review](END_TO_END_PERFORMANCE.md) reports controlled SQL measurements, six additional findings and [tests for all 33 rule groups](CONSTRAINT_OPTIMIZATION.md). The live bottleneck remains unmeasured.

| ID | Default in force | Choice to change it |
| --- | --- | --- |
| BR-03 | Aim for 15 minutes. Warn above 15. The binding limit stays **20 minutes** under D-28. | Make 15 minutes the binding limit and revise the step budgets. |
| BR-04 | Start 20 minutes before each shift, at 05:40, 14:10 and 22:40 site time. | Start 30 minutes before, at 05:30, 14:00 and 22:30. |
| BR-20 | The shift plan and its goals must be ready within the window. The forecast follows separately (D-22, D-28). | Require delivery dates, late cost and criticality on the dashboard within the same window. |

These three choices come from the [December 4 brief](OWNER_BRIEF_2026-12-04.md#L13). Changing the target, the start time or the forecast deadline leaves the other two unchanged unless you specify otherwise.

## Ten decisions from the conflict register

The links give both source passages and the proposed correction. Letters match the [full questions](spec_conflicts/OWNER_DECISIONS.md).

| ID and situation | Default in force | Other choice |
| --- | --- | --- |
| [P09-02](spec_conflicts/OWNER_DECISIONS.md#p09-02) · Rework times disagree between the database and planner | **a** Keep the previous load current, fail the step and alert the operator. | In live use, adopt the new load and **b** publish forecasts only or **c** plan normally and report the mismatch. |
| [P09-08](spec_conflicts/OWNER_DECISIONS.md#p09-08) · Standard minutes missing, zero or negative despite a valid crew size | **a** Block every affected job, including rework and jobs in progress. | **b** Block only jobs that need those minutes. Allow other jobs with a valid duration from another source. |
| [P10-08](spec_conflicts/OWNER_DECISIONS.md#p10-08) · The declared load and an extra set of live dates are both present at a station | **a** Reject the whole run. No aircraft gets a new plan that cycle. | **b** Hold only that station’s jobs on that aircraft. If it is the last station, mark the due date unknown. A missing declared load still rejects the whole run under either choice. |
| [Y01-04](spec_conflicts/OWNER_DECISIONS.md#y01-04) · A later certificate record is inactive or its status is unknown | **b** A later non-active status overrides the older active record for that mechanic and certificate in both direct checks and cached windows. | **a** Count any active record covering the job if records represent independent qualifications. |
| [R12c-12](spec_conflicts/OWNER_DECISIONS.md#r12c-12) · Access to personal Gridiron cards | **b** Only the background worker holds the identity key. Live cards stay off while OD-19 is open. Even after approval, seeing your own card needs a separate way to verify identity. | **a** Once personal leagues are approved, allow the web server to hold the key for own-card access. Leads can see their team’s cards under either option once enabled. |
| [Q08-02](spec_conflicts/OWNER_DECISIONS.md#q08-02) · A player asks for erasure | **a** Erase work-derived ratings, attributes, position fits and receipts. Keep the generated call sign in past games. | **b** Also replace the call sign so colleagues no longer see the familiar name. |
| [R10-10](spec_conflicts/OWNER_DECISIONS.md#r10-10) · Records subject to legal hold | **b** No hold feature. Limit cleanup to what D-24 and D-25 already allow. | **a** Require every deletion routine to skip all records on a legal hold list. |
| [R12c-11](spec_conflicts/OWNER_DECISIONS.md#r12c-11) · Demo identity key | **a** Use the 32-byte SHA-256 digest of `TEST-GRIDIRON-IDENTITY` when no demo key is configured. | **b** Allow the 22 characters themselves as the demo key. Both choices forbid the test key in live use. |
| [Y06-02](spec_conflicts/OWNER_DECISIONS.md#y06-02) · Identical certificate needs, different approvals | **a** Share a record only when certificates, sources, alternative groups and approvals all match. | **b** Share by certificate combination and keep source and approval evidence with each job. Eligibility stays the same. |
| [Y07-06](spec_conflicts/OWNER_DECISIONS.md#y07-06) · Why an aircraft’s cost is unknown | **a** Widen the field and keep the exact cause in the permanent plan. Screens may group causes. | **b** Store one of six categories and define how each of the 16 causes maps to them. Costs stay the same. |

## Two rulings for your attention

These readings stand by default. Confirm P05-22 if you authorize its proposed SQL feed correction. You can also override any of the [92 questions settled from the specification](spec_conflicts/OWNER_DECISIONS.md#questions-that-were-raised-for-the-owner-and-settled-from-the-specification-92) by ID.

- [Q06-05](spec_conflicts/detail/Q06.md#q06-05) proposes removing the unused, manually set 30-day minimum. Policy defaults to 14 days for eligible snapshot copies. The installed procedure takes `@KeepDays` with a seven-day minimum. The separate 30-day period for plan display rows stays.
- [P05-22](spec_conflicts/detail/P05.md#p05-22) takes the cautious reading where the text is silent. In a SQL batch, one row dated after the cut invalidates that run’s entire in-progress work feed. Fixture files filter out late rows. No in-progress jobs from it are planned. Filtering out just the late rows would let the other jobs proceed.

## Remaining choices from the December 4 brief

The [brief review](BRIEF_RECONCILIATION.md#questions-for-the-owner) gives the evidence for these and the three timing choices above. The other 32 questions are available on request.

### Fleet, dependencies and data

| ID | Default in force | Choice to change it |
| --- | --- | --- |
| BR-01 | Include every aircraft with open work at the cut (D-32). Fifty is a planning size. | Cap the fleet at 50. Confirm whether to take the lowest open line numbers. |
| BR-02 | Report dependency loops to Industrial Engineering (IE). Hold the jobs in each loop and their successors until corrected. | Relax one dependency for that run and report the exception to IE. |
| BR-08 | The scheduler collects no supplier assistance data and makes no bookings. | Flag the need, hold until a supplier date or reserve limited capacity. Specify what the two columns of data set 5 mean. |
| BR-09 | The company data team loads Teradata and Oracle into SQL Server. FOCUS reads SQL Server. | Have this build supply and run the loader. |
| BR-10 | Enforce only dependencies marked hard. Keep the others for explanation. | Enforce the others too. Clarify whether the counts of 3–6 and 50+ successors include them. |

### Scoring and priorities

| ID | Default in force | Choice to change it |
| --- | --- | --- |
| BR-05 | Eligible verified extra work earns 80% credit (D-27). The brief’s equal-job example scores 90/100. | Reduce credit when extra work replaces missed planned work. One proposal is 30% alongside a missed job that holds up other work. |
| BR-06 | Show the aircraft’s criticality on each job. No separate job points (D-29). | Show points per job based on the number of downstream jobs or the longest remaining chain. |
| BR-07 | Criticality and any job points are for display only (DEC-31). | Use them to weight team grades. |

### Screens and reviews

| ID | Default in force | Choice to change it |
| --- | --- | --- |
| BR-11 | Keep the existing views. | Add a searchable Daily Plan for one date with booked crews. Managers see the fleet and leads see their teams. |
| BR-12 | Show one date at a time and protect commitments three days ahead. | Add a week view with days 4–7 provisional, or specify a longer period to protect. |
| BR-13 | Leads enter reasons for missed jobs on Shift Performance, following [P27-09](spec_conflicts/detail/P27.md#p27-09). | Also list missed jobs and offer reason entry on the lead’s main screen. |
| BR-14 | Leads give reasons after a miss. | Let leads warn IE and planners before a shift without changing the plan. |
| BR-15 | Mechanics see their assigned duties and own certificates. | Also show all open jobs on their team and shift for which they are certified. |
| BR-16 | The [app worker](spec_conflicts/detail/R11a.md#r11a-01) saves IE reviews. Standard revision labels have a [64-character limit](spec_conflicts/detail/R11a.md#r11a-03). | Choose the evaluator worker with changed permissions, widen storage to 160 characters, or both. |

The brief left BR-13 and BR-16 unresolved. The register supplies the readings above. Confirm or override BR-16 before implementing the review command in stage 26.

### Keeping history

| ID | Default in force | Choice to change it |
| --- | --- | --- |
| BR-17 | Keep plan display rows 30 days and snapshot working copies 14 days. As written, a rebuilt plan still cannot be read through the dashboards or API. | Keep details longer (give periods), or rebuild on demand. Specify whether the dashboards and API must show rebuilt rows again. |
| BR-18 | Delete detailed scoring evidence after 90 days only once the compact job record exists (D-25). | Retain the detail for analytics. Specify how long. |
| BR-19 | Keep unaccepted plans, staged candidates and their source rows. | Allow deletion of unaccepted candidates and stages after 90 days and source rows from unaccepted runs after 400 days. |

## Economics addendum

The [rate comparison and open items](BRIEF_ADDENDUM_2026-12-04_ECONOMICS.md#8-open-items-for-the-owner) concern planning estimates. Changing the rate can change which aircraft gets priority.

| ID | Default in force | Choice to change it |
| --- | --- | --- |
| BA-1 | Keep the D-31 airline economic proxy by airline and minor model, $39,010.36–$84,372.07 per late day, prorated by the minute. | Replace the proxy with a ticket revenue figure. If so, answer BA-2. |
| BA-2 | Skip if keeping D-31. | Choose the earlier daily ticket revenue, November 11 expected daily ticket sales, or one flight’s revenue at recorded occupancy or all seats sold. Charge daily by the minute or once per late aircraft. |
| BA-3 | Show rate, due date, cost status and reason if unknown. The separate G-A1 proposal adds customer, minor model and airline. | Also show seats, fares and ticket revenue for information only. Data covers 12 customers. |
| BA-4 | Qatar Airways and Turkish Airlines 787-10s lack rates. List them every run with unknown cost, never zero. They represent 90 of 509 open orders in the supplied data. | Supply both rates or an explicit pricing rule. |
| BA-5 | Use the Air Canada 787-10 rate as supplied for 14 orders. Its layout is still marked for verification. | Confirm the planned layout, correct the rate or withdraw it and leave those aircraft unpriced. |
