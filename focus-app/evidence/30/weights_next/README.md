# How much should plan adherence count?

**Pilot 70% throughput and 30% plan adherence alongside the current 80/20 demonstration. Keep 75/25 as the closest alternative.** The two challengers gave the same modeled cost in 416 of 432 reduced-capacity windows under an equal tie rule. The 75/25 average was $5.83 lower. Omitting one synthetic fleet at a time could reverse that difference. The case for trying 70/30 is stronger recognition of planned work, fewer ties between outcomes with different costs, and less downside when tied work is chosen poorly.

[Try the seven examples](../grade_examples/shift-score.html) · [Combined figures](summary.json) · [Observed shift replay](shifts.json) · [Other priced scenarios](economic.json) · [Grade formula](../../../docs/execution/PERFORMANCE_GRADING.md#how-the-grade-is-calculated)

All figures are synthetic. The application still uses 80/20. The [study](comparison.py) made four in-memory copies of the demonstration policy, varied only the two scoring weights and called the same application formula. Each trial has a distinct policy hash. There is no change to a plan, authorized assignment, stored score, Gridiron result or incentive.

## What changes for a team

Suppose the original plan contains two 100-minute jobs. In the middle column the team completes one and substitutes an eligible job worth 100 minutes. In the last column both completions are eligible extras. No approved relief or sequence charges apply here.

| Throughput / adherence | Both planned | Half planned, half extras | All extras |
| --- | ---: | ---: | ---: |
| 60/40 | 100 | 80 | 60 |
| 65/35 | 100 | 82.5 | 65 |
| 70/30 | 100 | 85 | 70 |
| 75/25 | 100 | 87.5 | 75 |
| 80/20 | 100 | 90 | 80 |

If the team completes half the plan and nothing else, every split gives 50. The weights matter only where credited extras raise throughput above plan adherence. Scores use verified standard person-minutes. A large job and ten small jobs of the same total standard effort can have identical points.

## Would chasing the highest score protect delivery?

A team occasionally loses time after its plan is frozen. We tested which work would earn the highest displayed grade if only 60, 75 or 90 minutes of a 100-minute window remained. There are six ready jobs on different aircraft competing for that one mechanic and 50 aircraft competing for the same inspection calendar. The team has no approved relief in this test. All alternatives keep the original target. For each feasible combination the [QA calculation](../points_next/SLOTS.md) verifies the minimum fleet penalty under that limited model, including cost consequences on all other aircraft.

**Mean excess** is the projected late cost of the highest-scoring work above the cheapest feasible work in the reduced window. Lower is better. The middle estimate assumes equal likelihood among tied highest scores. The other two columns always select the cheapest or costliest of the ties. These are modeled conditional differences per scenario. They cannot establish savings or predict a crew’s choices.

| Split | Mean excess, equal ties | Cheapest tie | Costliest tie | Windows where every top score cost more than necessary |
| --- | ---: | ---: | ---: | ---: |
| 60/40 | $6,168.74 | $4,866.26 | $7,509.45 | 220 / 432 |
| 65/35 | $6,158.52 | $4,889.21 | $7,466.07 | 222 / 432 |
| **70/30** | **$5,614.80** | **$4,357.86** | **$6,909.99** | **192 / 432** |
| 75/25 | $5,608.97 | $4,207.84 | $7,071.99 | 188 / 432 |
| 80/20 | $6,006.00 | $4,551.02 | $7,510.46 | 194 / 432 |

Against 80/20, the equal-tie cost at 70/30 fell in 21 windows, rose in 10 and stayed the same in 401. At 75/25 those counts were 22, 6 and 404. Head to head, 75/25 was cheaper than 70/30 in six cases, costlier in ten and equal in 416. The average difference for 75/25 minus 70/30 ranged from −$32.50 to +$71.68 when dropping all three observations of one fleet in turn. This sensitivity range is not a confidence interval. Each split left substantial risk.

### How often did the higher score favor more late cost across all choices?

Each row compares the same 120,454 unordered pairs of feasible choices with unequal costs. Equal-cost pairs are excluded. Equal scores remain a separate outcome. This weights windows with more alternatives more heavily than the highest-score comparison above.

| Split | Favored cheaper | Displayed ties | Favored costlier | Costlier share |
| --- | ---: | ---: | ---: | ---: |
| 60/40 | 93,398 | 2,784 | 24,272 | 20.15% |
| 65/35 | 93,430 | 2,360 | 24,664 | 20.48% |
| 70/30 | 92,494 | 2,585 | 25,375 | 21.07% |
| 75/25 | 91,137 | 3,955 | 25,362 | 21.06% |
| 80/20 | 90,894 | 2,952 | 26,608 | 22.09% |

60/40 produced the fewest outright reversals. At the top of the ranking it sometimes overvalued following an original plan after time was lost. In [48 fleets with fixed job lengths](capacity.json), that issue was concentrated in the 75-minute window. In [96 fleets with varying lengths](variable.json), all four challengers reduced equal-tie excess relative to 80/20. Performance depends on the mix of work.

**No weight split makes the score a dispatch rule.** For the 6,508 unequal-cost pairs with equal total work, all five splits made 834 errors and left 2,305 ties. For example, in a [separate control](economic.json) a 20-minute critical handoff alone scored 20 for every split. Doing 80 routine minutes and 20 eligible extra minutes instead scored 92–96 even though missing the handoff increased projected penalties by $9,444.44. The scheduler must continue to prioritize shared constraints and fleet cost. Review unexplained critical misses alongside the score and investigate legitimate substitutions.

## What the shift records show

Three six-shift simulations each involved 50 aircraft. The [replay](shifts.py) matched stored results for 558 team-shifts including 271 with a grade and 287 neutral. Each alternative changed only two displayed grades numerically. Both came from a deliberately stressed run with pull-ahead work. One crossed a letter boundary. All rates below use the same facts.

| Production team PROD-01 | 60/40 | 65/35 | 70/30 | 75/25 | 80/20 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Oct 26, 240 critical minutes skipped and 20 extra minutes earned | 59.3 | 59.5 | 59.6 | 59.8 | 60.0 |
| Oct 27, 80 critical minutes skipped and 40 extra minutes earned | 87.3 | 87.7 | 88.0 | 88.3 | 88.7 |

The baseline had 89 scored shifts, the stress case without pull-ahead had 91 and the case with pull-ahead had 91. No production team with credited extra work lacked a deliberate critical skip in this sample. A QA shift already at full credit stayed at 100. The six-shift pooled QA result in both stress arms ranged from 74.9 to 75.3 because the rollup pools before capping. The available history is too sparse to select weights for actual personnel reviews.

## Limits and reproduction

The [capacity study](capacity.py) samples 144 synthetic fleets with new customer/model selections and post-inspection durations. The first 48 use the original six job lengths. The other 96 vary durations from 10 to 60 in five-minute steps with backup windows adjusted accordingly. The 5,011 initially feasible alternatives have independently checked assignment certificates. Each fleet’s least-cost plan at 100 minutes is frozen, preferring more completed minutes then stable job order for a cost tie. For each shorter window we compare all remaining feasible subsets, using the original denominator. The same case can contribute to several windows and pairs. These correlated comparisons are sensitivity tests of a small choice set embedded in a fleet. They are not independent shift observations or a full-density reschedule. None of these experiments is part of a production planning cycle.

A [second control](economic.py) reproduced the original 80/20 results in 128 smaller contexts and one 50-aircraft example. With 60/40 the costlier choice won 1,494 rather than 1,569 of 9,022 comparisons in the smaller cases, and 143 rather than 147 of 761 in the 50-aircraft case. This helps explain why focusing only on pair counts favors 60/40.

From the application directory in the verification environment, run

```sh
python -B -m evidence.30.weights_next.economic > /tmp/focus-economic.json
python -B -m evidence.30.weights_next.capacity > /tmp/focus-fixed.json
python -B -m evidence.30.weights_next.capacity --variable > /tmp/focus-variable.json
cmp /tmp/focus-fixed.json evidence/30/weights_next/capacity.json
cmp /tmp/focus-variable.json evidence/30/weights_next/variable.json
python -B -m evidence.30.weights_next.summary > /tmp/focus-weight-summary.json
python -B -m evidence.30.grade_examples.build
python -m pytest -q evidence/30/weights_next evidence/30/grade_examples
```

To retest the simulation against on-disk history, follow the [baseline](../horizon/SHIFTS.md#reproduce) and [two stress arms](../points_next/BACKFILL.md#reproduce). Set `baseline` to the baseline output directory and `work` to the parent of both stress arms.

```sh
python -B -m evidence.30.weights_next.shifts "$baseline" "$work/NONE" "$work/IN_SEQUENCE" > /tmp/focus-shifts.json
cmp /tmp/focus-shifts.json evidence/30/weights_next/shifts.json
```
