# 01 · Establish both user-visible baselines

Follow the [shared review rules](README.md#rules-shared-by-all-prompts). Review only unless implementation is requested separately.

Trace one shift from the first producer read to the moment each authorized user has correct, usable information. Return a timeline with accountable code locations. Separate the synthetic harness from the protected runner path.

## Inspect

- [External staging and per-role launch](../../focus-app/ops/pipeline_role.sh#L56-L107) call an owner-supplied loader and approval broker. Document what repository evidence cannot measure outside these boundaries.
- [Acquisition receipt](../../focus-app/focus/pipeline_source.py#L285-L323), [operational window and engineering clock](../../focus-app/focus/pipeline_status.py#L89-L208) and [project result](../../focus-app/focus/pipeline_publication.py#L137-L158). Map each timestamp to a verifiable source. Inspect how a missing pull time, clock mismatch or unobserved display is reported.
- [Benchmark loop](../../focus-app/tools/benchmark_cycle.py#L818-L874), [display calculation](../../focus-app/focus/simulation/benchmark_pipeline.py#L263-L371) and [visible-row observer](../../focus-app/evidence/30/board_time/compare.py#L43-L89). The harness visits the lead board after executable projection and visits management after both plans, retention and audit. Identify what is required for real users and what is test work. Retain the original metric for regression comparisons.

## Reconcile this worked example first

Subtracting adjacent timestamps in the [23,176-job fresh cycle](../../focus-app/evidence/30/double_sql/README.md#time-from-the-cut-to-authorized-displays) gives the following disjoint intervals. A proportional tenth is an initial allocation for discussion. Trade seconds between intervals based on evidence. These are neither predictions nor new policy.

| Interval ending at | Recorded seconds | Illustrative tenth, seconds |
| --- | ---: | ---: |
| Source worker return | 136.229 | 13.623 |
| Executable validation complete, including scheduling | 119.179 | 11.918 |
| Executable stage and readback | 55.586 | 5.559 |
| Executable signing return | 31.004 | 3.100 |
| Lead sees checked actions | 37.643 | 3.764 |
| **Lead cumulative** | **379.641** | **37.964** |
| Forecast validation complete, including scheduling | 143.389 | 14.339 |
| Forecast stage and readback | 46.045 | 4.605 |
| Remaining signing, projections, retention and audit complete | 55.928 | 5.593 |
| Manager sees both plans | 5.344 | 0.534 |
| **Manager cumulative** | **630.347** | **63.035** |

Even with instantaneous scheduling and input, the 55.586 s executable stage and readback interval alone exceeds the 37.964 s lead target. Include publication work in the first round of profiling. This trial started from a seeded replica and reported a database clock mismatch. Do not infer live producer or approval latency from it.

## Design the experiment

1. Pin source revision, synthetic generator and seed, snapshot content, fleet shape, incumbent, policy, engine, solver flags, search limits, SQL build and settings, browser, CPU, memory, disk and network. Compare at equal resources. Use a common clock within a host and reconciled UTC across hosts. Show time uncertainty. Mark missing or contradictory stamps unverified.
2. Define nested spans for producer, queue, capture, admission, snapshot storage, replay, each solve, each proof, stage/readback, approval, projection, dispatch, browser authentication, context, API and verified rows. Show nonoverlapping wall time and critical path separately from CPU. Record actual SQL waits, rows, bytes, memory, spill and process starts. Keep unexplained gaps visible.
3. Use the [11,588-job observer](../../focus-app/evidence/30/board_time/README.md) for attribution and [23,176-job control](../../focus-app/evidence/30/double_sql/README.md#reproduce) for fresh and interrupted comparisons. Check that each archived harness still matches the revision being tested. Record fixture-only acceleration. Do not compare optimized harness flags against a different default.
4. Make [CS722 full](../../focus-app/evidence/30/board_next/README.md#full-cs722-deadline) the primary scale case. Verify 50 aircraft, 204,675 released jobs, 445,949 phases and 930,452 edges for that fixture. Check disk, log, tempdb, memory and payload headroom before scheduling. Preserve the normal deadline run. Where possible, plan a separate matched diagnostic pair with enough time to finish both arms. Do not count a diagnostic lease as a deadline pass.

## Return

Give separate lead and manager waterfall tables. Show isolated navigation, end-to-end and operational window metrics. For incomplete runs give elapsed lower bound, last committed state and missing stages. List three experiments by upper bound on recoverable seconds. If an unchanged interval alone exceeds the proposed tenth target, identify which additional work must change. Hand the same baseline definition to prompts 02–11.
