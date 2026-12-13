# Four positions and aircraft-local dependency networks

**December 13, 2026 · synthetic evidence for D-37 and D-38**

## What happens to A and B

The model template names A and B. The graph resolves each endpoint using its aircraft line and exact job identifier. An ordinary finish-to-start dependency uses that line's release after any required inspection. The first eligible minute for B is A's release plus any specified lag, subject to all other constraints. A separately declared start-to-start relationship uses work start. Nothing in the generator changes real source relationship types.

A [two-aircraft scheduling test](../../../tests/integration/test_line_precedence_decoder.py) applied one shared dependency to two 787-10s. On 1301, a hold on A blocked B. On 1302, A ran from 23:15 to 00:15, then B from 00:15 to 01:15 with a different crew. Both executable and forecast passed validation. [Graph tests](../../../tests/unit/test_line_precedence.py) separately checked completion, applicability and missing options. If A is absent from the line, the graph follows applicable upstream links to the nearest jobs present on that line and sums their lags. If none exist, that path adds no predecessor. No other line supplies evidence of completion.

Global competition for qualified people, inspectors and other shared resources can still delay work on either aircraft. Rework adds separate gates to the affected aircraft. Actual feed rows are never clipped to match the sample degrees.

## Measured baseline connectivity

The new default synthetic network uses model-specific templates with a different arrangement per seed. Each layer connects to the next through two overlapping sets of links. Further links span multiple layers and position boundaries. All are hard finish-to-start dependencies. The three models share 13,500 template definitions across 225,000 baseline instances on 50 lines. The 150,000 repairs have distinct aircraft-specific identities.

| Number of baseline links | Jobs with this many predecessors | Jobs with this many successors |
|---:|---:|---:|
| 0 | 3,250 | 3,200 |
| 2 | 48,274 | 56,664 |
| 3 | 69,460 | 56,684 |
| 4 | 54,514 | 55,146 |
| 5 | 49,502 | 53,306 |
| Total | 225,000 | 225,000 |

We counted the actual edges after admission's census and topology functions resolved each template, excluding rework from the distribution. The first layer has no predecessors and the last has no successors. The other 218,550 jobs have two to five in both directions. Of the 770,494 baseline links, 66,908 connect different positions. There are 184,160 spanning more than 130 task ordinals. These counts describe the seeded experiment. The production distribution is unknown.

## 50 aircraft and 375,000 tasks

| Receipt | Open repairs | Open jobs | Hard links | Seconds | Peak RSS, KiB |
|---|---:|---:|---:|---:|---:|
| [D-38](line-network-50.json) | 45,000 | 270,000 | 815,494 | 26.240 | 951,120 |
| [D-38 all open](line-network-50-open.json) | 150,000 | 375,000 | 920,494 | 29.050 | 1,011,020 |
| [Original stress](network-50.json) | 45,000 | 270,000 | 1,145,000 | 29.282 | 1,142,488 |
| [Original stress all open](network-50-open.json) | 150,000 | 375,000 | 1,250,000 | 29.983 | 1,193,660 |

Each run checked every link's aircraft and topological order, all repair parents and all jobs. **Zero cross-aircraft links and zero cycles** in each case. These runs construct synthetic source rows and use test evidence metadata. They stop before crew assignment. The original high-density case has 22,000 links per model, 98% finish-to-start and 2% start-to-start, with unrestricted successor counts. It remains a separate stress test.

## One 7,500-task aircraft through scheduling

| Receipt | Setup | Capture and admission | Rebuild and verify | Context | Solve and validate | Total, seconds |
|---|---:|---:|---:|---:|---:|---:|
| [D-38 all open](line-aircraft-1-open.json) | 0.484 | 24.643 | 14.866 | 0.384 | 22.691 | 63.069 |
| [Original stress, 30% open repairs](aircraft-1.json) | 0.537 | 25.785 | 19.699 | 0.217 | 13.487 | 59.727 |
| [Batched encoding, same cut](aircraft-1-stream.json) | 0.395 | 24.316 | 16.919 | 0.399 | 12.343 | 54.373 |
| [Stress all open](aircraft-1-open.json) | 0.557 | 26.246 | 18.516 | 0.383 | 26.605 | 72.310 |

With D-38 all open, 84 synthetic roster members covered 2,687 assignment segments and 4,017 duties. The candidate scheduled 2,146 jobs and deferred 5,354. The reasons were 12 without eligible shifts, 1,971 without a feasible placement and 3,371 downstream of unplaced predecessors. The aircraft has a planning rate and no reliable finish. Its total cost remains unknown. The constrained sample roster and calendar are illustrative. It would be incorrect to infer factory throughput from these deferrals.

The original stress case with 30% of repairs open retained 2,100 verified completions, 3,518 scheduled and 1,882 deferred. The two runs had identical 107,909,311-byte snapshots by SHA-256, decisions, duties, release counts and validation coverage. Peak RSS including the size audit changed from 1,051,288 to 761,176 KiB, a 27.6% reduction. Changes combined batched canonical encoding and comparison, early release of temporary inputs and checking a single stored revision. These are individual timed runs under varying host load. No claim of a stable speedup. The stress run with all repairs open scheduled 2,302 and deferred 5,198.

All three scenarios used the ordinary fixture source path, deleted the fixture input before replay, reconstructed the sealed snapshot, verified projection rows and ran the global executable decoder with zero optional moves and repairs. All 11 current required checks passed, zero violations and required skips. No tool demand source was present. Timings exclude the additional size audit, publication and a user screen. The 512 MiB raw snapshot limit and memory use still block direct scaling of this representation to all 50 aircraft.

The [separate four-position trial](../positions/README.md) uses 50 aircraft and a small job sample for testing crew sharing and calendar windows. Each position has four working dates. Equal shares, the 700 hint and the remaining station identifiers are synthetic choices pending real source evidence. CS744 remains the delivery reference.

## Reproduce

```bash
python -m pytest -q tests/unit/test_production_workload.py tests/unit/test_line_precedence.py tests/integration/test_line_precedence_decoder.py tests/integration/test_position_trial.py
python -m evidence.15.network_trial --aircraft 50
python -m evidence.15.network_trial --aircraft 50 --open-percent 100
python -m evidence.15.volume_trial --open-percent 100
python -m evidence.15.network_trial --aircraft 50 --network stress --open-percent 100
python -m evidence.15.volume_trial --network stress
python -m evidence.15.volume_trial --network stress --open-percent 100
```
