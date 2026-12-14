# Would changing points reward the right work?

[How to score 7,500 jobs per aircraft](SCALE.md) separates routine execution scoring from the cost of alternatives. [Explore 145 mixed-progress outcomes](checkpoints.html) or [compare verified milestones and closed jobs](CHECKPOINTS.md).

[Explore the fleet points lab](https://focus-ad-astra.vercel.app/#choice) and the [single-score decision study](DECISION.md). The latest experiments test the whole work choice with [shared QA](SLOTS.md), [free slack](SLACK.md), [deliberate skips](BACKFILL.md), [full-fleet sensitivity](IMPACT.md) and [recovery on the original input](RESCUE.md). The earlier six-shift comparison below provides the baseline.

**Keep the 80% output and 20% adherence demonstration while testing substitutions.** The [nine interactive examples](https://focus-ad-astra.vercel.app/#points) show the incentive. This [separate comparison](paired.json) checks whether the issue actually arose in a reduced 50-aircraft, six-shift simulation. It establishes no benefit from changing the score. No policy, XP, grade or issued plan was changed.

The [two-team follow-up](JOINT.md) and [offline comparison](joint.html) consider a shared inspector calendar. The simulation below is a separate source of evidence.

[Try a shared mechanic](crew.html) to see what changes with five minutes of travel. [The crew test](LOAN.md) covers 189 assignments and [the period comparison](PERIOD.md) shows how averaging shift points can reverse economic priorities.

## Observed team evidence

The [audit](compare.py) matches the complete [six-cut record](../horizon/SHIFTS.md) and recomputes the stored score and status for all 186 team-shifts. There were 89 demonstration scores and 97 neutral records. Out of 23,448 planned standard person-minutes, 2,993 were already done and 2,777 received approved relief. Of the 17,678 remaining, 14,225 earned credit. A sequence charge of 1.8 standard person-minutes applied. Pooling the exact components gives 80.5 points. A neutral record has no score.

The simulation recorded 14,560 person-minutes on assigned tasks. Time worked and standard work earned have different meanings. It also recorded 3,010 cross-team waiting person-minutes against predecessor phases. The simulation attributed 2,914 to team delays and 96 to external causes. These are summed wait records. Overlaps may exist, and a waiting worker might have other available work. They do not measure unique lost production time or avoided late cost.

## Test the incentive before adoption

* **Frozen priority.** Of the frozen work, 16,040 standard minutes (68.4%) were classed MUST. The [SP-B3 review](../../../../docs/reference/15_SCORING_POLICY_DECISION.md) sets a 35% pilot limit. This synthetic result calls for checking whether the protected starts and near-term successor links reflect real constraints. It does not establish the share in the building. Preserve the original tiers in the audit.
* **Substitution.** There were 1,915 unexcused MUST minutes, but no off-plan work or extra completions. Giving eligible replacements 30% instead of 80% credit for missed MUST work changed zero scores. These records cannot distinguish the proposals. Keep quality and safety stop protections, tier review and a blinded pilot as prerequisites. Test feasible reassignment, verified work outside the plan and true work in progress.
* **Economic weighting.** As a sensitivity check, SC5 weights line minutes by one plus half the aircraft's normalized exposure to an extra day. Just 48 of 89 scored records had complete criticality for every represented line. The study excluded the other 41 from this comparison. Eight displayed scores changed, with a maximum absolute change of 2.7 points. This measures sensitivity to a weighting rule. It says nothing about avoided costs or improved behavior. SC5 fails the [incentive checks](../scoring_lab/DECISION_REPORT.md).
* **Fleet impact.** Use the [same-cut schedule comparisons](../horizon/CS722.md) to understand why a local impact and global exposure can differ. A kit delayed by a week moved 20 near-term phases with no change to delivery cost. Adding 60 repairs used 113.75 additional person-hours with no cost change. A separate change to later task standards increased the fleet estimate by $3,347.39. Compare the same aircraft and assumptions, consider available alternatives for shared crews and QA, and avoid assigning an entire aircraft penalty to every job on its critical path.

## Reproduce

Use the [six-shift instructions](../horizon/SHIFTS.md#reproduce) to generate a fresh synthetic database and its receipt in `$work`. From the app root, run the following in the project environment. The comparison reads the simulation database in read-only mode. Two independent synthetic runs produced identical summary bytes.

```sh
python -m evidence.30.points_next.compare "$work/floor.db" "$work/run.json" > "$work/points.json"
cmp "$work/points.json" evidence/30/points_next/paired.json
python -m pytest -q evidence/30/points_next tests/unit/test_points_lab.py
```
