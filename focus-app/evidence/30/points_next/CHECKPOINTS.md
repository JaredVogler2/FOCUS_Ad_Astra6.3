# When 20 minutes on an unfinished job protect a delivery

**Count a verified milestone once on its original job.** Give the team one result for its combined work. Use the [same economic score](DECISION.md#calculation) to explain how much each job contributed, including any usable partial progress. Clock time, repeated reports, a low slack value or a work order closure do not on their own establish value.

[Try the offline comparison](checkpoints.html) · [Study](checkpoints.py) · [145 outcomes and optimality certificates](checkpoints.json) · [Independent checks](test_checkpoints.py) · [Original shared inspector calendar and prices](slots.json)

## Same effort, different use of shared inspection time

Consider a 100-minute window with one mechanic. Both alternatives below finish A and D. Each achieves 40 planned and 60 eligible off-plan standard minutes. Both receive 88.0 for verified execution alone. The frozen plan is A, B, C and F.

| Remaining 20 minutes used for | Extra forecast penalty across 50 aircraft | Candidate score | Candidate if only closed jobs counted |
| --- | ---: | ---: | ---: |
| Reach the midpoint of B | $16,233.11 | **69.6** | 68.2 |
| Complete F and reach the first checkpoint of C | $16,931.01 | 68.7 | **68.4** |

Each alternative leaves unfinished work. B's reserved start is minute 540. With 20 of 40 standard minutes already complete, B can finish at minute 560 and take an inspection starting exactly then. In the second alternative B finishes at 580 and takes the slot at minute 600. Giving the crew credit only for closed jobs favors the costlier alternative. The projected difference is $697.90. The assessment uses every line's outcome, including any other aircraft that switches slots.

The first result divides into about 38.40 points for A, 1.93 for B and 29.23 for D before display rounding. Those shares vary with the rest of the work. Compute them by averaging marginal changes over every possible order of reviewing the **jobs**, keeping all verified progress on a job together. All exact shares add to one score. Splitting B into more reports cannot create another contribution. These shares are unsuitable as dispatch priorities, personal grades or piece rates.

## What changed across the whole experiment

Of 145 feasible choices, 105 contained partial work. Compared with leaving all partial work untouched and keeping the same completed jobs, 49 reduced conditional fleet cost and 56 left it unchanged. With an unchanged price, the execution component still recognizes useful work. One complete certified matching per choice produced 32 distinct prices. The complete plan was the only choice worth 100.

| Method | Costlier choice wins among 10,083 unequal-cost pairs | Ties |
| --- | ---: | ---: |
| Execution alone | 2,449 | 233 |
| Apply the same economic score after erasing partial progress | 89 | 159 |
| Use verified checkpoints and the resulting fleet costs | 0 | 0 |

Among 352 mixed-progress comparisons at equal total effort with unequal prices and unequal planned minutes, 65 favored fewer planned minutes. That is a [tradeoff with strict adherence](DECISION.md). Use only reviewed eligible substitutes. A cheaper outcome after an unapproved switch does not establish that the switch was justified. Nine equal-price comparisons tied on display despite distinct execution values. Compare exact values before rounding.

The score's price intervals preserve economic order by design. All comparisons use the same frozen price intervals, including the closed-job control. They overlap and do not measure a production error rate. For a common price the execution rule uses 80% verified output and 20% plan adherence, each capped at 100%. The test independently reconstructs allowed states, prices and matching bounds. Reversing and tripling the verified milestone records for every outcome left the earned work unchanged. Direct permutations of job evidence confirmed every exact share.

## Assumptions and limits

The [fixed QA experiment](SLOTS.md) supplies all rates, deadlines, protected reservations and 44 background lines. The mechanic can safely stop B at minute 20 of 40, C at 10 of 30 and D at 30 of 60. The other three jobs require completion. Each minute of verified progress here removes exactly one minute of later mechanic demand. The remaining work can resume at its reserved start without extra setup. Unused backup time stays protected. Inspection of unfinished work still requires its final completion and all other readiness conditions. The study prices each delivery once by the minute after the two local days following planned CS744 unload.

These are specified cumulative checkpoints on one shift across six aircraft lines. Only closed, reconciled verifications from that cut may enter. Scope the evidence upstream to the accepted plan and subtract any pre-shift progress before counting a change. Repeated reports can arrive out of order. A disputed milestone, rollback, correction, change in safe stopping rules, or unknown remaining work requires reconciliation before scoring. No general conversion from hours clocked or percent-complete estimates is assumed. A separate [frozen plan probe](../../../tests/integration/test_pipeline_sql.py) checks why publishing a plan and forecast alone cannot certify alternative prices.

This is an offline synthetic study. It does not enumerate the fleet backlog, issue an assignment, change the D-27 demonstration, or claim a realized saving. The independent bound applies to this shared inspection model. Use slack to [flag handoffs for review](SLACK.md), check reviewed external blockers and protect commitments before comparing alternatives.

```sh
python -m evidence.30.points_next.checkpoints > /tmp/milestones.json
cmp /tmp/milestones.json evidence/30/points_next/checkpoints.json
python -m pytest -q evidence/30/points_next/test_checkpoints.py
```
