# Does the same phase keep its priority across shifts?

**Keep the original priority with each issued goal.** In the 50-aircraft baseline, free slack changed in 69 of the 103 repeat appearances with a measured handoff on both plans. A lookup using the latest tier would mislabel 29 earlier units across 20 team-shifts. The current demonstration score would give no warning.

On October 26, line **1206**, job **B-10-00003**, team **PROD-03** had 431 minutes of free slack in shift 1. Its executable plan classified the work phase as PLAN. The team missed it with approved relief. Shift 3 issued that same phase as MUST with zero minutes of slack. The team earned credit in shift 3. The [record](receipt.json) shows the distinct plan, goal, unit and assignment identities. The shift 1 and shift 3 team scores of 87.5 and 80.0 cover all the team's obligations.

## Six shifts on two synthetic floors

Both runs used 50 aircraft at reduced task density. The [stress case](../points_next/BACKFILL.md) enabled pull-ahead work and deliberate skipping. The audit follows each line, job ID and phase ID in shift-start order. It compares one final segment per issued phase to its next appearance, even when intervening shifts omit it. Three appearances produce two comparisons. A repeat appearance alone does not establish a missed job.

| Observation | Baseline | Stress |
| --- | ---: | ---: |
| Frozen earning units | 497 | 517 |
| Final phase appearances | 452 | 474 |
| Distinct phases appearing multiple times / all distinct phases | 101 / 320 | 130 / 281 |
| Comparisons between successive appearances | 132 | 193 |
| Slack changed / measured on both plans | 69 / 103 | 93 / 146 |
| Measured on just one plan / neither plan | 21 / 8 | 26 / 21 |
| Entered MUST / left MUST | 17 / 3 | 10 / 18 |
| Both measured slack and MUST status changed | 8 | 10 |
| MUST status changed after a miss / all repeats after misses | 15 / 86 | 25 / 150 |

[Free slack](../points_next/SLACK.md) uses the first planned start of each cross-team finish-to-start successor within the 24-hour horizon, minus lag and the predecessor's last planned finish. The earliest required finish controls. Unavailable slack stays unmeasured. [MUST](../../../focus/valuation/priority.py) also accounts for protected commitments, other relationships and same-team dependencies. Slack alone cannot establish the cause of a tier change, responsibility for a miss or fleet cost.

## What would a historical lookup get wrong?

The audit also substituted the last observed tier for each earlier final segment in memory. That would change 29 baseline and 46 stress labels, including 21 and 40 switches in MUST status. A similar substitution of the last measured or unavailable slack would alter 70 and 83 numeric values and change availability on 18 and 36 more. This compares each earlier appearance with the last one, so the counts differ from the successive comparisons above.

The [demonstration formula](../../../focus/performance/score.py) gives 80% to attainment and 20% to adherence, with the existing sequence charge. Tier and free slack carry no direct weight. We reconciled the stored inputs, status and rounded result for each of 186 team-shifts per run. Baseline had 89 demonstration scores and 97 neutral results. Stress had 91 scores and 95 neutral results. Replacing the historical tiers and, separately, reversing every unit's MUST status left all exact results and statuses unchanged. No plan, grade, policy or recognition record changed.

## Verification and reproduction

The [read-only driver](audit.py) checks the prior [six-cut audit](../horizon/SHIFTS.md), [baseline score replay](../points_next/paired.json), both [handoff captures](../points_next/slack.json) and the stress design, decisions and memberships. It rebuilds ordered membership hashes, exact planned effort and unit IDs from executable assignments, checks the segment, team and line, and verifies successor starts on that same plan. The original and independently repeated simulations produced identical audit summaries. The evidence covers synthetic SQLite simulations only.

Use the existing study directory containing `baseline/` and `pull_stress/` as `$work`. To create it from scratch, run the first two commands. The remaining commands replay saved evidence without scheduling.

```sh
work=$(mktemp -d)
python -m evidence.30.points_next.slack --work "$work" > "$work/slack.json"
python -m evidence.30.binding_next.audit "$work" > "$work/binding.json"
cmp "$work/binding.json" evidence/30/binding_next/receipt.json
python -m pytest -q evidence/30/binding_next
```
