# How should two teams share one fleet result?

**Use one cost-first formula at the scope being reviewed.** Score the verified combination of work. Give the jobs shares of that result for explanation. A team's share can increase while the fleet does worse. It should never determine the team's grade, leaderboard position or next assignment.

[Download the offline comparison](joint.html) · [Desktop](joint-1280.png) · [Mobile](joint-375.png) · [All outcomes](joint.json) · [Score formula](DECISION.md#calculation)

This is an offline synthetic experiment. Open the downloaded HTML in a browser that permits local pages. All 30 results are embedded. No connection, queries or scheduler runs are needed. Stored demonstration scores, dispatch decisions and league rules are unchanged.

## Try one substitution

Choose **Original plan**. Team 1 finishes A and B. Team 2 finishes D. Change only Team 2 to E, then switch Team 1 from A and B to A and C.

| Team 1 | Team 2 | Fleet penalty above plan | Joint points | Team 1 review | Team 2 review |
| --- | --- | ---: | ---: | ---: | ---: |
| AB | D | $0.00 | 100.0 | 100.0 | 100.0 |
| AC | D | $2,257.52 | 96.9 | 90.6 | 100.0 |
| AB | E | $9,105.04 | 81.9 | Review | 27.8 |
| AC | E | $7,212.72 | 87.6 | Review | 27.8 |

With D complete, substituting C for B adds $2,257.52. With E complete, the same substitution **reduces** conditional fleet cost by $1,892.32. The shared inspection calendar changes both teams' opportunities. Team 1's frozen comparison no longer agrees with the planner. Preserve the original goal and flag it for review. Do not retroactively reward an unapproved switch or charge a team for the other team's choices.

Adding the cost of each switch in isolation gives $11,362.55. Pricing AC and E together gives $7,212.72. The difference is **$4,149.84** before rounding. Across 30 outcomes the separate method overstated 12, understated eight and matched ten. In the opposite direction, B and E together cost $31,577.90 above plan, $3,680.47 more than the independent estimate. These estimates use exact fractional cents and round once at display. They are conditional forecasts, with no claim about realized losses.

## Three checks on the same formula

1. **Fleet result.** Select one accepted, bounded decision window. Price every feasible combination under the same higher-priority constraints. Use the [cost ranges and 80/20 execution rule](DECISION.md#calculation) on the joint table. Verified minutes break economic ties. Counts of jobs, time clocked, raw slack and stand-alone dollar credits add no separate points. The first screen shows the joint result once.
2. **Job explanation.** Average each completed job's incremental points across every order of completed work. Apply the same allocation separately to the exact change in fleet cents from doing nothing. The totals reconcile to the joint result. For AC and E, A contributes 40.7, C contributes 33.5 and E contributes 13.4 points. Assign display tenths by the largest remaining fractions, with job ID as the tie break. The full plan always earns 100 here. Its job shares sum to 100 even though both teams met their full obligations.
3. **Team evaluation.** Apply the same formula to each team's choices with other teams at their frozen obligations. Recheck the ordering while holding the others at their observed choices. Retain the original value only when that team's plan is still best or tied for best and its actual choice remains correctly ordered against every differently priced option. Withhold on a reversal or a tied score for unequal cost. This is a consistency test. It cannot establish what the team knew or controlled at the time. A neutral obligation has no grade. Never add these percentages or their separate dollar estimates.

The [explanation](../../../tools/scoring_lab/joint.py) also accounts for the gap to the plan. Fix the work completed as assigned. From that common point, value the missed planned work and separately value eligible substitutes. Allocate each set by average marginal effect. Gross missed opportunity less recovered value equals the shortfall in points and in cents. This only compares feasible subsets of the actual work or the plan. Their union can exceed capacity. Recovery is already in earned points. A signed difference is descriptive and carries no attribution of fault.

## What the tests exposed

- Among the 435 pairs of joint outcomes, 423 had different conditional costs. The execution component alone favored the costlier outcome **81 times** and tied nine. The joint score favored the cheaper outcome 423 times, including after display rounding. Its order follows directly from the formula. This checks implementation on the fixture, without establishing predictive accuracy.
- **Never grade on allocated shares.** When Team 2 completed D, changing Team 1 from B to C increased Team 1's share from 29.57 to 31.89 points while adding $1,509.11 of fleet penalty. The joint score fell from 66.1 to 62.0. Team 1's own reviewed score fell from 48.1 to 30.3. A job's share depends on the rest of the completed work.
- Of 60 team evaluations, 44 retained their original points. Twelve had a cheaper alternative to the team's original plan and four had a changed ordering. Of 123 unequal-cost pairs where only one team changed work, 75 could be compared after review and all 75 favored the cheaper choice. Forty-eight pairs involved a withheld result. Reporting that coverage matters.
- [Independent tests](test_joint_guards.py) enumerate permutations and exercise complementary jobs, substitutes, a zero economic contribution, flat prices, changed ownership, excusal, duplicates and unknown costs. [The browser check](joint-browser.json) loaded the verified HTML into offline Chromium and compared every choice at seven viewport widths. Direct local-file navigation was blocked by the browser environment.

## Scope and limits

The [two-team fixture](team_slots.py) reuses the [50-aircraft rate table and QA calendar](SLOTS.md), including 44 other aircraft, protected slots, fixed backup work and the CS744 grace period. Each team has one independent 60-minute mechanic budget in the first 100 minutes. The handoff remains at minute 100. Team 1 owns A, B, C and Team 2 owns D, E, F. Their six and five feasible choices give 30 combinations. The [audit](test_team_slots.py) independently verifies all 1,500 inspection assignments against feasible lower bounds. The optimality evidence applies only to these inspection problems.

Only use this study with independently feasible team menus, known prices and unambiguous frozen ownership. At most ten independent bundles can enter the explanation. If a mechanic or tool can move between teams, the menu may change with the other team's choice. Obtain an independently checked joint comparison before attempting grades. Neither this example nor a Boolean certification flag proves that a real worksite satisfies these assumptions. Approved blockers that remove options retain the original point boundaries. Changed dates, options, unconfirmed work or disputed responsibility require new evidence. The existing score remains the only stored demonstration. See the follow-ups on [sharing a qualified mechanic](LOAN.md) and [pooling independent delivery groups](PERIOD.md). Overlapping shift forecasts and supervisor validation remain open.

From the application directory, reproduce the evidence in the project environment with

```sh
python -m evidence.30.points_next.joint_study > /tmp/joint.json
cmp /tmp/joint.json evidence/30/points_next/joint.json
python -m evidence.30.points_next.preview
python -m pytest -q evidence/30/points_next
python -m evidence.30.points_next.browser
```
