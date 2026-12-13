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

The fixture was prepared before the pull, separately recorded as 53.987 seconds. Times above subtract the capture start timestamp from each milestone. A scheduler-only diagnostic cannot establish the 900 second publication target. The 50-aircraft FINAL results are pending.

## Reproduce

Copy the driver outside the tree before switching to the recorded commit. Run with the project dependencies in a disposable Linux checkout, one size at a time.

```bash
for n in 1 50; do
  (ulimit -v 8388608 && PYTHONPATH=. timeout 7200 python -B /tmp/decoder50.py "$n") > "/tmp/decoder-$n.jsonl"
done
```
