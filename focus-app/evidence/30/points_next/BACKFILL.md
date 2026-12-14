# Does productive pull-ahead hide missed critical work?

**Keep the substitution check as a review flag.** In this synthetic stress test, production gained 40 verified standard person-minutes across six shifts. A segment worth 20 minutes moved earlier and then showed as a missed critical unit on the next shift. A critical shortfall and extra work together cannot establish why the team missed a job. The [audit](backfill.py) changes no plan, policy or grade.

## What changed

Both runs used the same seed, 50 aircraft at reduced density (16 baseline jobs and 10 repairs each), CS722 at position 2 and six pre-shift cuts. All 30 production teams were directed to skip whole units, taking MUST first until reaching a target of 15% of each frozen goal. Whole units can overshoot the target. The simulator marked 101 deliberate production skips totaling 5,699 of 23,334 standard person-minutes (24.4%), including 77 MUST units worth 4,087 minutes. The skipped units matched exactly across runs.

Only the production backfill setting changed. One arm forbade pulling work ahead. The other attempted eligible in-sequence first segments from the next 24 hours, with no minimum idle threshold. QA retained the same floor behavior in both.

| Production measure | No pull | In-sequence pull |
| --- | ---: | ---: |
| Expected after relief, standard person-minutes | 17,745 | 17,745 |
| Planned earned | 10,285 | 10,265 |
| Eligible extra earned | 0 | 60 |
| Observed person-minutes on extra work | 0 | 58 |
| Pooled current demonstration score | 58.0 | 58.1 |

## Compare the scoring rules on the same work

The two affected shifts belonged to one production team. Of 180 production team-shifts, 85 had demonstration scores and 95 were neutral. The last two columns compare rules on exactly the same outcomes in the pull-ahead arm.

| Shift | Extra earned | Unexcused MUST shortfall | Deliberate MUST skips | Current without pull | Current with pull | Proposed with pull |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Oct 26, shift 3 | 20 | 240 | 240 | 57.1 | 60.0 | 59.2 |
| Oct 27, shift 1 | 40 | 100 | 80 | 86.7 | 88.7 | 87.3 |

The [SP-B3 proposal](../../../../docs/reference/15_SCORING_POLICY_DECISION.md) tested here uses 0.30. For each team-shift, the lab subtracts 50 times the smaller of eligible extra and unexcused MUST shortfall, divided by planned minutes **before** relief. This comparison never matches different teams or shifts. QA had 25 eligible extra minutes in both runs with no MUST shortfall that shift. Its six scores stayed unchanged, with 75.3 pooled under the current rule.

The Oct 26 pull earned the first segment of a phase on line 1210. Under the [credit-window rule](../../../../docs/reference/08_SCORING_AND_PERFORMANCE.md), early partial progress earns once and does not relieve the later obligation as a completed phase would. The simulator marked that segment missed on Oct 27 with reason `COMPLETION_CREDITED_ELSEWHERE_OR_LATE`. This was the only changed disposition among 517 frozen units. It explains 20 of the 100 MUST minutes on Oct 27. The 80 deliberately skipped minutes already exceeded the 40 extra minutes, so this timing effect did not increase the proposed deduction here.

Both runs passed independent validation and matched all 12 decision digests, frozen memberships and known aircraft finishes. Cross-team waits totaled 4,022 team-attributed and 23 external person-minutes in each run. Wait records can overlap. Only the first cut had all 50 finishes priced. The other five fleet totals remain unknown. These data cannot establish avoided cost, lost capacity or the best scoring weight.

## Reproduce

From the app root in the project environment, use a fresh temporary directory. Omit `--generate` to audit existing run directories read-only. Two independently generated pairs produced byte-identical [summaries](backfill.json).

```sh
work=$(mktemp -d)
python -m evidence.30.points_next.backfill --generate "$work/NONE" "$work/IN_SEQUENCE" > "$work/backfill.json"
cmp "$work/backfill.json" evidence/30/points_next/backfill.json
python -m pytest -q evidence/30/points_next tests/unit/test_points_lab.py
```
