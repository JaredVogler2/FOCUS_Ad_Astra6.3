# Isolated scheduling test

The [driver](decoder50.py) uses the production-shaped synthetic fixture, normal acquisition through snapshot construction, and the standard Python scheduler with both independent path gates and FINAL validation. It intercepts the snapshot before sealing it. No SQL storage, publication or dashboard access can follow from this run. The CP-SAT probe is off and the research move limit is zero. The neutral pass and economic redispatch remain enabled. A placement attempt is a call into the decoder and does not prove a booking or a valid plan.

## Control

On [one aircraft](one.jsonl), both decision hashes matched the earlier [complete fixture run](../production/1/python.json). Each plan accounted for 7,500 jobs, passed FINAL with zero violations and zero required skips, and had positive required coverage except for legitimately vacuous checks. The executable used 97 named people and no virtual resources. The forecast used 100 named people and no virtual resources. Engine elapsed times were 8.765 seconds executable and 38.234 seconds forecast.

## Fleet

The [initial observations](start50.jsonl) record a clean checkout of `1968100`, a four-vCPU quota and an 8 GiB process address limit. The full Python snapshot matches the [independently verified V3 envelope](../snapshot50/checked.json) byte for byte by length and SHA-256. There were 375,000 jobs, 270,000 open, 1,194,604 edges, 691,165 phases, 2,886 roster records and 90 virtual support records. There were no exclusions or quarantines. The admission counts include 18,222 blocked jobs. Blocked work remains in the inventory.

| Milestone | Elapsed from first pull |
|---|---:|
| Capture complete | 106.522 s |
| Readback complete | 156.397 s |
| Admission complete | 433.126 s |
| Unsealed snapshot ready | 815.931 s |
| Executable context requested after fixture cleanup and collection | 867.554 s |

The fixture was prepared before the pull, separately recorded as 53.987 seconds. Times above subtract the capture start timestamp from each milestone. A scheduler-only diagnostic cannot establish the 900 second publication target. The executable completed FINAL. The forecast is measured separately.

## Executable FINAL

The [unmodified Python scheduler's receipt](executable50.jsonl) ends at the first FINAL event. It passed both independent PATH checks and FINAL with **zero violations and zero required skips**. V1 through V9 and all applicable extended checks had positive counts. The first cut has no accepted commitments to defend. The synthetic source omits a tooling feed, so the tool-overlap subcheck was vacuous. The 12,240 pool checks and 272,385 duty checks include 83,056 travel rows. No constraint was waived to make the run fit.

| Inventory | Jobs |
| --- | ---: |
| Verified complete | 105,000 |
| Scheduled | 90,456 |
| Part unreceived | 48,096 |
| Part release unknown | 12 |
| Predecessor outside executable plan | 113,226 |
| Predecessor unschedulable | 18,210 |
| **Total** | **375,000** |

The 122,899 assignment segments used 2,835 named people and no virtual people. The 104,129 assigned work and inspection phases comprised 92,806 work, 2,350 in-process QA and 8,973 final QA. Phase attempts, segments, duties and jobs count different things. All 50 aircraft had a due date and rate, including 10 same-model rate estimates. Ten known finishes were on time. Forty had unknown finish and penalty due to unreleased work. Their null penalties remain unknown. There is no fleet cost total or proof of optimality. Economic redispatch passed validation but did not beat the neutral seed.

| Measured section | Seconds |
| --- | ---: |
| Neutral decode alone | 541.915 |
| Economic decode alone | 403.621 |
| First pass including both gates and evaluation | 1,379.287 |
| Final candidate assembly | 90.669 |
| Independent FINAL validation | 62.349 |
| Engine total | 1,614.448 |
| First pull through recorded executable FINAL | 2,485.968 |

Nested durations overlap. Peak RSS reached 6,041 MiB. The scheduler exceeded 420 seconds before loading a sealed snapshot. FINAL exceeded 60 seconds. The entire elapsed time exceeded 900 seconds without storage, independent stage readback or display. No accepted plan or new frozen goal was created by this measurement.

## Intermediate forecast

The [next 58 trace records](forecast-neutral50.jsonl) continue immediately after the executable receipt in the same isolated process. The neutral forecast decode took 2,436.988 seconds. It placed 546,352 phases and deferred 39,813. These include release phases. They are neither a count of jobs nor a verified economic forecast. Attempt counters are cumulative over both executable decodes and the forecast. They do not indicate how many distinct jobs were scheduled.

## Economic forecast pass

The [remaining 57 records](forecast-economic50.jsonl) append directly to the two earlier files. The economic pass took 1,306.420 seconds and recorded 546,352 placed phases and 39,813 deferred. The final emitted checkpoint was at 6,929.439 seconds from process start and 6,846 MiB peak RSS. GNU timeout stopped the run at 7,200 seconds with exit 124 before a forecast FINAL receipt was emitted. Matching placement counts alone do not prove forecast validity.

## Reproduce

Copy the driver outside the tree before switching to the recorded commit. Run with the project dependencies in a disposable Linux checkout, one size at a time.

```bash
for n in 1 50; do
  (ulimit -v 8388608 && PYTHONPATH=. timeout 7200 python -B /tmp/decoder50.py "$n") > "/tmp/decoder-$n.jsonl"
done
```
