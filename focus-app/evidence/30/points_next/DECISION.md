# One team score when aircraft compete for resources

**Recommendation for a supervised trial.** Evaluate the combination of verified work a team could do in its assigned window. A lower fleet penalty takes priority. Where two outcomes have equal cost, prefer more verified work and greater adherence. Divide the single score among the jobs afterward so a supervisor can explain it. Keep dispatch under the scheduler's control.

[Try all 40 choices](https://focus-ad-astra.vercel.app/#choice) · [Scorer](../../../tools/scoring_lab/fleet_choice.py) · [Comparison](decision.py) · [Exact results](decision.json)

This is a synthetic, offline experiment. D-27 remains the only stored team score and is a demonstration. The study changes no release, assignment, approval, labor grade or Gridiron award. Today's 80/20 split expresses the preference for following the plan while rewarding useful, in-sequence pull-ahead. It has no factory calibration.

## Why the team needs a single score for the combination

The [50-aircraft inspection experiment](SLOTS.md) fixes a 100-minute mechanic window, six eligible jobs, 44 other aircraft and one QA calendar. For every feasible combination, find the least expensive assignment of all 50 aircraft to 56 available inspection slots. Independent certificates prove each matching is optimal for this model. A missed task uses its reserved later mechanic slot. Charge exact minutes past local CS744 unload plus two days at each aircraft's daily rate. Preserve line-specific dependencies and existing reservations.

| Work completed | Planned / extra standard minutes | Current demo | Candidate | Added conditional fleet cost |
| --- | ---: | ---: | ---: | ---: |
| A, B, C, F as assigned | 100 / 0 | 100.0 | 100.0 | $0.00 |
| A, B, C | 90 / 0 | 90.0 | 99.3 | $0.00 |
| A, B | 60 / 0 | 60.0 | **72.4** | $14,763.99 |
| A, C, F | 60 / 0 | 60.0 | **70.2** | $16,189.11 |
| C, D, F | 40 / 60 | 88.0 | **61.8** | $20,945.89 |

Two jobs beat three at equal effort. Completing every minute with a different mix can earn fewer points. Ignoring shared QA reversed 95 of the 761 strict cost comparisons in this experiment. Dollar differences are relative to the $558,101.12 best conditional forecast. They are neither payments nor realized savings.

A [separate small test](oracle.py) gave a 20-minute gate and 80 minutes of ordinary work to one team. Completing the 80 minutes and two easy 10-minute extras scored 96 today and **48** in the experiment. Completing only the gate scored 20 today and **60** in the experiment because it protected $9,444.44 in projected penalties. Completing both planned jobs earned 100.

## Calculation

1. **Fix the choices before assessing work.** Use the accepted obligations, named resource availability, calendars, predecessor releases, parts, holds and protected commitments. Compare only alternatives satisfying the same higher-priority requirements. Assign zero completion credit for effort without verified progress. Only eligible pull-ahead can count. Unresolved safety, quality, sequence, readiness or responsibility evidence requires review. The prototype takes these checks as inputs. It does not infer them from a dollar estimate.
2. **Price feasible bundles together.** Hold jobs outside this team's control and their resource demands fixed, allowing their feasible downstream timing to respond. Price the whole fleet for each feasible subset of the team's work, including doing none. Require equivalent coverage and credible evidence of optimal cost for the choices. Missing values, an incomplete menu, or a cheaper alternative to the full accepted plan withhold the comparison. Re-evaluate the plan if the available options have changed.
3. **Give each distinct fleet cost a range of points.** For cost C, set its center to 100 × (worst cost − C) / (worst cost − best cost). The boundary between two neighboring centers is their midpoint. The outside boundaries are 0 and 100. All choices with the same cost share an interval [L, H]. If costs are all equal, use [0, 100]. The midpoints are a design choice for testing. They avoid a fixed exchange rate where extra volume could buy back a more expensive decision.
4. **Use verified execution within the interval.** Let D be expected standard person-minutes after approved relief, P verified planned minutes, and U eligible extra minutes. The application supplies the exact execution fraction E under its normal capped 80/20 rule. The score before relief rescaling is L + (H − L) × E. No job-count bonus applies.

```
E = 0.80 × min(1, (P + U) / D) + 0.20 × min(1, P / D)
Team points = 100 × (L + (H − L) × E) / H_remaining_plan
```

Normally H_remaining_plan is 100. For an approved external blocker that only removes options, exclude that obligation and the choices containing it. Keep the original interval boundaries and use the upper boundary for the remaining plan as the denominator. Completing that plan can still earn 100. When no obligations remain the result is neutral. If a different bundle is now cheaper, withhold for review. A change that also changes downstream availability, crew or cost assumptions needs new evidence. Never silently alter past goals.

For a still-feasible choice, relief can only raise E and leave the denominator unchanged or lower it. That protects the score. Recomputing the intervals after relief instead lowered 58 of 2,202 comparisons in the small experiments. Keeping them fixed eliminated all 58. A one-decimal display reserves 0 and 100 for exact endpoints. Rounding may still hide small differences. The scheduler compares exact amounts.

[Follow the same aircraft across two shifts](RECURRING.md) and [share credit between a prerequisite and its successor](CREDIT.md). This extends the explanation to histories in which some job combinations are infeasible.

## Explain each job's contribution

Using the fixed comparison, add completed jobs in every possible order. Average the increase in the one score when each job joins the set. These are Shapley values. They sum exactly to the team score, including effects shared by multiple jobs. For AB, A contributes **43.9** and B **28.5**, totaling 72.4. The preview distributes rounding remainders to reconcile the displayed tenths. This allocation describes the completed set. A supervisor cannot preprint those values on a dispatch list.

The [independent checks](test_oracle.py) found 15 of 128 small contexts where the preferred job reversed after another completion. Two individually harmless misses together added $416.67 in the joint example. No fixed independent points per job can represent those interactions. The exact implementation accepts independent bundles with feasible subsets, and limits the job breakdown to ten completed bundles. It uses one lookup per subset instead of enumerating all permutations. The tests compare both approaches.

## What the tests can establish

| Check | 128 small synthetic contexts | One 50-aircraft shared-QA context |
| --- | ---: | ---: |
| Feasible work combinations | 1,515 | 40 |
| Pairs with different fleet cost | 9,022 | 761 |
| Current execution score favored the costlier choice | 1,569 | 147 |
| Current execution score tied unequal costs | 336 | 17 |
| Candidate reversals / display ties on unequal cost | 0 / 0 | 0 / 0 |
| Equal-cost pairs | 3,483 | 19 |
| Completed work combinations tested again after approved relief | 2,202 | 21 |
| Lower candidate scores after relief | 0 | 0 |
| Single blockers requiring planning review | 49 | 3 |
| Single blockers leaving no obligation | 8 | 0 |

These pairs share underlying schedules. Zero reversals tests an ordering built into the formula. It cannot establish that the estimated costs predict actual losses. A consistency check against independent brute force covers all 1,515 small choices. The 50-aircraft case verifies every assignment against a matching lower bound and reprices all 2,000 outcomes. Neither represents a full production network.

**A policy conflict remains.** In 2 of 108 one-for-one exchanges of equal minutes in the small tests, once other work was missed, an extra job protected more fleet value than a planned job. In the 50-aircraft test, AD and BCF each use 80 minutes. AD has less planned work and lower cost. The economic rule can prefer a substitution, contrary to the existing strict planned-minute preference. The full plan still won every tested context. A supervisor should review such recoveries, never encourage a crew to chase forecast points. No change to [SP-P3 or SP-P10](../../../../docs/reference/15_SCORING_POLICY_DECISION.md) is authorized by this experiment.

## What happens across teams?

A [two-team test](JOINT.md) found that a team's share of the total could increase when its choice raised the fleet penalty. Apply this formula once to the scope being assessed. Price shared effects jointly and use job shares as explanations. For a team evaluation, hold other teams at their planned choices and withhold when the observed choices invalidate the comparison. This experiment covers 30 combinations with independent labor budgets. Interchangeable crews, commitments across shifts and historical pooling remain open.

## Can one score handle thousands of jobs per aircraft?

[Scale measurements](SCALE.md) separate the routine team grade from counterfactual pricing. The [milestone study](CHECKPOINTS.md) also tests partial progress and repeated reports. Keep the published score independent of any enumeration of feasible subsets.

## What about shared mechanics and longer periods?

[Sharing one mechanic](LOAN.md) changed the cheapest plan at all three tested travel times. At five minutes per transfer, moving a qualified mechanic across teams cut conditional penalty by $7,916.47 even though output fell five standard minutes. Use the joint result when labor can move between teams. Recheck any plan that was frozen under different staffing assumptions.

[The period experiment](PERIOD.md) shows why the formula must be applied once at the reporting scope. Averaging scores favored more expensive work in 11,323 pairs. Pooled scoring preserved all 715,738 strict cost comparisons across two independent 50-aircraft groups. Repeated forecasts for one delivery require joint evidence and a review.

## What if the pre-shift assumptions change?

A [sensitivity test](sensitivity.py) moved one external prerequisite 20 minutes later for each aircraft in turn. The study solved 50 × 40 fresh matching problems using the same priced jobs and QA calendar. Every matching met its independently checked lower bound. The original full plan remained cheapest or tied for cheapest in all 50 trials.

The [changes in exact costs](sensitivity.json) tell a different story for incomplete execution. Seven of the 50 single-line changes reversed at least one comparison. Among 38,050 comparisons that had different original costs, 244 reversed, involving 128 distinct pairs. AB remained preferable to ACF in every case. For a more fragile choice, CF originally cost $741.90 less than DF. Holding line 1208 back by one slot made CF cost $24,828.10 more than DF. Line 1208 is outside the six choices.

The optional `reviewed_points` check retains the original value only if it still orders that outcome correctly against every other option for the supplied scenarios. If a reviewer treats **all 50 delays** as plausible simultaneously for review, only six of the 40 outcomes retain their ordering, including the full plan. Each scenario has one delay. This deliberately conservative screen withholds the other 34, even when their order changes against just one alternative. Do not apply every hypothetical delay as a mandatory review. Use actual, timestamped external changes and evidence of avoidable decisions. An unknown or changed option set needs fresh review. The public lab shows the fixed starting scenario only.

Run `python -m evidence.30.points_next.sensitivity` to rebuild the JSON and `python -m pytest -q evidence/30/points_next/test_sensitivity.py` to check every reported reversal and independently repeat line 1208.

## Limits and production path

- **Slack screens decisions.** In [two reduced six-shift runs](SLACK.md), handoffs with at most 60 minutes of free slack accounted for 93.8% and 89.0% of recorded team-attributed waiting minutes. More than half of total team-attributed waiting minutes matched approved misses. Raw waits, low slack and a high customer rate are insufficient evidence of an avoidable delay. Include protected starts, rare crews and shared resource contention in screening even without a local successor. The [backfill trial](BACKFILL.md) also shows that early segment credit can resemble a miss later.
- **Forecast quality can veto grading.** A [separate 728-job FOCUS stress run](IMPACT.md) deliberately disabled improvement moves. Holding two repairs exposed a cheaper forecast. [Replaying it on the original unrestricted input](RESCUE.md) passed independent validation, reducing projected cost 5.48%. The score was withheld. Treat that as a planning issue.
- **Keep the pre-shift run bounded.** This prototype enumerates small choices offline. It adds no pre-shift or intrashift rescheduling. A live design needs approved bundles from the plan, independent bounds on missing alternatives and a cut identity binding rates, slots and deadlines. A single change to crew availability or an undisclosed constraint invalidates the comparison. A Boolean in a research fixture is no substitute for those receipts. Never enumerate subsets of the full backlog.
- **Do not pool these points as a production KPI.** The scale depends on available alternatives. A small price difference can span half the scale when only two costs exist. Teams can share the same economic consequence. Before any use across teams, price a shared outcome once and partition it without double counting. Validate against supervisor judgments, cost uncertainty, rolling periods, protected stops and mixed progress. D-27 continues to pool actual components for every published range. No personal grades.

## Reproduce

From the application root, run the following commands in the project environment. The [QA matching](SLOTS.md), [shift studies](SLACK.md) and [scheduler replay](RESCUE.md) include their own reproduction steps.

```sh
python -m evidence.30.points_next.decision > /tmp/focus-decision.json
cmp /tmp/focus-decision.json evidence/30/points_next/decision.json
python -m pytest -q evidence/30/points_next docs/execution/dashboard/test_risk_data.py
python docs/execution/dashboard/trial_data.py
```
