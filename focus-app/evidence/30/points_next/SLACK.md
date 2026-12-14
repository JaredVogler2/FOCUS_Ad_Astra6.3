# Does free slack identify handoffs at risk?

**Use slack to prioritize checking a handoff. Keep an independent review of why it was missed.** In two six-shift synthetic studies, phases with at most an hour of slack accounted for 93.8% and 89.0% of the same-shift cross-team waiting person-minutes classified as team delays. Over half of those team-delay minutes across all slack bands were associated with approved excusals. A wait record alone cannot establish a crew's responsibility or the cost of a delivery delay.

## What the team could know before the shift

The [study](slack.py) captures each accepted executable schedule before simulating the floor. For each final phase segment, it walks hard finish-to-start dependencies on the same aircraft, including paths through release nodes. It finds the earliest required finish across scheduled successors owned by other teams that start less than 24 hours after the planned finish. It includes protected commitments. It never uses the later forecast or a revised schedule to set the original priority.

```
required finish = earliest of (successor's first scheduled start − cumulative lag)
free slack      = required finish − predecessor's last scheduled finish
```

Finishing exactly at the required instant protects the start. Times are elapsed minutes. A phase with several successors appears once. Missing graph evidence stays unknown. A missing scheduled successor has no measured slack. This measure omits same-team dependencies, shared-resource conflicts without a dependency link and the remaining path to delivery. A very small buffer can matter for the next crew while leaving plenty of time to ship.

## Observations

The [baseline](../horizon/SHIFTS.md) and [deliberate skipping with pull-ahead](BACKFILL.md) used the same seed and reduced workload for 50 aircraft. The second case stresses behavior and changes pull-ahead settings. It is a sensitivity check. Both had 244 phase occurrences with a cross-team successor scheduled **within that shift**. Each wait had to match the predecessor team, shift, blocking phase and a linked successor phase. The table counts phase occurrences with at least one recorded TEAM wait and sums the associated waiting person-minutes.

| Frozen free slack | Baseline phases with waits / eligible | Baseline minutes | Stress phases with waits / eligible | Stress minutes |
| --- | ---: | ---: | ---: | ---: |
| Zero | 104 / 167 | 2,379 | 102 / 160 | 3,123 |
| 1–60 min | 9 / 35 | 355 | 14 / 39 | 458 |
| 61–419 min | 6 / 42 | 180 | 13 / 45 | 441 |
| Total | 119 / 244 | 2,914 | 129 / 244 | 4,022 |

No phase with at least 420 minutes of free slack had a same-shift successor in these samples. Later shifts have new plans. This comparison cannot establish whether a larger buffer prevents disruption next shift. The [archive](slack.json) also includes later handoffs, already completed phases and phases without a scheduled handoff. The 497 and 517 earning units yielded 452 and 474 final phase occurrences respectively. A phase can recur on later plans. Counts of wait minutes can overlap and include workers able to do other tasks.

| Disposition of the blocking phase | Baseline TEAM minutes | Stress TEAM minutes |
| --- | ---: | ---: |
| Approved miss | 1,481 | 2,190 |
| Unexcused miss | 1,040 | 1,589 |
| Earned after the required finish | 393 | 243 |
| Already done or earned by the required finish | 0 | 0 |

The simulation records the immediate blocker separately from the later review. Even an approved miss can propagate waits recorded as TEAM. The EXTERNAL classification added 96 and 23 minutes, excluded above. In the baseline, nine earned phases with recorded waits were on team-shifts scoring 100. Two unexcused misses within 60 minutes of free slack were on team-shifts scoring at least 90. The demonstration formula credits verified execution by the shift deadline. A missed handoff and deliberate displacement are different findings.

Use this signal to select cases for fleet-wide resource and cost comparisons under the same constraints. Inspect approved blockers, available qualified alternatives and actual work sequence before attributing a miss. These readings cannot set a production weight or convert job priority into dollars. No grade, recognition award or schedule changed.

## Reproduction

From the application directory with the project environment active, generate fresh runs in separate subdirectories of an empty directory. The [audit](../horizon/shifts.py) checks both sets of 12 plans and frozen goals. The baseline must match its full reference study. The stress study must match its registered design, decisions and goal memberships. Two independent generations of both studies produced byte-identical captures and summaries.

```sh
work=$(mktemp -d)
python -m evidence.30.points_next.slack --work "$work" > "$work/result.json"
cmp "$work/result.json" evidence/30/points_next/slack.json
python -m evidence.30.points_next.slack --work "$work" --replay > "$work/replay.json"
cmp "$work/result.json" "$work/replay.json"
python -m pytest -q evidence/30/points_next/test_slack.py
```
