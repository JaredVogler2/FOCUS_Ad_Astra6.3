# Control results for the weighted critical ratio study

The [review](REVIEW.md) and [protocol](PROTOCOL.md) preceded the matched experiment. The incumbent remains in use. These are local, synthetic scheduling measurements. No display clock, publication authority or production saving follows from them.

## Fresh observations

Each row contains **six incumbent runs**, each against the same admitted input, on a single pinned CPU of a shared 16 GiB machine. [All 24 receipts](controls-a86bf39.json) have identical within-row priority, proposal trace and decision digests across hash seeds 1, 2136 and 17. The three paired differences in each row set that row's noise tolerance before running the new method. The timed interval includes the scoped cut read, complete method, PATH and FINAL, candidate write, disk readback, another independent FINAL and digest verification.

| Case | Purpose | Median seconds | Noise | Paths per run | Prior commitment outcomes | Unknown lines | Controllable cents on priced lines |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| Cold | Executable | 3.917 | 8.109% | 402 | 0 | None | 20,875 / 36 |
| Cold | Forecast | 5.028 | 14.804% | 402 | 0 | None | 20,875 / 36 |
| Late part | Executable | 0.852 | 2.657% | 2 | 21 | 1301, 1305, 1306 | 0 |
| Late part | Forecast | 1.166 | 18.778% | 2 | 29 | 1306 | 2,725,217,861 / 96 |

All four controls completed with zero violations, zero required skips and all jobs accounted for. Each cold solve performed 400 neighborhood moves. Both prior plans for the changed cut also completed all 400 moves. The automatic repair itself runs two passes under the existing policy. Unknown costs have no numeric value. A zero on known lines gives no bound on the unknown ones.

On clean `063fd09`, [the separate 728-job replay](rescue-063fd09.json) reproduced every original decision, proof and amount. An invalid cross-snapshot transfer failed. The independently rebuilt unrestricted proposal still cost 28,104,458,837 / 288 cents less than the historical two-pass forecast. That earlier comparison disabled neighborhood search and delay repair. It cannot establish an improvement over the configured winner or a saving on the first executable shift.

## Review

Run the noise step at `a86bf39` as specified in the protocol. Preserve its frozen stores and samples outside the repository. In the current checkout use

```sh
python -m evidence.30.algorithm_discovery.controls "$out" > /tmp/controls.json
python -m pytest -q --tb=short evidence/30/algorithm_discovery
```

The [audit](controls.py) opens every saved candidate through the strict decoder, recomputes its decision digest, compares the exact objective and outcomes, and hashes the complete proposal sequence. The [comparison](compare.py) checks exact late minutes, unavoidable and controllable costs, priceability, protection and strict speed thresholds. Machine timings and run identities can differ between experiments. Keep each series separate.

## Paired verdict

**Retain the incumbent.** Both forecast cases failed the timing gate. The priority table changed in every case, but the validated winner, whole-fleet charges, unknown identities and commitment outcomes did not. The first executable shift is identical in each pair. No new shift decision or modeled savings is claimed. Identical decisions do not demonstrate performance on the 135,000-job primary, where the incumbent itself missed fixed work.

| Case | Purpose | Complete pairs | Control median s | Trial median s | Saved s | Ratio | Wins | Worst slowdown in a pair s | Timing gate |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Cold | Executable | 5 of 5 | 4.522 | 3.733 | 0.789 | 1.21× | 3 | 0.042 | Pass |
| Cold | Forecast | 5 of 5 | 3.222 | 3.255 | −0.032 | 0.99× | 3 | 0.292 | Slower median |
| Late part | Executable | 5 of 5 | 0.805 | 0.758 | 0.047 | 1.06× | 3 | 0.104 | Pass |
| Late part | Forecast | 5 of 5 | 1.092 | 0.931 | 0.162 | 1.17× | 4 | 0.178 | Within noise |

The [raw paired times and evidence](pairs-a86bf39.json) preserve 24 controls, 40 timed comparisons and 24 separate replay samples. The [reviewer](evaluate.py) decoded every candidate, loaded the original scoped input and incumbent, recomputed FINAL and required the same decision, validation identity, exact objectives and trace on each replay. All 88 passed. Every comparison alternated the starting arm and used the same hash seed within the pair. The additional runs covered serial draw-ahead, process warmup and re-entry. Peak worker RSS including all samples was 82 MiB for the control and 60 MiB for the trial. No integrated clock was measured. Neither operational settings nor the release gate changed.

After all three steps of the protocol, run `PYTHONHASHSEED=31337 python -m evidence.30.algorithm_discovery.evaluate "$out" > /tmp/review.json`. The external review is separate from the timed complete method and includes all failed gates.
## Three additional cuts

The [holdout evidence](holdout-a86bf39.json) covers 36 more control runs, 30 alternating pairs and 36 separate replays on the same clean experiment commit and pinned CPU. The shared host ran other studies concurrently. The separate reviewer recomputed FINAL on all 132 candidates. All checks passed with zero violations and zero required skips. The table reports the five timed pairs in each row. Noise comes from the three matched control pairs, measured before the comparisons.

| Changed condition | Purpose | Control median s | Trial median s | Noise | Trial wins | Timing gate |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Higher rate with more slack | Executable | 3.751 | 3.655 | 15.91% | 2 of 5 | Within noise, no majority |
| Higher rate with more slack | Forecast | 3.646 | 3.833 | 8.86% | 1 of 5 | Slower |
| Customer without a term | Executable | 3.398 | 3.254 | 13.04% | 3 of 5 | Within noise |
| Customer without a term | Forecast | 4.200 | 4.055 | 2.33% | 4 of 5 | Pass |
| Worker absent | Executable | 1.317 | 1.447 | 22.71% | 1 of 5 | Slower |
| Worker absent | Forecast | 1.249 | 1.716 | 13.22% | 2 of 5 | Slower |

The ranking changed in each cell. The selected decisions, priced penalties and protections matched. Neither method priced line 1302 without an effective term. The absence case retained 21 executable and 29 forecast commitment outcomes. Lines 1301, 1305 and 1306 still lacked executable completion times. Line 1306 lacked a forecast completion as well. There was no incremental economic gain.

Run the three phases of the [protocol](PROTOCOL.md) with `--holdout`, then `PYTHONHASHSEED=31337 python -m evidence.30.algorithm_discovery.evaluate "$out" --holdout`. The [recalculation tests](test_comparison.py) check the method, study order, proofs, outcomes and timing verdicts. The combined set of 35 checks passed. Only one of these six timing gates passed. Overall just three of ten screened cases passed, with neither primary forecast qualifying. Preserve the incumbent and all failed gates. The 728-job fixed-work comparison, full-density comparison, broader stress mix and integrated display timing remain unverified.
