# Team-shift score calibration

**Use the owner-selected 60% throughput and 40% adherence split in the v2 demonstration.** [A-93](DECISIONS.md#L105) keeps the [historical v1 control](../../fixtures/policies/grading-demo-v1.json) separate from the [current method](PERFORMANCE_GRADING.md). The v2 formula applies its sequence charge once against the original obligation B. Verified relief reduces net required minutes. No official thresholds or rankings follow from these synthetic samples.

## Admission to calibration

[The simulation reader](../../tools/scoring_lab/facts.py) checks the planning source, simulation design, roster, shift calendar, plan history, independent FINAL records, inventories and goal membership in one read transaction. A standalone report accepts either recognized grading revision separately. Registered comparisons remain bound to v1. An invalid or nonrepeatable run cannot be used. The [admission regression](../../evidence/30/floor_admission/README.md) preserves the six failures found during review. The [additional checks](../../evidence/30/floor_integrity/README.md) reconcile execution, relief, capacity, prior assignments and exact delivery records before yielding the first grade. Approved relief requires matching external evidence. Earlier completed work remains distinct. The report can detect inconsistencies among retained facts. It cannot authenticate an arbitrary database or reconstruct every source revision. Real shift observations, private retrospective pairings and supervisor ratings remain unavailable.

## Joint work choices across the fleet

The [new exploratory comparison](../../evidence/30/points_next/DECISION.md) tests one team score and a job breakdown under fixed competing resources. Exact pricing and a frozen scale yielded zero reversals on 9,022 unequal-cost pairs across small synthetic cases and 761 in the shared-QA case with 50 aircraft. This tests ordering by construction. It supplies no calibration of real workers. Among 108 equal-duration one-for-one swaps, two favored an extra over planned work once other jobs were missed. That conflicts with strict substitution preference. A separate [unrestricted replay](../../evidence/30/points_next/RESCUE.md) exposed an optimizer improvement. Withhold that result from grading.

Keep this outside the registered candidates and pilot gates. Resolve extra-work authorization, sequence treatment, sensitivity to the choice set and ownership across teams before any adoption. The [slack study](../../evidence/30/points_next/SLACK.md) and [backfill study](../../evidence/30/points_next/BACKFILL.md) test screening and attribution separately.

## Team points and missed handoffs

The [interactive examples](https://focus-ad-astra.vercel.app/#points) use a fixed 400-minute plan. [Rescoring six simulated shifts](../../evidence/30/points_next/README.md) shows why the examples alone cannot justify adoption. Among 186 team-shifts, 97 had no remaining obligation, and none of the 89 scored observations had eligible extra completions. The proposed 30% credit for substituting other work for a critical miss changed no scores in the observed sample. Frozen MUST minutes were 68.4%, above the 35% pilot criterion. Recheck whether these handoffs are truly binding and protect stops for safety and quality before any pilot.

Separate the 3,010 simulated person-minutes waiting on other teams from the 14,225 verified standard minutes earned. An experimental weighting by aircraft exposure was measurable for only 48 scored team-shifts. Eight displayed results changed. There is no demonstrated effect on delivery or cost avoidance.

## Historical v1 observations

The [scoring rule](../../focus/performance/score.py) compares verified work with the frozen executable goal, accounting for approved additions and relief. In these two v1 samples, attainment carried 80% and plan adherence 20%. The rule deducts the out-of-sequence charge once. Periods pool standard person-minutes before scoring and rounding. Neutral and unknown shifts receive no numeric grade.

| Measure | [Stored demonstration](../../evidence/30/scoring_lab/calibration/calibration.json) | [Two-day simulation](../../evidence/30/scoring_lab/calibration-sim/calibration.json) |
|---|---|---|
| Team-shifts | 3 total, 2 scored, 1 unknown | 42 total, 18 scored, 24 neutral |
| Scores and saturation | 0.0–49.0, neither at 100 | 0.0–100.0, 12 of 18 at 100 (66.7%) |
| Pooled shift scores | Shift 1 unknown due to incomplete coverage | Shifts 1, 2 and 3 scored 81.7, 77.3 and 88.1 respectively, each across 14 records |
| Plans finalized after shift start | 0 of 3 | 0 of 42 |
| Obligated minutes already done before shift | 0% | 90/451 (19.96%) |
| Team-weeks with scores | 2 of 3 | 5 of 7 |

**Extra work.** Six attainment weights from 0.50 through 1.00 in steps of 0.10 produced the same score range and count at 100 within each sample. Both recorded zero possible substitution of credited extra work for unexplained misses, including MUST work. The share of credited extra minutes was undefined because that denominator was zero. These runs cannot distinguish the weights.

**Bands.** The [demo thresholds](../../fixtures/policies/grading-demo-v1.json) of 90/80/70/60 yielded two As, one C, one D and one F across the five scored simulated team-weeks. Testing 98/95/90/80 yielded two As and three Fs. Both stored scores were Fs under either set. Neither sample contained consecutive team-weeks or paired supervisor ratings. Stability and agreement remain unknown.

## Evidence needed for a decision

The [axiom checks](../../evidence/30/scoring_lab/axioms/axioms.json) tested 11 properties on 42 inputs per variant. SC0 and ten others passed. The [reduced ten-aircraft run](../../evidence/30/scoring_lab/reduced-smoke/first.json) and [replay](../../evidence/30/scoring_lab/reduced-smoke/replay.json) produced identical database hashes and nine matching plan decisions. Each covered 117 team-shifts and 156 frozen units. Three behavior checks fell short. [Only SG1 has results](../../evidence/30/scoring_lab/DECISION_REPORT.md). The [50-aircraft, 14-day calibration](../../../prompts/30_SIMULATION_SCALE_PERFORMANCE.md#L335), controlled comparisons and confirmation on a reserved fleet remain open.

For [DEC-23](../../../docs/reference/15_SCORING_POLICY_DECISION.md#L533), test both band sets in a [blinded pilot](../../../docs/reference/16_SCORING_LAB_TESTING_GUIDE.md#L405) over at least four weeks. Collect at least 150 team-week ratings, at least 20 per grade, with scores hidden. Seek at most 5% week-to-week grade changes and at least 90% agreement within one grade before proposing a change.

## Measurement context

Both calibrations used a 20-minute lead and `grading-demo-v1` at `59d0a958` with local changes and different source fingerprints. The stored cut was October 26, 2026. The simulation used three aircraft, six production teams plus QA and seed 3. The axiom and replay receipts used `38c7ef23` with local changes. The three-day replay used fleet seed 101 and run seed 20261101. Both simulations used 16 baseline and 8 rework tasks per aircraft with zero search moves or repairs. All receipts report Linux, Python 3.12.14, Xeon Platinum 8573C, 4 vCPUs and 16 GiB RAM. [Reproduction commands](../../evidence/30/scoring_lab/README.md#reproduction) cover these reduced checks.
