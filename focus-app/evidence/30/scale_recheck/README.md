# Synthetic scale checks, December 20

The file worker verifies admission, scheduling and FINAL. This run has no SQL publication or display intervals. Each linked raw report includes the exact checkout, policies and settings, hardware, dependency versions, full release or fleet counts, stage times, decisions and validation coverage. [The compact review](summary.json) includes original SHA-256 values. [Independent arithmetic](audit.py) computes the midnight after the CS744 grace date in New York, checks each known line against the exact daily rate times late minutes divided by 1,440, and preserves missing outcomes. It sums only known costs. A missing finish cannot be priced as zero.

## Template suite

Clean `9f28503` on a shared four-vCPU, 16 GiB host, with the optional OR-Tools 9.15.6755 and a protocol 3 native wheel. Each size used Python and native scheduling, each with the solver requested on and off. All 32 plans passed FINAL with zero violations, zero required skips, positive counts for V1 through V9 and all dispositions. Fourteen held jobs and fourteen missing-standard jobs stayed blocked in each plan. Vacuous groups retain their reasons. No incumbent existed at these first cuts.

| Aircraft and reports | Jobs | Executable moves | Forecast moves | Distinct decision digests, executable / forecast | Highest scheduler MiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| [51](template/51) | 714 | 19–31 | 16–27 | 1 / 2 | 132 |
| [100](template/100) | 1,400 | 11–14 | 11–13 | 1 / 1 | 207 |
| [150](template/150) | 2,100 | 5–9 | 7–8 | 3 / 1 | 290 |
| [300](template/300) | 4,200 | 0–2 | 0–2 | 1 / 2 | 424 |

Every search stopped at its deadline. All 16 optional solver calls reported TIMEOUT. Requesting the solver does not establish its effectiveness. Preserve the differing decisions at 51, 150 and 300 aircraft. Neither identical decisions on unequal work nor deadlines on a shared host demonstrate speed or engine parity. The 51-aircraft Python run with the solver off took 30.896 s and 31.365 s per purpose, exceeding 1.25 times the historical 12.8 s and 15.8 s. Different processors, available work and contention prevent attributing the difference to code. Investigate with identical fixed work and matched hardware. Retain the incumbent.

## Released volumes

Primary remains [135,000 jobs](../released_fleet/README.md) on 50 aircraft. The [120,000 lower bound](released/120000.json) used 110,807 released baseline orders and 9,193 written repairs. Its clean `258fffd` file worker used one pinned CPU, 3,296 MiB peak scheduler RSS and 2,140.569 s wall time on the same shared host. It spent 684.869 s in acquisition. Its executable schedule took 629.868 s including load. Both missed their respective limits of 240 s and 420 s. Executable FINAL took 29.689 s. Forecast first pass took 624.673 s and FINAL 79.084 s. No search move completed. Both purposes stopped at DEADLINE with all jobs covered and zero violations and required skips. Exclude this run from speed baselines.

The executable plan scheduled 39,131 jobs, held 17,525 for parts and 63,344 behind predecessors. Forty aircraft retained an unknown finish and penalty. The 120,000 conditional jobs cannot be dispatched. The forecast priced 32 late aircraft and 235,210 late minutes at exactly 1,792,815,680,155 / 1,584 cents. These rates and volumes are synthetic. No optimum or operational performance has been established.

The [150,000 upper bound](released/150000.json) on the same revision places 138,398 baseline jobs and 11,602 written repairs on 50 aircraft. The shared host took 3,445.284 s overall, with peak scheduler RSS of 4,112 MiB. Acquisition took 947.217 s, already over the 900 s lead target. Executable scheduling took 1,037.913 s including load and 66.581 s for FINAL. The forecast first pass alone needed 1,141.092 s. Both searches expired before a move. Neither signing nor the two displays was measured. This result cannot serve as a matched control.

The executable plan scheduled 46,402, held 21,958 for parts and 81,640 behind predecessors. Forty aircraft still had unknown finishes. The forecast accounted for all 150,000 jobs conditionally. It priced 29 late lines and 208,940 minutes at 3,160,308,659,477 / 3,168 cents. The independent FINAL receipts show zero violations and zero required skips for both purposes. The audit recomputes each deadline from local CS744 unload, each delay and each rational amount. These volumes have different synthetic inputs. Their costs do not measure the quality of one algorithm against another.

The [200,000-job stress case](released/200000.json) took 4,276.137 s on the pinned CPU and peaked at 5,560 MiB in the scheduler. Of 184,727 baseline jobs and 15,273 written repairs, 58,688 were scheduled, 29,407 held for parts and 111,905 held behind predecessors. Forty executable finishes were unknown. All 200,000 forecast placements were conditional. Thirty lines were forecast late by 256,545 minutes in aggregate, costing exactly 1,290,793,123,435 / 1,056 cents. The executable and forecast first passes took 420.886 and 1,410.897 seconds. Both exhausted the search time with zero moves, zero FINAL violations and zero required skips. This stress result is ineligible for the performance baseline.

## Production shape

The configured file suite on `9f28503` is separate from the released-order study. Each aircraft here has 7,500 jobs, including 2,100 previously completed jobs. The [eight complete receipts](production/) came from one sequential Python and native invocation on the same shared four-vCPU, 16 GiB host. Both purposes reached FINAL for each run. All 15 groups were accounted for with zero violations and zero required skips. For one, five, ten and 25 aircraft the two implementations selected the same decision digest per purpose. Neither the first-pass nor total time is a fixed-work comparison. Every search reached its deadline. All file runs exclude signing, acceptance and display.

| Aircraft | Engine | Open jobs | File elapsed s | Scheduler MiB | Executable first pass s | Forecast first pass s | Moves, executable / forecast |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Python | 5,400 | 305.851 | 690 | 11.062 | 62.292 | 3 / 0 |
| 1 | Native | 5,400 | 323.007 | 690 | 12.605 | 44.567 | 4 / 0 |
| 5 | Python | 27,000 | 2,532.197 | 987 | 285.984 | 716.389 | 0 / 0 |
| 5 | Native | 27,000 | 2,018.898 | 979 | 231.383 | 616.360 | 0 / 0 |
| 10 | Python | 54,000 | 2,975.335 | 1,728 | 306.529 | 629.798 | 0 / 0 |
| 10 | Native | 54,000 | 1,146.746 | 1,728 | 106.695 | 276.469 | 0 / 0 |
| 25 | Python | 135,000 | 2,488.869 | 4,015 | 261.634 | 702.643 | 0 / 0 |
| 25 | Native | 135,000 | 2,600.305 | 4,023 | 302.716 | 724.013 | 0 / 0 |

On one aircraft, 974 jobs were scheduled and 4,426 remained blocked. The conditional forecast priced 9,935 late minutes at 70,413,468,025 / 1,584 cents. On five aircraft, 9,055 jobs were scheduled and 17,945 remained blocked. Four executable delivery dates were unknown. One undated part and its 3,054 dependent jobs left forecast line 1201 unknown. The 23,945 conditional jobs and priced deliveries yielded 36,545 known late minutes and 16,280,501,669 / 96 cents. The unpriced line remains outside the total.

[Ten aircraft](production/10/python.json) had 18,136 scheduled orders and 35,864 blocked in the executable plan. Eight executable deliveries were unknown. The forecast left two parts without a date and 3,122 downstream orders blocked. Lines 1201 and 1206 had no finish. Known lines incurred 61,480 late minutes and 447,007,797,161 / 1,584 cents.

The [native ten-aircraft run](production/10/native.json) matched the Python snapshot, decision digests, validation counts, deliveries and objective for each purpose. The wall times reflect different host contention. The [25-aircraft Python](production/25/python.json) and [native](production/25/native.json) receipts also agree on those fields. Of 187,500 jobs, 52,500 had verified completion, 45,106 were scheduled and 89,894 remained blocked. Executable delivery was unknown on 20 aircraft. The forecast placed 127,461 conditionally. Six undated parts and their 7,533 dependents left lines 1201, 1206, 1211, 1216 and 1221 unknown. Fifteen other aircraft incurred 161,475 known late minutes at 2,406,541,237,381 / 3,168 cents.

This 25-aircraft shape differs from the primary 135,000 released jobs on 50 aircraft. Both engines still need separate 50-aircraft results here. No extrapolation or speed claim.

## Reproduction

Start in `focus-app/` of each clean checkout with locked dependencies. The separate solver environment extends those dependencies. Use a fresh output directory outside the checkout. The pinned CPU below was available on this host.

```sh
export PYTHONHASHSEED=42
# 9f28503 with the solver installed
python -m focus.cli benchmark --suite template --sizes 51,100,150,300 --engine both --solver both --runtime-limit 2700 --out "$out/template"
# 9f28503 with the locked verification environment and native wheel
nice -n 9 python -m focus.cli benchmark --suite production --sizes 1,5,10,25,50 --engine both --runtime-limit 10800 --out "$out/production"
# 258fffd
taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 120000 --runtime-limit 7200 --out "$out/released-120000"
taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 150000 --runtime-limit 7200 --out "$out/released-150000"
taskset -c 2 python tools/benchmark.py --suite released --sizes 50 --released-jobs 200000 --runtime-limit 7200 --out "$out/released-200000"
# Review the committed copies on the working branch
python -m evidence.30.scale_recheck.audit > "$out/recomputed.json"
cmp "$out/recomputed.json" evidence/30/scale_recheck/summary.json
python -m pytest -q evidence/30/scale_recheck evidence/30/resident_cut
```
