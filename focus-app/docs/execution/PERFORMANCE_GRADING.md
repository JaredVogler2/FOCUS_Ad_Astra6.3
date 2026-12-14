# What happened during the shift?

> Original stage 00 review. The [stage 21 observation replay](../../evidence/21/REPORT.md) now tests eight feeds, frozen goals, recognition of completed work and reviewed exceptions on synthetic data. The [stage 22 evaluation](../../evidence/22/REPORT.md) adds stored results and scoped historical comparisons. For implementation and current evidence see [progress](PROGRESS.md) and [application setup](../../README.md).

## One grading method across changing plans · December 14, 2026

The [demonstration policy](../../focus/performance/score.py) uses 80% attainment and 20% adherence, with the applicable out-of-sequence deduction. The policy is reusable. The expected work changes with the executable plan finalized by shift start. Each earning unit keeps its own aircraft, phase, standard effort, team, shift and original priority. The forecast makes no promises for grading. Later changes in slack, estimated part dates or projected delivery cost do not revise earlier priorities.

### How the grade is calculated

[Explore seven shift outcomes](../../evidence/30/grade_examples/shift-score.html) or [review the test cases](../../evidence/30/grade_examples/test_grade_examples.py). Download the HTML and open it in a current browser. The application generated every result in advance. The page runs offline.

Count standard person-minutes of verified progress. A job count or the actual hours spent cannot establish that progress. For the current [demonstration policy](../../focus/performance/score.py), use these amounts.

| Symbol | Minutes |
| --- | --- |
| D | Frozen expected work plus approved additions, less work already complete at shift start and approved relief |
| P | Earned planned work, including earned approved additions |
| X | Eligible extra work. Exclude work deliberately started out of sequence |
| S | Planned work deliberately started out of sequence, counted once per affected unit |

```text
Throughput = min(1, (P + X) / D)
Adherence  = min(1, P / D)
Score      = 80 × Throughput + 20 × Adherence − 10 × S / D
```

Keep the result between 0 and 100 and round once to one decimal, with halves rounded up. The sequence deduction is proportional. If 10% of the expected minutes are affected, subtract one point. A discretionary off-plan violation removes that extra credit without another deduction. Missing required evidence can withhold the grade. With complete evidence and no net obligation, display a neutral outcome. For group or period grades pool the underlying amounts before calculating the score once.

An eligible extra minute helps reach the throughput target. Only a minute on the plan earns both shares. Plan adherence measures completion in the applicable credit window. It does not check exact start times. The frozen plan determines the commitments for that shift. Replaying verified corrections against those commitments does not invoke the scheduler.

### How the five weight splits compare

[Testing 60/40 through 80/20](../../evidence/30/weights_next/README.md) found that 70/30 scores half planned work plus an equal amount of eligible extra work at 85, compared with 90 today. The 75/25 result is 87.5. In 432 synthetic windows with reduced mechanic time, 70/30 and 75/25 led to the same mean cost of the highest-scoring choices in 416 cases. The ranking of those two varied with how ties were broken. We recommend a parallel 70/30 trial while retaining 80/20, including review of legitimate substitutions and critical misses.

### The same output against different plans

For example, suppose the same two jobs A and C are completed. Each job below is worth 100 standard person-minutes. C is eligible for extra credit when it falls outside the plan. There is no sequence deduction or approved relief.

| Frozen plan | Output | Adherence | Score | What to review |
| --- | ---: | ---: | ---: | --- |
| A and C | 100% | 100% | 100.0 | Both done |
| A and B, B was MUST | 100% | 50% | 90.0 | Unexplained MUST miss |
| A and B, B was FILL | 100% | 50% | 90.0 | Missed planned work |

These are three alternative starting plans in a [controlled test](../../tests/unit/test_grade_plan_binding.py). The last two results illustrate why a high score alone cannot certify economic priority. [Open the example](../../evidence/30/priority_view/README.md) to see what the manager can investigate. A [six-shift replay](../../evidence/30/binding_next/README.md) shows a job changing from PLAN to MUST after its free slack fell from 431 minutes to zero.

An executable plan finalized exactly at the shift boundary qualifies. A replacement finalized a microsecond later cannot displace that timely plan. A verified correction to the completion time can move credit between shifts. In the second test, a corrected completion moved into the earlier shift and total planned credit stayed at 200 minutes. Store revisions with their evidence and retain the previous result. Changes in recorded work can be reconciled without another scheduling pass.

## Original stage 00 review

**The grading requirement is in the specification. A complete history of changes during a shift is only partly covered.** The owner confirmed one pre-shift production run, with the plan ready at shift start. Keep observing after that plan is ready. A change in factory conditions can make an assignment unsafe, provide evidence for a missed goal or affect the next plan. Those are three separate decisions.

This is a review of [the owner's requirements](OWNER_REQUIREMENTS.md#part-3--the-owners-brief-and-rulings-given-in-the-build-session) under A-11. The application, feeds and screens have yet to be built and tested. The live grade needs approved policy and reviewers (OD-15 to OD-17). The collector below is a proposal.

## What the existing design answers

| Question | Answer and source |
| --- | --- |
| How did performance change? | [Performance Over Time](../../../docs/reference/11_UI_AND_API.md#L649) lets a user choose an authorized team, superintendent or business unit. Choose a shift, production day, ISO week, rolling 30 days, calendar month, quarter, year or inclusive custom range up to 400 days. Filter by shift and break down by shift, day, week, month or quarter. S3 belongs to its start date, even across midnight. Attribute the team at shift start. [Period rules](../../../prompts/22_SCORING_AND_ROLLUPS.md#L283) |
| What should have been done? | For each team-shift, use the frozen units in the last executable plan finalized by shift start covering that day. Show its ID and time. If none was ready, flag the first covering stand-in. Without a covering plan show no obligation and record verified work separately. Show the original plan, approved feasible in-shift additions, relief and net expected work separately. A new job alone cannot increase a goal. [Plan of record](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L41) and [amendments](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L127) |
| What was actually done? | Show starts and actual intervals for context. Credit verified phase completion or explicitly verified segments once. Distinguish work in progress, unverified reports, work already done before the shift, verified off-plan work and out-of-sequence work. A clock interval cannot prove completion. [Lifecycle and credit](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L67) |
| What was missed and why? | Drill down from the period to the team-shift, aircraft, job and phase. Show each missed unit, all known causes, supporting evidence and review status. Keep `NO_REASON_ON_RECORD` visible. Keep jobs blocked, quarantined or deferred before scheduling separate from obligations missed on shift. [Job records](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L301), [performance queries](../../../docs/reference/11_UI_AND_API.md#L362) and [planning dispositions](../../../prompts/15_WHOLE_FLEET_SCHEDULER.md#L128) |
| How much can we explain later? | The evaluation, compact team-shift record and job outcomes including causes persist. Detailed per-unit evaluation evidence expires under the 90-day policy once the current job record exists. A quarter can exceed 90 days. Show `DETAILS_EXPIRED` when applicable. A promise to reconstruct every individual event for any 400-day range would require a separate retention decision. [History](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L314) |

**Example.** A team starts with 600 planned standard person-minutes. A 60-minute emergency job arrives and is accepted as a feasible addition. The team completes 540 planned minutes including that addition. The remaining 120 minutes are blocked by a part. With complete evidence, no other credit or charges and a pending claim, the denominator is 660 and the demonstration result is 81.8. If an independent reviewer approves relief for all 120 missed minutes, the denominator becomes 540 and the revised result is 100.0. Both views still show 120 minutes of unfinished work and the original 600-minute goal. If the job was only reported complete, it earns no credit. See [the formula](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L212).

Use one calculation for every period. Sum exact components before computing the score. For example, 200 of 400 minutes plus 100 of 100 gives 300 of 500, or **60%**, assuming no extra credit or charges. Averaging the two percentages would incorrectly give 75%. Keep missing shifts visible, label partial results and withhold the official aggregate for incomplete or incompatible inputs. Extra output, sequence charges and excusals have distinct effects. Do not add counts for overlapping causes as if they were independent losses. The score is team-level and remains a demonstration until approved.

The specified breakdown supports trends. A dedicated comparison of two arbitrary ranges would be an extension. Use the same scope, work units and policy, show totals and rates side by side with missing shifts, changed team membership and period lengths, and suppress a misleading grade change across incompatible policies. Report both the amount of lost work and the portion independently excused.

[SQL smoke tests](../../evidence/00/performance/sql-checks.log) passed for duplicate events, amendment windows, reviewer separation, job totals and unchanged evaluations. These tests check storage and safeguards. They supply the demonstration values to SQL. The [arithmetic check](../../evidence/00/performance/check_grading.py) reproduces the examples above and the retention boundary independently. Neither test verifies the future application or a live producer.

## One planning cycle, ongoing observation, then grading

| When | Behavior |
| --- | --- |
| Before the shift | Run once per scope and shift. Current local cut → start times are 05:40 → 06:00, 14:10 → 14:30 and 22:40 → 23:00 in America/New_York. S1 normally solves in full. S2 and S3 normally repair. Fallback and retries belong to the original cycle and deadline. Publish executable first. Keep forecast on that cycle's snapshot. A late plan remains a reported miss. |
| During the shift, proposed | Collect changes independently, show provisional progress with an as-of time and coverage by source. Keep open work pending. A verified new fact can block dispatch and request repair. No automatic reschedule, reordering of goals, approval of an exception or score publication. Include changes between the cut and shift start. |
| After the credit window | The current [evaluation pipeline](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L56) stages, collects and evaluates separately. Scheduled times allow for up to 60 minutes of authorized overtime plus five minutes. Use the actual credit window for each shift. Reconcile the final increment, verify coverage and calculate all closed shifts. A subsequent correction appends a revision only when inputs materially change. |

One run means one scheduled production planning cycle. Count a forecast, retry, repair fallback and drift comparison inside that cycle separately for performance reporting. Bind the run key to scope and target shift, including after a restart. The [existing on-demand commands](../../../docs/reference/10_PIPELINE_AND_OPERATIONS.md#L144) also permit unpublished scheduling and scenarios. Keep the collector unable to call them. Reconcile those manual entry points with the owner's cadence before enabling them in production. The current lead is a default. The clarification settles readiness and frequency.

## Capture the changes that explain a miss

A hold appears at 09:02 and clears at 09:17. A comparison of the initial and final states shows neither change. Even a five-minute poll could miss a shorter interruption. **Keep the transitions at the producer.** Faster polling can reduce display lag. Only a durable sequence of changes, or a source retaining each version, can explain everything that happened between polls.

**What the SQL test caught.** In [two synthetic deliveries](../../evidence/00/performance/collection.jsonl), the first feed was certified through 09:30 and already included an event observed at 09:40. An event observed at 09:37 arrived next. Reading only timestamps later than 09:40 returned zero new events. Rereading from 09:30 and removing duplicates found it. Separately, the inspection batches contained zero, one and zero active holds. Comparing only the first and last batches missed the hold. These cases show why the producer's completeness guarantee matters. An overlap alone cannot recover arbitrary gaps.

1. **Collect two kinds of evidence.** The [eight observation feeds](../../../docs/reference/09_DATA_SOURCES.md#L862) cover lifecycle, intervals, amendments, claims, decisions and supporting evidence. Separately trace new or withdrawn work, reopened jobs and changes in dependencies, parts, holds, certifications, staffing, calendars and capacity. Tie each change to the affected line, job, phase, team-shift and original plan when known. Distinguish already-known blockers from new facts, and known effective time from when the system learned of them.
2. **Use a producer change stream when possible.** Track the committed source position per feed separately from the time through which it certifies completeness. Preserve the original key, source revision where available, prior and current state or references, correction or withdrawal, effective, recorded, observed and ingestion times where supplied. Retain the sequence for equal timestamps. Append each distinct event once, quarantine conflicting replays, and advance the checkpoint only when the data and receipt are durable. Retries resume after the last committed position. Do not infer deletion or completion from a missing row.
3. **Handle snapshots honestly.** [Landing rules](../../../docs/reference/09_DATA_SOURCES.md#L727) distinguish events and replacement batches. Read each receipt and its rows consistently. Compare complete generations by stable keys and row contents, retaining duplicate counts. A change in a snapshot gives bounds on when it happened. If only the latest state is available, label that limitation. Recover gaps from retained history or rebuild the current state and report the missing interval. Reconcile nightly and at the planning cut. An empty increment gives no proof that the source is empty or caught up.
4. **Respect each feed's contract.** Use version and void semantics only on feeds that have them. Preserve explicit rescissions and superseding decisions on other feeds. A timestamp filter alone misses late arrivals with old effective dates. Retry unresolved links to jobs first observed during the shift after their identity is admitted. Never invent a phase to make a join succeed. See [R09c-09](spec_conflicts/detail/R09c.md#r09c-09), [Y02-09](spec_conflicts/detail/Y02.md#y02-09) and [Y11-V01](spec_conflicts/detail/Y11.md#y11-v01).
5. **Protect execution.** A grading observation cannot promote a source or plan head. A reported adverse change should put the affected action on hold pending verification. Refresh facts via the authorized admission path and [recheck dispatch](../../../prompts/19_PUBLICATION_AND_DISPATCH.md#L83) against the current admitted source. A clear signal alone cannot authorize work. Record a blocked action and repair request for the next cycle. Keep the grading baseline unchanged. This requires a current-facts refresh design independent of the scheduler.
6. **Close against the evidence.** At a common knowledge time, reconcile the eight receipts. The five required feeds must cover the credit deadline, including certified empties where required. Missing coverage yields unknown. Reconsider late corrections, reopened work, voided intervals, changed decisions, both sides of overlapping overtime and coverage-only changes. A repeated poll with no substantive change yields no new evaluation. Compare periods using the current revisions and retain prior revisions for audit.

The [eight established causes](../../../docs/reference/08_SCORING_AND_PERFORMANCE.md#L142) cover late parts, same-team and cross-team predecessors, capacity, skills, duration overrun, injected rework and plan churn. Keep observed blockers separate from suggestions, submitted claims, decisions and approved relief. Link a proposed reason to affected work, its timing and source evidence. An outage overlapping a job is a lead to investigate. It cannot establish cause by itself. Only an independent authorized reviewer grants discretionary relief. Preserve the original miss even when it is excused.

## How to decide whether incremental collection helps

Use the proposed [GitLab and Python data path](GITLAB_DATA_PIPELINE.md) for the trial. Start in shadow mode on producer publication, or trial a five-minute collection interval with no overlapping polls. The pilot would measure the achievable freshness before setting a limit. Keep resource use bounded, isolate the collector from planning locks and give the pre-shift cycle priority. Compare with the existing full path at identical cutoffs and knowledge times. Include nightly reconciliation and the close sweep in total daily cost.

- Measure change-to-display lag, source coverage lag, backlog, transferred bytes, SQL reads, log growth, lock waits, CPU, peak memory, end-of-shift catch-up and pre-shift elapsed time. Compare median, p95, worst case, missed shifts and runs per scope. Advancing collection only helps the 15-minute goal if it reduces work on the measured planning path.
- Require identical goals, verified credit, exact components, causes, job rows, current evaluations and history for equivalent inputs. Require zero extra planning cycles. Test outage and restart, duplicate delivery, older events arriving late, conflicting revisions, empty versus missing receipts, a disappearing job, a hold applied and removed between polls, revocation, reinstatement and unlinked new work.
- Exercise S3 across midnight and daylight saving changes, overlapping overtime, approved additions, rejected and appealed claims, no reason recorded, reopened work and late corrections after quarter close. Verify custom ranges of 400 and 401 days, partial coverage, mixed policy, expired detail and cross-team access. A scope change must never expose another team's evidence.
