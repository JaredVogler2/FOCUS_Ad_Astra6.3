# Can we score 5,000 to 7,500 jobs per aircraft?

**Yes for the frozen plan. No exhaustive search is needed to assess its execution.** For 50 aircraft with 7,500 synthetic earning units each, a full pass took a median **2.108 seconds** and recalculating after 3,713 corrected facts took **0.171 seconds**. These are in-memory scoring measurements. Computing the cost of all the schedules that might have happened is a different problem. One aircraft with 5,000 binary decisions already has a 1,506-digit count of possible subsets before constraints. A shared workforce means aircraft cannot generally be priced independently.

**What if the dispositions have to be computed first?** The [typed event replay](../credit_next/README.md) included revisions, reopened work, verified credits and late-part approvals. For 375,000 frozen earning units the updated evaluator took a median **17.145 seconds** in memory. The 2.108-second measurement above starts with dispositions already resolved. These intervals overlap and must not be added together. Neither includes SQL history loading, publishing, scheduling or display.

[Measurements](scale_score.jsonl) · [Workload](scale_score.py) · [Checks](test_scale_score.py) · [Direct economic comparison](three_prices.json) · [Explore verified milestones](checkpoints.html)

## What runs when

1. **Once before the shift**, do the ordinary fleet planning cycle. Publish the validated executable and conditional plans. Bind the team obligation to the accepted executable plan, snapshot, cut, grading policy, shift, job, phase and segment. Record standard minutes, dependency tier, handoffs and commitments. Every shift gets its own frozen goal of record. A future forecast does not rewrite a past obligation.
2. **During the shift**, collect changes in work, quality releases, receipts, holds and approved relief separately. Resolve revisions and prior credit before counting a fact. Display progress and exceptions. There is no reason to call the fleet scheduler for scoring. An open window, missing coverage or disputed evidence cannot supply a final economic judgment.
3. **At evaluation**, count verified facts for the frozen obligation. Use the [existing team formula](../../../focus/performance/score.py) once. It combines capped output and adherence using 80/20 weights, approved relief, eligible extra work and the sequence charge. Use time-phased evidence and approved checkpoints. Raw time booked and job count earn no independent bonus. The current evaluator reconstructs evidence. The changed-row calculation below is a prototype.
4. **For a longer range**, pool the underlying components of the current reviewed revisions, then score once. Never average grades or add overlapping delivery forecasts. Keep a separate record of assumed versus newly observed constraints. Use slack and missed critical handoffs to identify exceptions for review.
5. **For a disputed substitution**, use bounded offline analysis only if there are comparable feasible alternatives. A changed rate, crew, part date, new defect, commitment or unresolved cause can invalidate a comparison. Link it to the team that can investigate. A lower-cost alternate forecast alone cannot establish responsibility. Preserve historical obligations and withhold unsupported economic points.

The operational policy remains the D-27 demonstration. It rewards execution of the global plan. It cannot guarantee that every partial outcome is ordered by global cost. A team collecting easy extra work can look better while a handoff slips. Do not use job points for dispatch or grade a mechanic on fleet dollars.

## Measured work

Three fresh Linux Python 3.12 processes per size streamed resolved unit facts into the canonical component builder across 30 teams, scored each team, pooled quantities, scored the fleet and hashed the components. The second pass processed one revised disposition per 101 units. A separate full rescan after each correction batch matched all team components and pooled results exactly. The single largest resident set was 16,512 KiB, including the Python runtime. The tests also ran an independent integer calculation of the planned, earned and relieved minutes.

| Simulated facts | Initial pass, median | Changed facts | Refresh, median | Full corrected rescan, median |
| ---: | ---: | ---: | ---: | ---: |
| 3,185 | 22 ms | 32 | 4 ms | 21 ms |
| 250,000 | 1.752 s | 2,476 | 0.161 s | 1.275 s |
| 375,000 | 2.108 s | 3,713 | 0.171 s | 1.887 s |

The smallest size matches the **count** of units in the [11,588-job SQL exercise](../denser_sql/README.md). This timing uses generated dispositions. The other two sizes deliberately charge one earning unit per job across the entire fleet. Real jobs can have several segments or no current obligation. The benchmark includes creating the fact objects, approved misses, already completed work, corrections, scoring and reconciliation hashes. It excludes interpreter startup, SQL, source reconciliation, provenance checks, review, writes and browser display. It models no additions, off-plan events or sequence violations. The lab receives one sorted, reconciled, before-and-after change per affected unit against the original baseline. A duplicate, a stale prior value or an invalid identity requires a rebuild. A durable implementation must check the source revision, cut and scope and append corrections idempotently. The current benchmark is neither an incremental database worker nor an end-to-end shift time.

The full pass uses work proportional to facts plus teams. The refresh uses work proportional to changes plus teams, assuming ordered, reconciled input. Both hold totals per team. A general event store must also retain evidence and indexes. Results are synthetic samples on a shared host and are not service guarantees.

## Testing economic order with only three prices

[Rebooking affected inspection slots](REBOOK.md) matched all 145 independently priced outcomes while fixed slot prices reversed 352 comparisons. This is a reduced matching problem. The test illustrates why fixed job values alone cannot measure fleet impact.

The [alternative calculation](../../../tools/scoring_lab/three_prices.py) uses a frozen goal, one observed outcome and the same work window left idle. Only the six decisions under review change. The remaining 44 lines and all shared reservations stay in scope. The archived [proof](three_prices.py) makes three exact inspection assignments on 50 aircraft, taking 59.5 milliseconds in one observation including scoring. This tests shared QA with fixed backups. It does not time three full FOCUS schedules or assume those prices exist at publication.

Let P, A and I be the exact fleet penalties for the plan, the observed outcome and idle, respectively, counted in integer units of the smallest common money increment. In this fixture that increment is 1/15,840 cent, determined from daily rate denominators and 1,440 minutes. Let E be the reviewed execution score between 0 and 100.

```
points = (200 × (I − A) + E) / (2 × (I − P) + 1)
```

Require the same certified context, P ≤ A ≤ I, and a common grid for every attainable price. Improving cost by one increment adds 200 to the numerator. The largest possible decrease in execution is 100. A cheaper comparable outcome must therefore win. At an equal price execution breaks ties. If all prices coincide, the formula returns E. Do not mix scales, round prices or silently clip a price outside the interval. A test flag by itself cannot certify any operational inputs.

**This is useful as an ordering check, unsuitable as a displayed grade.** The separate exhaustive [checkpoint archive](CHECKPOINTS.md) verified all 10,083 unequal-price pairs. But rounding to tenths hid 330 differences in execution at equal cost, and one incomplete alternative looked like 100.0. It also needs comparable whole-fleet prices for both the observed and idle outcomes, which a normal shift does not automatically produce. The [offline explorer](checkpoints.html) uses the earlier interval method on the 145 certified alternatives. It leaves the recorded demonstration unchanged.

A [frozen-goal audit](../../../tests/integration/test_pipeline_sql.py) checks why the comparison is withheld when a forecast comes from another cut, drops a delivery or lacks certified alternative prices. The next routine shift forecast can show changes in exposure. It cannot stand in for a controlled experiment when circumstances change. Keep these comparisons and any exact attribution of small interacting groups outside the pre-shift deadline.

## Reproduce

From the application directory on Linux with the locked Python environment, run the following. Times vary.

```sh
for pass in 1 2 3; do
  for n in 3185 250000 375000; do
    python -B -m evidence.30.points_next.scale_score "$n"
  done
done > /tmp/focus-scores.jsonl
python -m evidence.30.points_next.three_prices
python -m pytest -q evidence/30/points_next/test_scale_score.py
```
