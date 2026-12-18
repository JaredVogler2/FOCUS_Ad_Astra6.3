# Is this a better shift plan?

Use one copy per cut and evaluation scenario. Store populated copies only in the approved internal evidence store. Blank means unmeasured. Record explicit reasons for missing values.

**Run context**  
Cut and timezone · source revision and snapshot digest · prior accepted plan · code and policy versions · runner · planning horizon · forecast assumptions · search limits · random seed · input census · experiment owner

| Measure | Planner if reconstructable | Current FOCUS | Challenger |
|---|---|---|---|
| Aircraft / jobs reconciled, including held work | | | |
| Hard violations / required checks skipped | | | |
| Protected slots kept / exact crews kept / downgrades | | | |
| Executable first shift preserved in projection | | | |
| Finish unknowns and rate unknowns by aircraft | | | |
| Conditional finishes / estimated rates | | | |
| Fleet controllable penalty, exact before display rounding | | | |
| Already unavoidable exposure, separate | | | |
| Late aircraft / late minutes / worst individual worsening | | | |
| Travel and wait / overtime / crew churn / deferred phases | | | |
| First valid plan / final plan / authorized display, seconds | | | |
| Peak memory / storage / timeout stage | | | |
| Planner objections and unmodeled constraints | | | |

## Rules for reading the comparison

1. Keep the same work, source facts, commitments, budget and forecast logic for every comparable alternative. For the first-shift experiment, only the proposed shift changes. Verify independently that each continuation preserves the assigned work and resource use. Never release a job solely on a forecast.
2. Reject infeasible candidates or skipped required checks. Apply the canonical comparator, including individual commitment protection, unknown-set guard, exact controllable cost and subordinate tie-breaks. Report the level that decided the result. A protected slot may legitimately outweigh money.
3. For fully comparable forecasts, modeled reduction equals baseline controllable penalty minus candidate controllable penalty. Positive favors the candidate. If incomplete, withhold fleet totals, report changed coverage, and show only a separately labeled common-aircraft subtotal. Show each aircraft helped and hurt. Use the existing economics implementation, with daily rate times late minutes divided by 1,440 and the approved local grace boundary. Distinguish planning proxies from finance-confirmed liabilities.
4. Separate an offline diagnostic from the 900-second end-to-end target. Start at the earlier of first pull or cut. Record preparation, solve, independent checks, readback, signing, recovery and first usable authorized display. Report executable and forecast milestones separately. Record failures and never count missing steps as zero.
5. Across consecutive cuts, report median and worst change, losses, deadline misses and forecast calibration. Never sum overlapping projections for the same aircraft as savings. For a period estimate use a rolling simulation with each policy carrying its own state, common external shocks and one terminal cost per delivery. Historical actuals reflect the policy that ran. Shadow results estimate opportunities, and an approved operational evaluation is needed to establish realized impact.

**Planner review**  
Which scarce resource moved, which aircraft gained or lost time, what assumption drives the result, and what could prevent execution? Record a reason to keep the current plan even if the model prefers the alternative.

**Decision**  
Retain incumbent / investigate / advance to next shadow test. Record the owner, unresolved findings and next falsifiable test. This worksheet cannot authorize dispatch.
