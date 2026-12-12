# Can the whole fleet be scheduled and checked in 15 minutes?

> Stage 00 review. For implementation and current evidence see [progress](PROGRESS.md) and [application setup](../../README.md).

**The current budget leaves zero seconds of margin for a validated schedule at 15 minutes.** At 50 production-shaped aircraft, the step targets allow 7 minutes for data, 7 for scheduling and 1 for validation. Publication takes the total to 18 minutes before additional waits. **No end-to-end time has been measured for the rebuild.** [Stage 00](../../evidence/00/REPORT.md) checked the specification and SQL. The [implementation stages](STATUS.json) have yet to start.

The first measurements after build release should pair a real data pull with a full solve on the same cut. Measure the time to the first valid plan and the improvement in exact late cost from further search. Keep every constraint active. A plan that appears fast because hard jobs, aircraft or validations disappeared fails the test.

The [end-to-end performance review](END_TO_END_PERFORMANCE.md) reports controlled SQL measurements, six additional findings and [tests for all 33 rule groups](CONSTRAINT_OPTIMIZATION.md). The live bottleneck remains unmeasured.

## Start at the pull and record each milestone

Record the beginning of the live data pull and the company loader's single extraction instant (`SourceRun.CutoffUtc`). Use the earlier of the two for the engineering test so a loader that starts before the cut cannot hide work. Also report cut-to-finalize separately for D-28. Include queueing, handoffs, drift checks, failures, waits and fallback in elapsed time. The `pipeline_overhead_seconds` field spans cut to admission start, so adding it to the other steps double counts staging.

| Milestone | Time allowed for the step | Cumulative target |
| --- | --- | ---: |
| Company loader publishes the source batch | 180 s | 3 min |
| Acquisition and admission complete | 240 s | 7 min |
| Candidate selected, including snapshot load and any validation needed to choose a fallback | 420 s | 14 min |
| App completes authoritative FINAL validation, assigns tiers, serializes, binds the hash and verifies the detached bytes | 60 s | **15 min** |
| Stager completes staging and READBACK | 120 s | 17 min |
| Signer finalizes acceptance, moves the executable head and commits dashboard data | 60 s | **18 min** |

The split follows [P15-17](spec_conflicts/detail/P15.md#p15-17) and its linked corrections. Time selection and publication checks separately. Historical validation times of 17–45 seconds do not establish that the expanded app step fits in 60 seconds. A failed repair can trigger a full solve. A failed publication check blocks staging.

- **December 12 scheduling goal.** Require a complete executable result, independently validated through the app step, within 900 seconds of both pull and cut. Also report scheduler through validation against the December 4 goal of 600 seconds. Its step targets total 480 seconds.
- **December 4 full-process goal.** Measure pull through acceptance at 900 seconds. Publication currently needs 180 seconds of savings plus any additional waits. Measure the subsequent content verification and first authorized dashboard read separately.
- **D-28 publication limit.** From cut to finalize commit, 1,200 seconds leaves 120 seconds for all extra waits, including manual approval. With a 20-minute lead, an unpublished plan at minute 15 reaches the five-minute risk alert. Finalizing after shift start is independently late. The last finalized plan covering the day at shift start governs scoring, or the first covering plan stands in if there was none. Keep acceptance manual pending DEC-11. Report forecast time and cost coverage separately on the same snapshot.

Sources from the repository root are `fixtures/policies/rebuild-v1.json:914–991`, `docs/reference/04_DECISIONS_AND_LESSONS.md:171–175,192–199,207–212,292–293`, `docs/reference/10_PIPELINE_AND_OPERATIONS.md:82–122`, `focus-app/docs/execution/OWNER_BRIEF_2026-12-04.md:13` and `focus-app/docs/execution/BRIEF_RECONCILIATION.md:174–175,191,215–216`. The tighter 12-minute sum in `prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md:205–212` is an aspiration. Register entry P17-08 recommends the policy targets above.

## Where to win time

### Profile intake before reducing search

Test a 120-second loader and 180-second admission with the same 420-second schedule and 60-second app validation. This **hypothetical trial** gives 780 seconds through validation and 960 through publication before waits. For 15-minute publication, intake **plus all waits** must fit `900 − 420 − 60 − 120 − 60 = 240` seconds at those downstream targets.

Measure each dataset's row count, duration and freshness, plus the atomic swap. Test deltas against nightly full reconciliation. Only preload approved slow-changing inputs when cut consistency is proven. Keep WIP, completions, shortages, rosters and attendance current. DEC-08 gives each dataset two minutes at p95. Measure the whole loader as well (`docs/reference/04_DECISIONS_AND_LESSONS.md:289`, `docs/reference/09_DATA_SOURCES.md:691–724`).

### Preserve time to improve the plan

For a full executable solve with the optional solver off, let `F` be first-pass seconds, `L` load seconds and `H` other scheduling time outside the search budget. Include planning validation, drift, failed repairs and overruns once. At a 50% first-pass share, allowing at least 150 seconds of improvement search requires a trial budget `B` satisfying both bounds.

```text
max(2F, F + 150) ≤ B ≤ 420 − L − H
```

The prior build reported a 121-second lean load and 143-second median first pass on synthetic data. These are separate observations. **If they occurred together**, the interval would be 293–299 seconds before overhead. More than six seconds of other scheduling work would close it. The prescribed 30/60/120/240/480/960-second sweep misses this interval. Keep that sweep and add trials near each measured feasible range. The 30-second fixture setting cannot establish production performance. A repair alone does not need the full-solve search allowance.

If the interval is empty, profile exact crew and slot search, hash immutable data once per process, reuse immutable validation indexes and test native parity. The first pass always runs and a whole-fleet move can cross the deadline. Measure the tail of a complete batch before starting another. Report overruns and retain every check (`docs/reference/10_PIPELINE_AND_OPERATIONS.md:104–115`, `prompts/15_WHOLE_FLEET_SCHEDULER.md:274–313`, `prompts/30_SIMULATION_SCALE_PERFORMANCE.md:64–87,159–202`, [P30-07](spec_conflicts/detail/P30.md#p30-07)).

### Compare elapsed time before rounding

[SR-01](spec_conflicts/detail/SR.md#sr-01) shows that stage 20 as written compares rounded minutes. At 901 seconds the display is 15.0, suppressing the warning. At 1,201 seconds it is 20.0, incorrectly passing the budget check. Test both thresholds exactly, a millisecond over and a second over. Reproduce the arithmetic from the repository root with `python3 -I focus-app/evidence/00/check_timing.py`.

The signer's `@NowUtc` precedes lock acquisition, manifest counts and commit. Force a lock wait across the boundary and record commit acknowledgement as an independent upper bound. Report uncertainty if the boundary falls within that interval. Finalize checks counts. Verify the later content hash and a scoped dashboard read separately. A mismatch must block trust in the display (`prompts/20_PRESHIFT_PIPELINE.md:187–212`, `sql/programmability/03_publication.sql:189–232`, `docs/reference/10_PIPELINE_AND_OPERATIONS.md:47–48,84–95`, P19-21, R10-17).

## What would count as evidence

- **Prove validity and usefulness together.** Reconcile every open line, including completed rows, to exactly one disposition per job with duplicate rows accounted for. Require independent reconstruction from the immutable snapshot of V1–V9 and all six extended FINAL checks, including in-progress work, every crew member, cross-aircraft duties, QA and release dependencies. Require zero violations and zero required skips. Exercise each check with corruptions and nonzero benchmark coverage. Count scheduled, blocked, quarantined and deferred work by reason. A fast empty plan proves no capacity. Historical team and attendance feeds had zero rows. Verify those feeds, rosters, progress, inspections, rework, requirements, parts and carry-in with producers. Flag unmodeled resources or unavailable evidence explicitly (`docs/reference/09_DATA_SOURCES.md:55–72,286–291,670–675,741–749`, `prompts/18_INDEPENDENT_VALIDATOR.md:60–78,87–108,116–212`).
- **Repeat across actual workloads.** Run stage 30's template 51/100/150/300 suite for coverage and production-shaped 1/5/10/25/50 suite for timing. Add the full observed peak mix, since one historical cut had 150 active lines. Use disposable SQL Server 2022, distinct role processes, 4 vCPU and 16 GB, one cold and two warm runs per size. Exercise full solves, daily drift checks, ordinary repairs and invalid repair followed by full solve without resetting either clock. A quick repair cannot certify a full solve. Record commit, policy, seed, engine, hardware, volumes, per-step times, memory, validation receipts and decision digest. Then shadow three shifts daily for at least two weeks on company non-production SQL with the real loader and manual wait. Report every scheduled cut, missing result, miss, median, p95 and maximum by mode. Require every in-scope run to meet the claimed limit. Preserve D-28's separate week of evidence (`docs/reference/09_DATA_SOURCES.md:291`, `prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md:82–112`, `prompts/30_SIMULATION_SCALE_PERFORMANCE.md:95–121,226–259,328–355`, `prompts/31_ACCEPTANCE_RELEASE_OPERATIONS.md:154–162`).
- **Test failures explicitly.** Missing mandatory data or a mismatched cut blocks admission. Optional gaps withhold affected work as required. Invalid FINAL blocks executable staging. Corrupt detached bytes or readback prevent signing. A refusal before the finalize commit leaves the prior head in place. Reconcile a lost acknowledgement against durable history. Count missed results even if a retry later succeeds. A 900 s lease can itself consume the target after a crash. Test delayed promotion, competing publishers and recovery without duplicate writes. Recheck changed facts at dispatch (`prompts/20_PRESHIFT_PIPELINE.md:99–142`, `docs/reference/13_ACCEPTANCE_CATALOG.md:147–153,188–190,259–265`).
- **Measure solution quality separately.** Compare seed, improved, repair and full results on identical inputs across rotating fleets. Keep feasibility and defended commitments first. Report unknown aircraft, exact known controllable late cost, travel, overtime, churn, search time, moves and stop reason. Compare dollar savings only on comparable coverage. Judge cost steering on the forecast, excluding runs with no steering from budget selection. Prefer repeatable move limits. Stop raising the budget when doubling it saves less than 1% on every comparable fleet with positive baseline cost. On tiny cases, enumerate feasible schedules independently and report gaps to the best known solution. The search is heuristic and proves no global optimum (`docs/reference/05_ECONOMIC_OBJECTIVE.md:65–96,155–160,190–197`, `prompts/15_WHOLE_FLEET_SCHEDULER.md:157–168`, `prompts/17_PLAN_REPAIR_AND_SEARCH_BUDGET.md:113–119,230–232`).
