# One shift grade from 364,138 event records

**The scheduler ran zero times during grading.** With 7,500 earning units on each of 50 aircraft, the median time from typed events and frozen goals to 30 team scores and one pooled score fell from **26.730 to 17.145 seconds**. Each version produced exactly the same evidence and results in all three comparisons. Reopening a job removed its credit. Another aircraft completing the same job number could never restore that credit.

[Replay code](replay.py) · [Six measurements](pairs.json) · [Independent checks](test_credit_volume.py) · [Scoring already resolved facts](../points_next/SCALE.md) · [Quarterly SQL queries](../grade_sql/README.md)

## What the shift needs

One pre-shift schedule establishes the goal of record. The evaluator matches source revisions to work on the correct aircraft, applies the credit window and verifies review decisions. Each phase with no event remains available for assessing missed work. Verified partial completions still use segment tracking. Cross-shift work still uses the regular and overtime windows. An unknown disposition or missing coverage can withhold the score.

The application now builds each team's facts once, indexing the units covered by a claim and updating only approved misses. The matching step visits phases with events, including job-level records that apply to multiple phases. With just one eligible goal and one verified final completion, it checks the same window and amendment effective times directly. Competing goals and partial progress retain the full arbitration logic. [The score formula](../../../focus/performance/score.py) stayed unchanged.

## Stress test and result

This deliberately puts 375,000 earning units into a single scoring window to stress replay. It makes no claim that these units were physically scheduled or could be completed in eight hours. Each unit represents 7.5 standard person-minutes. The same baseline numbers recur on all 50 aircraft. Every eleventh unit has a reviewed synthetic late-part excuse. Of the rest, every seventeenth was reopened and every remaining 101st had its completion superseded by a start. The test used one multi-unit claim per team, no extra work and no sequence penalty.

All six runs found **317,680 earned, 34,091 excused and 23,229 missed**. With no extras, output and adherence were both 317,680 divided by 340,909. The pooled demonstration grade was **93.2 / 100**. The driver checks each component against an independent count and records separate hashes for unit evidence and for components, diagnostics and scores. A smaller automated case also checks each event and unit ID with the input order reversed.

| Wall time in seconds | Previous | Revised |
| --- | ---: | ---: |
| First run | 23.480 | 16.691 |
| Concurrent pair, CPUs 1 and 2 | 29.956 | 22.695 |
| Concurrent pair, CPUs 2 and 1 | 26.730 | 17.145 |
| **Median total** | **26.730** | **17.145** |
| Median event resolution and credit | 15.292 | 11.996 |
| Median fact preparation and review | 9.444 | 3.461 |
| Median diagnostics and scoring | 1.716 | 1.687 |

Medians by step need not add to the median total. Peak process memory including fixture generation and post-run checks rose from 1,198,644 to 1,206,228 KiB, about 1.15 GiB. The first pair ran separately. Other work shared the host, including a pilot of the review change during the first baseline and disposable SQL tests during the concurrent pairs. The [review-only pilot](review-only.json) took 17.111 s and matched both hashes. Three observations demonstrate feasibility on this synthetic input with limited precision.

**Scope.** Timings start after creating typed in-memory goals and events and stop at pooled scoring. They exclude fixture generation, source retrieval, validating the published plan, membership and snapshot loading, additional history, durable writes, audit hashing, scheduling and display. Input reconstruction can still dominate. The evaluator can replay history and does not yet persist the [changed-fact prototype](../points_next/SCALE.md). No grade estimates avoided penalties. [Shared inspections](../points_next/CHECKPOINTS.md) show why fixed points cannot price every possible combination.

## Reproduce

From the application directory, use the locked Python 3.12 environment and an existing checkout with the baseline revision available. Each invocation starts a fresh process. Run the second and third pairs concurrently with the CPU order reversed on Linux to compare shared-host variation.

```bash
set -euo pipefail
baseline=$(mktemp -d)
git archive 4a3793ea48a036dcb51fcd74d632d48b88ca60a2 focus | tar -x -C "$baseline"
export PYTHONHASHSEED=42
PYTHONPATH="$baseline" python -B -P evidence/30/credit_next/replay.py 375000
PYTHONPATH="$PWD" python -B -P evidence/30/credit_next/replay.py 375000
python -m pytest -q evidence/30/credit_next
```
