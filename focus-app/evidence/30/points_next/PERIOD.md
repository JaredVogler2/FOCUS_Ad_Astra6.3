# Can a week of good shift scores hide higher fleet cost?

**Yes.** In 715,738 comparisons with different projected delivery costs, an unweighted average of two economic scores favored the costlier history 11,323 times. Weighting by expected standard minutes made that problem more frequent. For disjoint delivery groups, using the same formula once across the entire period preserved the exact economic order in every comparison.

[Evidence](period.json) · [Study](period_study.py) · [Comparison code](../../../tools/scoring_lab/period.py) · [Tests](test_period.py)

## A reversal worth $6,055.76 in projected penalties

| Verified jobs for first group | Verified jobs for second group | Extra projected cost | Simple average | Average weighted by expected minutes | Pooled points |
| --- | --- | ---: | ---: | ---: | ---: |
| B | E | $81,686.43 | 17.918 | 17.145 | **22.5** |
| F | C and F | $87,742.19 | 17.939 | 19.500 | **17.3** |

This was the largest cost difference among pairs that both averaging methods reversed. Each group has its own aircraft, mechanic availability, QA calendar and reserved later work. The two F jobs refer to different aircraft. Prices are relative to completing both accepted plans. No costs are incurred twice. The individual scores use different ranges of avoidable cost. Averaging them treats one point as equally valuable across both groups.

## Method and controls

The experiment combines 40 [single-team choices](SLOTS.md) and 30 [two-team choices](JOINT.md). It treats these as independent copies in separate windows with distinct aircraft identifiers. Each copies the 50 rate assignments, relative time offsets and models from its original problem. Neither competes for the other's capacity. The first has 100 expected standard minutes and the second has 120. This is an artificial independence assumption. It does not hold merely because shifts have different dates.

1. Require every expected window exactly once and disjoint delivery identifiers. Refuse an uncertified partition, missing obligations, inconsistent policies or unavailable outcomes. The caller must also establish that the window choices cannot affect each other through future work or shared resources. An independence flag alone supplies no proof.
2. Combine the reachable exact prices, removing duplicate totals as each group joins. The 1,200 work histories have 228 distinct prices. Build [the original point intervals](DECISION.md#calculation) from these prices. Keep those intervals fixed when a reviewed excusal only removes options.
3. Add expected, verified planned and eligible extra standard minutes separately. Apply the 80/20 execution formula once and place the result in the interval for the combined cost. A fully completed remaining plan can still earn 100. Keep the exact result for comparisons and round only the final display.

| Method | Costlier history wins | Unequal costs tied |
| --- | ---: | ---: |
| Average of exact window points | 11,323 | 1 |
| Average weighted by expected minutes | 23,203 | 0 |
| Execution alone, pooled | 137,452 | 10,750 |
| One economic score, pooled | **0** | **0** |
| Same score displayed to tenths | 0 | 53 |

There were another 3,662 equal-cost pairs. Within those pairs no execution preference reversed. Directly expanding all 1,200 menus gave identical exact points, intervals and cost differences for every history. The lack of reversals follows from the score's construction. The experiment checks arithmetic and incentives. It cannot determine whether the assumed prices or future workloads are realistic.

[When the same aircraft return](RECURRING.md), a separate joint reconstruction is possible for the bounded two-shift fixture. It prices each delivery once. The independent group calculation continues to reject overlapping delivery IDs.

## Repeat exposure, memory and policy

Do not add today's and tomorrow's estimated delay for the same delivery. The second forecast can include the same delay. Even when the ranking inside each window survives repricing, the period ranking can reverse. For example, increasing the price of missing the first window from one unit to three reverses its priority against a second miss costing two. The period calculation requires explicit confirmation that assumptions remain unchanged. Withhold the economic comparison until a joint reconstruction can account for shared obligations and capacity once. A period with missing evidence also stays ungraded. This prototype handles only fully certified, independent windows with non-neutral obligations.

A test with 90 independent groups, four alternatives each, collapsed to 181 prices even though the histories numbered 4 to the 90th power. Other groups can still grow exponentially. The offline implementation stops at 4,096 price levels or 65,536 candidate additions. Tests exercise both stops. Sorting by number of price levels, cost spread and window identifier before combining them keeps the resource check independent of arrival order. A 22-window test with 2,997 reachable prices passed in both directions. These are experimental resource bounds. The study does not establish full quarter performance. The operational D-27 demonstration already pools its own components for date ranges. Neither shift records nor dashboard grades changed.

Reproduce with the following commands from the project directory.

```sh
python -m evidence.30.points_next.period_study > /tmp/period.json
cmp /tmp/period.json evidence/30/points_next/period.json
python -m pytest -q evidence/30/points_next/test_period.py
```
