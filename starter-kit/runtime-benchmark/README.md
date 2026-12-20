# FOCUS runtime qualification: compare evidence, not CI duration

This is an offline decision aid for the Stage 30 synthetic draft. It does not modify the scheduler, workflow triggers, source policy, publication controls, or any later stage. The current measurements below are not a production SLA or a repeatable default-policy baseline.

## Start here

| Checked evidence | What it proves | What to do next |
| --- | --- | --- |
| [135k-job synthetic SQL attempt](../../focus-app/evidence/30/released_fleet/README.md): watchdog at 900.109 s in source admission; no scheduler or browser receipt. Snapshot storage 517.562 s, including 434.249 s for projection writes. | The primary trial missed before scheduling. These nested times are not additive and the replica was contended and short of disk. | Reproduce with adequate data/log space and no competing workloads. Profile committed writes and verified readback. |
| [Configured file diagnostic](../../focus-app/evidence/30/released_fleet/README.md): 1,882.604 s; both searches stopped at a deadline with zero moves. | Different storage and no authenticated display. The conditional forecast first pass is a later optimization candidate, not a proven bottleneck on the lead-board path. | Do not use it as the control or compare its total with the SQL timeout. |
| [23,176-job SQL diagnostic](../../focus-app/evidence/30/pull_to_display/README.md): lead 337.873 s; manager 596.962 s. | The observer can time checked displays. Zero extra moves, small scope and clock warning exclude it from qualifying. | Use as a smoke test for instrumentation, never extrapolate it to 135k. |

## Run the actual comparison

1. Pin one clean incumbent, one candidate, the independent oracle, exact ordered source records, policy/search/repair settings, prior commitments, native-engine availability, browser, SQL build, replica capacity, logical CPU/memory and cold/warm reset protocol. Fix the work budget for attribution; retain unchanged operational settings and record deadline stops separately for relevance. Capture one change at a time. For performance-only changes require identical decisions and validation evidence. A change that intentionally alters decisions needs a separate economics and correctness review.
2. On a disposable SQL fixture run the checked-in [primary study command](../../focus-app/evidence/30/released_fleet/README.md) on 135,000 released jobs and 50 aircraft. Use a fresh output directory for every attempt. First run the normal 900-second fixture to check the deadline; for diagnosis, record a separately labeled longer outer watchdog without changing policy. Preserve every failure and last verified phase. No usable endpoint time exists until the respective signed-in board presents checked rows (or independently certified empty for the lead); do not count spinner, stale page, file completion, or acknowledged-but-uncommitted writes.
3. Record queue wait and fixture setup independently. For both endpoints measure from the earlier of initial pull or cut. Keep separately timestamped acquisition, snapshot/verified readback, executable scheduling and validation, signed acceptance, first usable lead board, and same-cut manager forecast plus coverage. Use the existing [timeline importer](../../focus-app/evidence/30/pull_to_display/timeline.py) for end-to-end timing and worker spans; nested stage totals are diagnostics, not independent wall time. Use one clock basis, resolve any clock warning first, and do not sum overlapping workers. Record peak memory and database log growth alongside timing to catch resource regressions.
4. Run at least three independent incumbent/incumbent pairs for observed noise, then four or more incumbent/candidate pairs with both execution orders, within each cache class. Check 120k and 150k separately after the primary comparison. Use 200k as stress evidence only. If source admission keeps missing before a comparable baseline exists, instrument acquisition first. Test bounded write batches as a single change **only if** transactional semantics, permissions, complete committed readback and exact decisions stay unchanged. Reject skipping validation or reducing the input scope as a performance fix.
5. Compare the lead and manager results separately, including the candidate's worst observed gap to 900 s and whether each observed display made shift start. A median gain within observed A/A jitter is inconclusive. Four pairs give an engineering screen, not p95 or reliability certification. Keep failure counts, separate recovery trials, and approved-environment timing in the release review. Retain the incumbent if any required scope, proof, deadline, or parity check fails. No later stage is released by this result.

## Run the receipt gate

Use the unmodified JSON emitted by the existing timeline importer for each run (proper control/candidate arm and distinct receipts). Wrap that output in the study JSON below. The wrapper's `verified_input` must come from an independent exact-input export/hash across both runs; the importer's generator profile and run-scoped snapshot ID are not equivalent. The `environment` is the digest of a frozen runner/environment manifest, collected independently of the candidate. The gate compares these supplied facts; it is not itself a verifier of the input export or the host.

The study has `jobs`, `cache`, `noise` (A/A records) and `pairs` (A/B records). Each record has `control`, `other`, and the actual `order` (for example, `["candidate", "control"]` for a B/A execution). Each run object has the two digest fields above and `timeline`. The runnable test builds a deliberately fictional example of the format:

```sh
cd starter-kit/runtime-benchmark
python -m unittest -v
python -c 'import json; from test_compare import study; print(json.dumps(study()))' > /tmp/focus-example-study.json
python compare.py /tmp/focus-example-study.json
```

Replace the fictional example with independently collected evidence for real use. The gate rejects unfinished, unmatched, warning-bearing, and deadline-driven receipts. It deliberately does not emit a speedup claim from censored/recovery runs. If no comparable pair exists, say so. GitHub standard runners may be used for synthetic smoke comparisons; host variance can swamp small improvements. Run the primary paired trial on a dedicated approved host, with no public access to internal runners or data. Do not add a scheduled GitHub job or change the spending cap to collect these results.
